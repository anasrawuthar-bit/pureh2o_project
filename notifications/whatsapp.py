from datetime import timedelta
import logging
import re

import requests
from django.conf import settings
from django.db import OperationalError, ProgrammingError
from django.utils import timezone

from accounts.models import SupportSettings
from accounts.support_utils import get_support_contact_data
from products.spare_utils import resolve_spare_schedule

from .models import Notification, WhatsAppDelivery, WhatsAppTemplate
from .redirects import build_client_dashboard_url

logger = logging.getLogger(__name__)

TEMPLATE_VARIABLE_PATTERN = re.compile(r'{{\s*(\d+)\s*}}')

ASSIGNMENT_TEMPLATE_NAME = 'product_assigned_alert'
REPLACEMENT_TEMPLATE_NAME = 'spare_replaced_alert'
REMINDER_TEMPLATE_NAME = 'spare_expiry_alert'


def normalize_whatsapp_delivery_phone(phone):
    raw_phone = (phone or '').strip()
    if not raw_phone:
        return ''

    digits = ''.join(char for char in raw_phone if char.isdigit())
    if not digits:
        return ''

    if raw_phone.startswith('+'):
        return f'+{digits}'
    return digits


def _load_support_settings():
    support_settings = None
    try:
        support_settings = SupportSettings.objects.order_by('id').first()
    except (OperationalError, ProgrammingError):
        support_settings = None
    return support_settings


def _resolve_whatsapp_setting(support_settings, attr_name, env_value):
    stored_value = ''
    if support_settings is not None:
        stored_value = (getattr(support_settings, attr_name, '') or '').strip()
    return stored_value or (env_value or '').strip()


def get_whatsapp_admin_config():
    support_settings = _load_support_settings()
    stored_access_token = (
        (getattr(support_settings, 'whatsapp_access_token', '') or '').strip()
        if support_settings is not None
        else ''
    )
    config = {
        'api_base_url': settings.WHATSAPP_CLOUD_API_BASE_URL.rstrip('/'),
        'api_version': settings.WHATSAPP_CLOUD_API_VERSION.strip() or 'v23.0',
        'business_account_id': _resolve_whatsapp_setting(
            support_settings,
            'whatsapp_business_account_id',
            settings.WHATSAPP_BUSINESS_ACCOUNT_ID,
        ),
        'phone_number_id': _resolve_whatsapp_setting(
            support_settings,
            'whatsapp_phone_number_id',
            settings.WHATSAPP_PHONE_NUMBER_ID,
        ),
        'access_token': _resolve_whatsapp_setting(
            support_settings,
            'whatsapp_access_token',
            settings.WHATSAPP_ACCESS_TOKEN,
        ),
        'stored_access_token': stored_access_token,
        'support_settings': support_settings,
    }
    config['business_account_id_configured'] = bool(config['business_account_id'])
    config['phone_number_id_configured'] = bool(config['phone_number_id'])
    config['access_token_configured'] = bool(config['access_token'])
    config['access_token_saved_in_profile'] = bool(stored_access_token)
    config['is_ready_for_connection_test'] = bool(
        config['business_account_id']
        and config['phone_number_id']
        and config['access_token']
    )
    return config


def get_spare_whatsapp_config():
    support_settings = _load_support_settings()
    admin_config = get_whatsapp_admin_config()

    def template_value(name_attr, language_attr):
        if support_settings is None:
            return '', 'en_US'
        template_name = (getattr(support_settings, name_attr, '') or '').strip()
        template_language = (
            (getattr(support_settings, language_attr, '') or '').strip()
            or 'en_US'
        )
        return template_name, template_language

    reminder_template_name, reminder_template_language = template_value(
        'spare_whatsapp_template_name',
        'spare_whatsapp_template_language',
    )
    assignment_template_name, assignment_template_language = template_value(
        'spare_whatsapp_assignment_template_name',
        'spare_whatsapp_assignment_template_language',
    )
    replacement_template_name, replacement_template_language = template_value(
        'spare_whatsapp_replacement_template_name',
        'spare_whatsapp_replacement_template_language',
    )

    config = {
        'enabled': bool(
            support_settings and support_settings.spare_whatsapp_notifications_enabled
        ),
        'assignment_enabled': bool(
            support_settings and support_settings.spare_whatsapp_assignment_enabled
        ),
        'replacement_enabled': bool(
            support_settings and support_settings.spare_whatsapp_replacement_enabled
        ),
        'reminder_lead_days': (
            support_settings.spare_whatsapp_reminder_lead_days
            if support_settings is not None
            else 30
        ),
        'template_name': reminder_template_name,
        'template_language': reminder_template_language,
        'assignment_template_name': assignment_template_name,
        'assignment_template_language': assignment_template_language,
        'replacement_template_name': replacement_template_name,
        'replacement_template_language': replacement_template_language,
        **admin_config,
    }
    config['any_message_enabled'] = bool(
        config['enabled']
        or config['assignment_enabled']
        or config['replacement_enabled']
    )
    config['is_ready'] = bool(
        config['any_message_enabled']
        and config['phone_number_id']
        and config['access_token']
        and (
            (not config['enabled']) or bool(config['template_name'])
        )
        and (
            (not config['assignment_enabled'])
            or bool(config['assignment_template_name'])
        )
        and (
            (not config['replacement_enabled'])
            or bool(config['replacement_template_name'])
        )
    )
    return config


def get_spare_whatsapp_reminder_lead_days(default=30):
    support_settings = _load_support_settings()
    if support_settings is None:
        return default
    try:
        return max(1, int(support_settings.spare_whatsapp_reminder_lead_days))
    except (TypeError, ValueError):
        return default


def is_client_spare_alert_notification(notification):
    return bool(
        notification
        and notification.notification_type == 'spare_change'
        and (notification.dedupe_key or '').startswith('spare:')
        and getattr(notification.user, 'role', None) == 'client'
    )


def is_client_manual_spare_reminder_notification(notification):
    return bool(
        notification
        and notification.notification_type == 'spare_change'
        and (notification.dedupe_key or '').startswith('manual_spare_reminder:')
        and getattr(notification.user, 'role', None) == 'client'
    )


def is_client_assignment_whatsapp_notification(notification):
    return bool(
        notification
        and notification.notification_type == 'maintenance'
        and (notification.dedupe_key or '').startswith('assignment:')
        and getattr(notification.user, 'role', None) == 'client'
    )


def is_client_replacement_whatsapp_notification(notification):
    return bool(
        notification
        and notification.notification_type == 'spare_change'
        and (notification.dedupe_key or '').startswith('replacement:')
        and getattr(notification.user, 'role', None) == 'client'
    )


def is_client_whatsapp_notification(notification):
    return (
        is_client_spare_alert_notification(notification)
        or is_client_manual_spare_reminder_notification(notification)
        or is_client_assignment_whatsapp_notification(notification)
        or is_client_replacement_whatsapp_notification(notification)
    )


def _notification_whatsapp_enabled(notification, config):
    if (
        is_client_spare_alert_notification(notification)
        or is_client_manual_spare_reminder_notification(notification)
    ):
        return config.get('enabled', False)
    if is_client_assignment_whatsapp_notification(notification):
        return config.get('assignment_enabled', False)
    if is_client_replacement_whatsapp_notification(notification):
        return config.get('replacement_enabled', False)
    return False


def _notification_template_config(notification, config):
    if is_client_manual_spare_reminder_notification(notification):
        return {
            **config,
            'template_name': config.get('template_name', ''),
            'template_language': config.get('template_language', 'en_US') or 'en_US',
        }
    if (
        is_client_spare_alert_notification(notification)
    ):
        return {
            **config,
            'template_name': config.get('template_name', ''),
            'template_language': config.get('template_language', 'en_US') or 'en_US',
        }
    if is_client_assignment_whatsapp_notification(notification):
        return {
            **config,
            'template_name': config.get('assignment_template_name', ''),
            'template_language': (
                config.get('assignment_template_language', 'en_US') or 'en_US'
            ),
        }
    if is_client_replacement_whatsapp_notification(notification):
        return {
            **config,
            'template_name': config.get('replacement_template_name', ''),
            'template_language': (
                config.get('replacement_template_language', 'en_US') or 'en_US'
            ),
        }
    return config


def _target_template_config(message_target, config):
    target = (message_target or 'reminder').strip().lower()
    if target == 'assignment':
        return {
            **config,
            'template_name': config.get('assignment_template_name', ''),
            'template_language': (
                config.get('assignment_template_language', 'en_US') or 'en_US'
            ),
        }
    if target == 'replacement':
        return {
            **config,
            'template_name': config.get('replacement_template_name', ''),
            'template_language': (
                config.get('replacement_template_language', 'en_US') or 'en_US'
            ),
        }
    return {
        **config,
        'template_name': config.get('template_name', ''),
        'template_language': config.get('template_language', 'en_US') or 'en_US',
    }


def prepare_spare_whatsapp_deliveries(notifications):
    config = get_spare_whatsapp_config()
    eligible_notifications = [
        notification
        for notification in notifications
        if (
            notification.id
            and is_client_whatsapp_notification(notification)
            and _notification_whatsapp_enabled(notification, config)
            and _notification_template_config(notification, config).get('template_name')
        )
    ]
    if not eligible_notifications:
        return 0

    notification_ids = [notification.id for notification in eligible_notifications]
    existing_notification_ids = set(
        WhatsAppDelivery.objects.filter(notification_id__in=notification_ids).values_list(
            'notification_id',
            flat=True,
        )
    )

    deliveries_to_create = []
    for notification in eligible_notifications:
        if notification.id in existing_notification_ids:
            continue
        deliveries_to_create.append(
            WhatsAppDelivery(
                notification=notification,
                recipient_phone=normalize_whatsapp_delivery_phone(
                    getattr(notification.user, 'phone', '')
                ),
            )
        )

    if deliveries_to_create:
        WhatsAppDelivery.objects.bulk_create(deliveries_to_create)
    return len(deliveries_to_create)


def prepare_client_whatsapp_delivery(notification):
    return prepare_spare_whatsapp_deliveries([notification])


def _spare_due_lines(client_product):
    lines = []
    spares = client_product.product.spares.all().order_by('name', 'id')
    for spare in spares:
        state = resolve_spare_schedule(client_product, spare)
        due_text = state['due_date'].strftime('%b %d, %Y')
        lines.append(f'{spare.name}: next due {due_text}')
    return lines


def _first_spare_due_parts(client_product):
    spare = client_product.product.spares.all().order_by('name', 'id').first()
    if spare is None:
        return 'Spare', 'not set', ''
    state = resolve_spare_schedule(client_product, spare)
    return (
        spare.name,
        state['due_date'].strftime('%b %d, %Y'),
        str(state['days_left']),
    )


def _absolute_app_url(path):
    cleaned_path = str(path or '').strip()
    if not cleaned_path:
        return ''
    public_base_url = (getattr(settings, 'PUBLIC_BASE_URL', '') or '').strip().rstrip('/')
    if not public_base_url:
        return cleaned_path
    return f'{public_base_url}/{cleaned_path.lstrip("/")}'


def _client_product_from_dedupe(notification, prefix):
    parts = (notification.dedupe_key or '').split(':')
    if len(parts) < 2 or parts[0] != prefix or not parts[1].isdigit():
        return None
    try:
        from products.models import ClientProduct

        return (
            ClientProduct.objects.select_related('client', 'product')
            .prefetch_related('product__spares')
            .get(id=int(parts[1]))
        )
    except Exception:
        return None


def _spare_from_dedupe(notification, prefix):
    parts = (notification.dedupe_key or '').split(':')
    if len(parts) < 3 or parts[0] != prefix or not parts[2].isdigit():
        return None
    try:
        from products.models import Spare

        return Spare.objects.get(id=int(parts[2]))
    except Exception:
        return None


def _client_product_from_manual_reminder(notification):
    parts = (notification.dedupe_key or '').split(':')
    if len(parts) < 5 or parts[0] != 'manual_spare_reminder' or not parts[3].isdigit():
        return None
    try:
        from products.models import ClientProduct

        return (
            ClientProduct.objects.select_related('client', 'product')
            .prefetch_related('product__spares')
            .get(id=int(parts[3]))
        )
    except Exception:
        return None


def _spare_from_manual_reminder(notification):
    parts = (notification.dedupe_key or '').split(':')
    if len(parts) < 5 or parts[0] != 'manual_spare_reminder' or not parts[4].isdigit():
        return None
    try:
        from products.models import Spare

        return Spare.objects.get(id=int(parts[4]))
    except Exception:
        return None


def build_assignment_whatsapp_notification(client_product):
    message_parts = [
        f'{client_product.product.name} has been assigned to your account.',
        'View your dashboard for the full spare schedule.',
    ]
    return Notification(
        user=client_product.client,
        title='Product Assigned',
        message=' '.join(message_parts),
        notification_type='maintenance',
        redirect_url='',
        dedupe_key=f'assignment:{client_product.id}',
    )


def create_assignment_whatsapp_notification(client_product, redirect_url=''):
    notification = build_assignment_whatsapp_notification(client_product)
    notification.redirect_url = redirect_url
    notification.save()
    config = get_spare_whatsapp_config()
    if config.get('assignment_enabled'):
        created_count = prepare_client_whatsapp_delivery(notification)
        if created_count:
            deliver_pending_spare_whatsapp_notifications()
    return notification


def create_replacement_whatsapp_notification(
    client_product,
    spare,
    next_due_date,
    note='',
    redirect_url='',
):
    due_text = next_due_date.strftime('%b %d, %Y') if next_due_date else 'not set'
    message = (
        f'{spare.name} for {client_product.product.name} has been marked as replaced. '
        f'Next due date: {due_text}.'
    )
    if note:
        message = f'{message} {note}'
    notification = Notification.objects.create(
        user=client_product.client,
        title='Spare Replacement Completed',
        message=message,
        notification_type='spare_change',
        redirect_url=redirect_url,
        dedupe_key=(
            f'replacement:{client_product.id}:{spare.id}:'
            f'{timezone.now().isoformat()}'
        ),
    )
    config = get_spare_whatsapp_config()
    if config.get('replacement_enabled'):
        created_count = prepare_client_whatsapp_delivery(notification)
        if created_count:
            deliver_pending_spare_whatsapp_notifications()
    return notification


def backfill_recent_spare_whatsapp_deliveries(lookback_days=None):
    if lookback_days is None:
        lookback_days = settings.WHATSAPP_DELIVERY_LOOKBACK_DAYS
    try:
        lookback_days = max(int(lookback_days), 0)
    except (TypeError, ValueError):
        lookback_days = settings.WHATSAPP_DELIVERY_LOOKBACK_DAYS

    cutoff = timezone.now() - timedelta(days=lookback_days)
    recent_notifications = list(
        Notification.objects.select_related('user')
        .filter(
            user__role='client',
            whatsapp_delivery__isnull=True,
            created_at__gte=cutoff,
        )
        .order_by('created_at')
    )
    return prepare_spare_whatsapp_deliveries(recent_notifications)


def build_spare_whatsapp_message_text(notification):
    support_data = get_support_contact_data()
    company_name = (support_data.get('company_name') or 'Pure H2O').strip()
    support_phone = normalize_whatsapp_delivery_phone(
        support_data.get('support_phone', '')
    )
    reminder_text = (notification.message or '').strip()
    message = (
        f'Hello {notification.user.username}, this is {company_name}. {reminder_text} '
        'Please contact support to schedule the replacement if needed.'
    ).strip()
    if support_phone:
        message = f'{message} Support: {support_phone}.'
    return message


def _template_body_placeholder_count(config):
    template_name = (config.get('template_name') or '').strip()
    template_language = (config.get('template_language') or '').strip()
    if not template_name:
        return 0

    try:
        template = WhatsAppTemplate.objects.filter(
            name=template_name,
            language=template_language,
        ).first()
    except (OperationalError, ProgrammingError):
        template = None

    if template is None:
        return 0 if template_name == 'hello_world' else 1

    max_placeholder = 0
    components = template.raw_payload.get('components') or []
    for component in components:
        if (component.get('type') or '').upper() != 'BODY':
            continue
        for match in TEMPLATE_VARIABLE_PATTERN.finditer(component.get('text') or ''):
            max_placeholder = max(max_placeholder, int(match.group(1)))
    return max_placeholder


def _body_parameters(values, count):
    clean_values = [str(value or '').strip() for value in values if str(value or '').strip()]
    if not clean_values:
        clean_values = ['Pure H2O WhatsApp message']

    parameters = []
    for index in range(count):
        value = clean_values[index] if index < len(clean_values) else clean_values[-1]
        parameters.append(
            {
                'type': 'text',
                'text': value,
            }
        )
    return parameters


def _template_payload(config, recipient_phone, body_values):
    payload = {
        'messaging_product': 'whatsapp',
        'recipient_type': 'individual',
        'to': recipient_phone,
        'type': 'template',
        'template': {
            'name': config['template_name'],
            'language': {
                'code': config['template_language'],
            },
        },
    }

    placeholder_count = config.get('_placeholder_count_override')
    if placeholder_count is None:
        placeholder_count = _template_body_placeholder_count(config)
    if placeholder_count:
        payload['template']['components'] = [
            {
                'type': 'body',
                'parameters': _body_parameters(body_values, placeholder_count),
            }
        ]
    return payload


def build_spare_whatsapp_payload(notification, config, recipient_phone):
    message_text = build_spare_whatsapp_message_text(notification)
    template_name = (config.get('template_name') or '').strip()
    placeholder_count = _template_body_placeholder_count(config)

    if template_name == ASSIGNMENT_TEMPLATE_NAME or is_client_assignment_whatsapp_notification(notification):
        client_product = _client_product_from_dedupe(notification, 'assignment')
        if client_product is not None:
            dashboard_link = _absolute_app_url(build_client_dashboard_url())
            if placeholder_count >= 3:
                body_values = [
                    getattr(notification.user, 'username', ''),
                    client_product.product.name,
                    dashboard_link,
                ]
            else:
                body_values = [
                    client_product.product.name,
                    dashboard_link,
                ]
        else:
            body_values = [message_text]
    elif template_name == REPLACEMENT_TEMPLATE_NAME or is_client_replacement_whatsapp_notification(notification):
        client_product = _client_product_from_dedupe(notification, 'replacement')
        spare = _spare_from_dedupe(notification, 'replacement')
        if client_product is not None:
            spare_name = spare.name if spare is not None else 'Spare'
            _first_spare_name, due_date, _days_left = _first_spare_due_parts(client_product)
            if placeholder_count >= 4:
                body_values = [
                    getattr(notification.user, 'username', ''),
                    spare_name,
                    client_product.product.name,
                    due_date,
                ]
            else:
                body_values = [
                    spare_name,
                    client_product.product.name,
                    due_date,
                ]
        else:
            body_values = [message_text]
    elif is_client_manual_spare_reminder_notification(notification):
        client_product = _client_product_from_manual_reminder(notification)
        spare = _spare_from_manual_reminder(notification)
        if client_product is not None and spare is not None:
            state = resolve_spare_schedule(client_product, spare)
            spare_name = spare.name
            product_name = client_product.product.name
            days_left = str(state['days_left'])
            due_date = state['due_date'].strftime('%b %d, %Y')
        else:
            spare_name = (notification.title or 'Spare Replacement Reminder').strip()
            product_name = (notification.message or '').strip()
            days_left = ''
            due_date = ''
        if placeholder_count >= 3:
            body_values = [
                getattr(notification.user, 'username', ''),
                spare_name,
                product_name,
                days_left,
                due_date,
            ]
        else:
            body_values = [message_text]
    elif (
        template_name == REMINDER_TEMPLATE_NAME
        or is_client_spare_alert_notification(notification)
    ):
        client_product = _client_product_from_dedupe(notification, 'spare')
        spare = _spare_from_dedupe(notification, 'spare')
        if client_product is not None:
            spare_name = spare.name if spare is not None else 'Spare'
            state = resolve_spare_schedule(client_product, spare) if spare is not None else None
            if placeholder_count >= 5:
                body_values = [
                    getattr(notification.user, 'username', ''),
                    spare_name,
                    client_product.product.name,
                    str(state['days_left']) if state else '',
                    state['due_date'].strftime('%b %d, %Y') if state else '',
                ]
            else:
                body_values = [
                    spare_name,
                    client_product.product.name,
                    str(state['days_left']) if state else '',
                    state['due_date'].strftime('%b %d, %Y') if state else '',
                ]
        else:
            body_values = [message_text]
    elif placeholder_count <= 1:
        body_values = [message_text]
    else:
        body_values = [
            getattr(notification.user, 'username', ''),
            f'PH2O-{notification.id or "TEST"}',
            (notification.title or 'Pure H2O service').strip(),
            message_text,
            'pending',
        ]
    return _template_payload(
        config=config,
        recipient_phone=recipient_phone,
        body_values=body_values,
    )


def build_template_text_payload(message_text, config, recipient_phone):
    return _template_payload(
        config=config,
        recipient_phone=recipient_phone,
        body_values=[message_text],
    )


def _extract_whatsapp_error_message(payload):
    if not isinstance(payload, dict):
        return 'Unknown WhatsApp API error.'

    error = payload.get('error')
    if isinstance(error, dict):
        message = (error.get('message') or '').strip()
        code = error.get('code')
        error_data = error.get('error_data') or {}
        details = (error_data.get('details') or '').strip()
        parts = [part for part in [message, details] if part]
        if code:
            parts.append(f'code={code}')
        if parts:
            return ' | '.join(parts)

    return 'Unknown WhatsApp API error.'


def send_test_whatsapp_message(recipient_phone, message_target='reminder', message_text=''):
    config = get_spare_whatsapp_config()
    delivery_config = _target_template_config(message_target, config)
    if not delivery_config.get('template_name'):
        delivery_config = {
            **delivery_config,
            'template_name': 'hello_world',
            'template_language': 'en_US',
        }
    summary = {
        'ready': False,
        'sent': False,
        'external_message_id': '',
        'error': '',
        'template_name': delivery_config.get('template_name', ''),
        'template_language': delivery_config.get('template_language', ''),
        'recipient_phone': normalize_whatsapp_delivery_phone(recipient_phone),
    }

    if not (
        delivery_config.get('phone_number_id')
        and delivery_config.get('access_token')
    ):
        summary['error'] = 'Meta API credentials are incomplete.'
        return summary

    if not summary['recipient_phone']:
        summary['error'] = 'Recipient phone number is missing or invalid.'
        return summary

    summary['ready'] = True
    text = (
        (message_text or '').strip()
        or 'Pure H2O WhatsApp test message. Your Meta Cloud API setup is working.'
    )
    url = (
        f"{delivery_config['api_base_url']}/{delivery_config['api_version']}/"
        f"{delivery_config['phone_number_id']}/messages"
    )
    try:
        response = requests.post(
            url,
            headers={
                'Authorization': f"Bearer {delivery_config['access_token']}",
                'Content-Type': 'application/json',
            },
            json=build_template_text_payload(
                message_text=text,
                config=delivery_config,
                recipient_phone=summary['recipient_phone'],
            ),
            timeout=settings.WHATSAPP_REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        summary['error'] = str(exc)
        return summary

    response_payload = {}
    try:
        response_payload = response.json()
    except ValueError:
        response_payload = {}

    if response.ok:
        messages = response_payload.get('messages') or []
        if messages and isinstance(messages[0], dict):
            summary['external_message_id'] = (messages[0].get('id') or '').strip()
        summary['sent'] = True
        return summary

    summary['error'] = _extract_whatsapp_error_message(response_payload)
    return summary


def _mark_delivery_failed(delivery, recipient_phone, error_message, config):
    delivery.recipient_phone = recipient_phone
    delivery.template_name = config.get('template_name', '')
    delivery.template_language = config.get('template_language', '')
    delivery.status = WhatsAppDelivery.STATUS_FAILED
    delivery.last_error = (error_message or '').strip()[:2000]
    delivery.attempted_at = timezone.now()
    delivery.save(
        update_fields=[
            'recipient_phone',
            'template_name',
            'template_language',
            'status',
            'last_error',
            'attempted_at',
            'updated_at',
        ]
    )


def deliver_pending_spare_whatsapp_notifications(limit=None):
    config = get_spare_whatsapp_config()
    delivery_ready = bool(
        config['any_message_enabled']
        and config['phone_number_id']
        and config['access_token']
    )
    summary = {
        'ready': delivery_ready,
        'attempted': 0,
        'sent': 0,
        'failed': 0,
        'created': 0,
    }

    if not delivery_ready:
        return summary

    queryset = (
        WhatsAppDelivery.objects.select_related('notification', 'notification__user')
        .filter(status__in=[WhatsAppDelivery.STATUS_PENDING, WhatsAppDelivery.STATUS_FAILED])
        .filter(notification__user__role='client')
        .order_by('created_at')
    )
    if limit is not None:
        queryset = queryset[:limit]

    url = (
        f"{config['api_base_url']}/{config['api_version']}/"
        f"{config['phone_number_id']}/messages"
    )
    headers = {
        'Authorization': f"Bearer {config['access_token']}",
        'Content-Type': 'application/json',
    }

    for delivery in queryset:
        notification = delivery.notification
        if not is_client_whatsapp_notification(notification):
            continue
        if not _notification_whatsapp_enabled(notification, config):
            continue
        delivery_config = _notification_template_config(notification, config)
        if not delivery_config.get('template_name'):
            _mark_delivery_failed(
                delivery,
                recipient_phone=delivery.recipient_phone,
                error_message='WhatsApp template is missing for this message type.',
                config=delivery_config,
            )
            summary['attempted'] += 1
            summary['failed'] += 1
            continue

        recipient_phone = normalize_whatsapp_delivery_phone(
            getattr(notification.user, 'phone', '')
        )
        if not recipient_phone:
            _mark_delivery_failed(
                delivery,
                recipient_phone='',
                error_message='Recipient phone number is missing or invalid.',
                config=delivery_config,
            )
            summary['attempted'] += 1
            summary['failed'] += 1
            continue

        payload = build_spare_whatsapp_payload(
            notification=notification,
            config=delivery_config,
            recipient_phone=recipient_phone,
        )

        try:
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=settings.WHATSAPP_REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            logger.warning(
                'WhatsApp delivery request failed for notification %s: %s',
                notification.id,
                exc,
            )
            _mark_delivery_failed(
                delivery,
                recipient_phone=recipient_phone,
                error_message=str(exc),
                config=delivery_config,
            )
            summary['attempted'] += 1
            summary['failed'] += 1
            continue

        summary['attempted'] += 1
        response_payload = {}
        try:
            response_payload = response.json()
        except ValueError:
            response_payload = {}

        if response.ok:
            external_message_id = ''
            messages = response_payload.get('messages') or []
            if messages and isinstance(messages[0], dict):
                external_message_id = (messages[0].get('id') or '').strip()

            delivery.recipient_phone = recipient_phone
            delivery.template_name = delivery_config['template_name']
            delivery.template_language = delivery_config['template_language']
            delivery.status = WhatsAppDelivery.STATUS_SENT
            delivery.external_message_id = external_message_id
            delivery.last_error = ''
            delivery.attempted_at = timezone.now()
            delivery.sent_at = delivery.attempted_at
            delivery.save(
                update_fields=[
                    'recipient_phone',
                    'template_name',
                    'template_language',
                    'status',
                    'external_message_id',
                    'last_error',
                    'attempted_at',
                    'sent_at',
                    'updated_at',
                ]
            )
            summary['sent'] += 1
            continue

        _mark_delivery_failed(
            delivery,
            recipient_phone=recipient_phone,
            error_message=_extract_whatsapp_error_message(response_payload),
            config=delivery_config,
        )
        summary['failed'] += 1

    return summary
