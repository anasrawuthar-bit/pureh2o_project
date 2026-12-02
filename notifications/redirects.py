import re
from urllib.parse import quote, urlencode, urlparse

from django.contrib.auth import get_user_model
from django.urls import reverse
from accounts.whatsapp_messages import (
    is_whatsapp_message_enabled,
    render_whatsapp_reminder_message,
)

User = get_user_model()

_ADMIN_EDIT_CLIENT_PATH_PATTERN = re.compile(r'^/app/edit-client/(?P<client_id>\d+)/$')
_VALID_MAINTENANCE_FILTERS = {
    'overdue',
    'due_today',
    'due_soon',
    'upcoming',
    'denied',
    'approval_pending',
}


def build_pending_approvals_url():
    return reverse('pending_approvals')


def build_client_dashboard_url():
    return reverse('client_dashboard')


def build_client_product_detail_url(client_product_id):
    return reverse('product_detail', kwargs={'product_id': client_product_id})


def build_admin_edit_client_url(
    client_id,
    assignment_id=None,
    maintenance_filter=None,
    mode=None,
):
    query_params = {}
    if mode:
        query_params['mode'] = mode
    if maintenance_filter and maintenance_filter != 'all':
        query_params['maintenance_filter'] = maintenance_filter
    if assignment_id:
        query_params['assignment_id'] = assignment_id

    base_url = reverse('edit_client', kwargs={'client_id': client_id})
    if not query_params:
        return base_url
    return f'{base_url}?{urlencode(query_params)}'


def normalize_whatsapp_phone(phone):
    return ''.join(char for char in (phone or '') if char.isdigit())


def build_whatsapp_url(phone, message):
    normalized_phone = normalize_whatsapp_phone(phone)
    if not normalized_phone:
        return ''
    encoded_message = quote((message or '').strip())
    return f'https://wa.me/{normalized_phone}?text={encoded_message}'


def _parse_spare_dedupe_key(dedupe_key):
    if not dedupe_key or not dedupe_key.startswith('spare:'):
        return None

    parts = dedupe_key.split(':')
    if len(parts) < 3:
        return None

    client_product_id_raw = parts[1]
    spare_id_raw = parts[2]
    if not (client_product_id_raw.isdigit() and spare_id_raw.isdigit()):
        return None

    status = parts[4] if len(parts) >= 5 else ''
    if status not in _VALID_MAINTENANCE_FILTERS:
        status = ''

    return {
        'client_product_id': int(client_product_id_raw),
        'spare_id': int(spare_id_raw),
        'status': status,
    }


def _get_client_product_from_notification(notification):
    parsed_key = _parse_spare_dedupe_key(notification.dedupe_key)
    if not parsed_key:
        return None

    from products.models import ClientProduct

    return (
        ClientProduct.objects.filter(id=parsed_key['client_product_id'])
        .select_related('client', 'product')
        .first()
    )


def resolve_notification_redirect(notification):
    existing_url = (notification.redirect_url or '').strip()
    if existing_url and existing_url != '/app/notifications/':
        return existing_url

    role = getattr(notification.user, 'role', None)

    if notification.notification_type == 'registration' and role == 'admin':
        return build_pending_approvals_url()

    client_product = _get_client_product_from_notification(notification)
    parsed_key = _parse_spare_dedupe_key(notification.dedupe_key)
    if client_product:
        if role == 'admin':
            return build_admin_edit_client_url(
                client_id=client_product.client_id,
                assignment_id=client_product.id,
                maintenance_filter=(parsed_key or {}).get('status'),
            )
        return build_client_product_detail_url(client_product.id)

    if notification.notification_type in {'spare_change', 'maintenance'}:
        if role == 'admin':
            return reverse('assigned_clients')
        return build_client_dashboard_url()

    return reverse('admin_dashboard') if role == 'admin' else build_client_dashboard_url()


def resolve_notification_client(notification):
    client_product = _get_client_product_from_notification(notification)
    if client_product:
        return client_product.client

    target_url = resolve_notification_redirect(notification)
    parsed_target = urlparse(target_url)
    matched = _ADMIN_EDIT_CLIENT_PATH_PATTERN.match(parsed_target.path or '')
    if not matched:
        return None

    client_id = int(matched.group('client_id'))
    return User.objects.filter(id=client_id, role='client').first()


def build_notification_whatsapp_message(notification, client, company_name):
    return render_whatsapp_reminder_message(
        client_name=getattr(client, 'username', '') or 'Customer',
        company_name=company_name or 'Pure H2O',
        spare_name=(notification.title or 'Service reminder').strip(),
        product_name='your Pure H2O system',
        reminder_status=(notification.message or '').strip(),
        support_phone='',
    )


def resolve_notification_whatsapp_url(notification, company_name):
    if getattr(notification.user, 'role', None) != 'admin':
        return ''
    if not is_whatsapp_message_enabled('reminder'):
        return ''

    client = resolve_notification_client(notification)
    if client is None:
        return ''

    message = build_notification_whatsapp_message(notification, client, company_name)
    return build_whatsapp_url(getattr(client, 'phone', ''), message)


def enrich_notification(notification, company_name='Pure H2O'):
    notification.resolved_redirect_url = resolve_notification_redirect(notification)
    notification.whatsapp_url = resolve_notification_whatsapp_url(
        notification,
        company_name=company_name,
    )
    return notification
