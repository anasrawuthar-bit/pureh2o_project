from datetime import timedelta
import json
import uuid
from urllib.parse import urlencode

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.db.models import Count, Prefetch, Q, Value
from django.db.models.functions import Replace
from django.http import JsonResponse
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.utils.dateparse import parse_date
from .models import (
    SupportCallLog,
    SupportSettings,
    User,
)
from .profile_history import TRACKED_PROFILE_FIELDS, record_profile_history
from .support_utils import get_support_contact_data
from notifications.models import (
    Notification,
    SpareReminderSendLog,
    WhatsAppDelivery,
    WhatsAppTemplate,
)
from notifications.redirects import (
    build_client_dashboard_url,
    build_client_product_detail_url,
    build_whatsapp_url,
    enrich_notification,
    build_pending_approvals_url,
    resolve_notification_redirect,
)
from notifications.services import (
    collect_spare_alerts_for_user,
    sync_spare_notifications_for_user,
)
from notifications.whatsapp import (
    create_assignment_whatsapp_notification,
    deliver_pending_spare_whatsapp_notifications,
    get_spare_whatsapp_config,
    prepare_client_whatsapp_delivery,
    send_test_whatsapp_message,
)
from notifications.whatsapp_admin import (
    WhatsAppAdminError,
    create_spare_template,
    import_whatsapp_templates,
    test_whatsapp_connection,
)
from products.models import ClientProduct, Product, SpareHistory
from products.assignment_utils import parse_assignment_datetime, parse_warranty_payload
from products.spare_utils import resolve_spare_schedule, status_for_days_left

User = get_user_model()

DEFAULT_COUNTRY_CODE = '+971'
COUNTRY_CODE_OPTIONS = [
    '+971',  # UAE
    '+966',  # Saudi Arabia
    '+965',  # Kuwait
    '+974',  # Qatar
    '+973',  # Bahrain
    '+968',  # Oman
    '+91',   # India
    '+92',   # Pakistan
    '+880',  # Bangladesh
    '+1',    # US/Canada
    '+44',   # UK
]

WHATSAPP_TEMPLATE_DRAFTS = [
    {
        'target': 'assignment',
        'label': 'Product Assignment',
        'name': 'product_assigned_alert',
        'language': 'en_US',
        'variables': '{client_name}, {product_name}, {dashboard_link}',
        'body': (
            'Pure H2O update:\n\n'
            'Hello {client_name}, this is Pure H2O. {product_name} has been assigned '
            'to your account. View your dashboard for the full spare schedule: '
            '{dashboard_link}\n\n'
            'Thank you for choosing Pure H2O.'
        ),
    },
    {
        'target': 'replacement',
        'label': 'Replacement Completed',
        'name': 'spare_replaced_alert',
        'language': 'en_US',
        'variables': '{client_name}, {filter_name}, {product_name}, {due_date}',
        'body': (
            'Pure H2O service update:\n\n'
            'Hello {client_name}, this is Pure H2O. {filter_name} for {product_name} '
            'has been marked as replaced. Next due date: {due_date}.\n\n'
            'Thank you.'
        ),
    },
    {
        'target': 'reminder',
        'label': 'Spare Expiry Reminder',
        'name': 'spare_expiry_alert',
        'language': 'en_US',
        'variables': '{client_name}, {filter_name}, {product_name}, {days_left}, {due_date}',
        'body': (
            'Pure H2O reminder:\n\n'
            'Hello {client_name}, this is Pure H2O. {filter_name} for {product_name} '
            'is due in {days_left} day(s). Next due date: {due_date}.\n\n'
            'Please contact support if service is needed.'
        ),
    },
]


def _phone_digits_only(value):
    return ''.join(char for char in (value or '') if char.isdigit())


def _normalize_country_code(value):
    digits = _phone_digits_only(value)
    if not digits:
        return DEFAULT_COUNTRY_CODE
    return f'+{digits}'


def _compose_phone_with_country_code(country_code, local_number):
    local_digits = _phone_digits_only(local_number)
    if not local_digits:
        return ''
    return f'{_normalize_country_code(country_code)}{local_digits}'


def _split_phone_country_code_and_local(phone_value):
    digits = _phone_digits_only(phone_value)
    if not digits:
        return DEFAULT_COUNTRY_CODE, ''

    for code in sorted(COUNTRY_CODE_OPTIONS, key=len, reverse=True):
        code_digits = code.lstrip('+')
        if digits.startswith(code_digits) and len(digits) > len(code_digits):
            return code, digits[len(code_digits):]

    return DEFAULT_COUNTRY_CODE, digits


def _client_profile_requires_setup(user):
    if getattr(user, 'role', None) != 'client':
        return False
    return not bool((user.phone or '').strip() and (user.address or '').strip())


def _admin_whatsapp_redirect():
    return redirect('whatsapp_integration')


def _build_profile_context(
    request,
    *,
    support_settings_obj=None,
    form_data=None,
    is_edit_mode=False,
    base_template='base.html',
):
    context = {
        'user': request.user,
        'support_settings': support_settings_obj,
        'form_data': form_data,
        'is_edit_mode': is_edit_mode,
        'base_template': base_template,
        'country_code_options': COUNTRY_CODE_OPTIONS,
    }

    return context


def _default_whatsapp_test_recipient(support_settings_obj, user=None):
    support_phone = (
        support_settings_obj.support_phone
        if support_settings_obj and support_settings_obj.support_phone
        else ''
    )
    user_phone = getattr(user, 'phone', '') or ''
    return support_phone or user_phone


def _build_whatsapp_integration_context(
    *,
    support_settings_obj=None,
    form_data=None,
    user=None,
):
    if support_settings_obj is None:
        support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)

    return {
        'support_settings': support_settings_obj,
        'form_data': form_data,
        'default_test_recipient_phone': _default_whatsapp_test_recipient(
            support_settings_obj,
            user,
        ),
        'whatsapp_template_drafts': WHATSAPP_TEMPLATE_DRAFTS,
        'whatsapp_config_status': get_spare_whatsapp_config(),
        'whatsapp_templates': list(
            WhatsAppTemplate.objects.order_by('name', 'language')
        ),
    }


def register(request):
    form_data = {
        'username': '',
        'email': '',
        'phone': '',
        'address': '',
    }

    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        email = (request.POST.get('email') or '').strip()
        password = request.POST.get('password') or ''
        phone = (request.POST.get('phone') or '').strip()
        address = (request.POST.get('address') or '').strip()
        confirm_password = request.POST.get('confirm_password')
        if confirm_password is None:
            confirm_password = request.POST.get('password2')

        form_data = {
            'username': username,
            'email': email,
            'phone': phone,
            'address': address,
        }

        validation_errors = []
        if not username:
            validation_errors.append('Username is required.')
        elif User.objects.filter(username__iexact=username).exists():
            validation_errors.append('Username is already in use.')

        if email:
            try:
                validate_email(email)
            except ValidationError:
                validation_errors.append('Enter a valid email address.')
            else:
                if User.objects.filter(email__iexact=email).exists():
                    validation_errors.append('Email is already in use.')

        if not password:
            validation_errors.append('Password is required.')
        if confirm_password is not None:
            if not confirm_password:
                validation_errors.append('Confirm password is required.')
            elif password != confirm_password:
                validation_errors.append('Password and confirm password do not match.')

        if phone and User.objects.filter(phone=phone).exists():
            validation_errors.append('Mobile number is already in use.')

        if validation_errors:
            for error in validation_errors:
                messages.error(request, error)
            return render(
                request,
                'accounts/register.html',
                {'form_data': form_data},
            )

        User.objects.create_user(
            username=username,
            email=email,
            password=password,
            phone=phone,
            address=address,
        )
        
        # Notify admin
        admin_users = User.objects.filter(role='admin')
        for admin in admin_users:
            Notification.objects.create(
                user=admin,
                title='New Client Registration',
                message=f'New client {username} has registered and needs approval.',
                notification_type='registration',
                redirect_url=build_pending_approvals_url(),
            )
        
        messages.success(request, 'Registration successful! Wait for admin approval.')
        return redirect('login')
    
    return render(
        request,
        'accounts/register.html',
        {'form_data': form_data},
    )


def password_reset_request(request):
    return render(request, 'registration/password_reset_form.html')


@login_required
def dashboard(request):
    if request.user.role == 'admin':
        return redirect('admin_dashboard')
    if _client_profile_requires_setup(request.user):
        messages.info(
            request,
            'Complete your profile (phone and address) before using dashboard features.',
        )
        return redirect('profile')
    else:
        return redirect('client_dashboard')

@login_required
def client_dashboard(request):
    if _client_profile_requires_setup(request.user):
        messages.info(
            request,
            'Complete your profile (phone and address) before using dashboard features.',
        )
        return redirect('profile')
    sync_spare_notifications_for_user(request.user)
    due_soon_days = getattr(request.user, 'spare_alert_lead_days', 30)
    client_products = (
        ClientProduct.objects.filter(client=request.user, is_active=True)
        .select_related('product')
        .order_by('-assigned_date')
    )
    spare_alerts = collect_spare_alerts_for_user(
        request.user,
        lookahead_days=due_soon_days,
        due_soon_days=due_soon_days,
    )
    return render(
        request,
        'accounts/client_dashboard.html',
        {
            'products': client_products,
            'spare_alerts': spare_alerts,
        },
    )


def _spare_alert_key(alert):
    return (
        f"{alert['client_product_id']}:"
        f"{alert['spare_id']}:"
        f"{alert['due_date'].isoformat()}"
    )


def _enrich_admin_spare_alerts_with_reminder_status(alerts):
    for alert in alerts:
        alert['alert_key'] = _spare_alert_key(alert)
        row_logs = list(
            SpareReminderSendLog.objects.filter(
                client_product_id=alert['client_product_id'],
                spare_id=alert['spare_id'],
                due_date=alert['due_date'],
            ).order_by('-created_at')
        )
        sent_count = sum(
            1 for log in row_logs if log.status == SpareReminderSendLog.STATUS_SENT
        )
        latest_log = row_logs[0] if row_logs else None
        alert['reminder_sent_count'] = sent_count
        alert['reminder_latest_status'] = latest_log.status if latest_log else ''
        alert['reminder_latest_error'] = latest_log.error if latest_log else ''


def _admin_dashboard_spare_alerts(request, days_filter):
    spare_alerts = collect_spare_alerts_for_user(
        request.user,
        lookahead_days=days_filter,
    )
    company_name = get_support_contact_data().get('company_name', 'Pure H2O')
    for alert in spare_alerts:
        alert['whatsapp_url'] = ''
        phone = getattr(alert.get('client'), 'phone', '')
        if not phone:
            continue
        if alert['status'] == 'overdue':
            reminder_status = f"overdue by {alert['days_overdue']} day(s)"
        elif alert['status'] == 'due_today':
            reminder_status = 'due today'
        else:
            reminder_status = f"due in {alert['days_left']} day(s)"
        reminder_message = (
            f"Hello {alert['client_username']}, this is {company_name}. "
            f"Reminder: {alert['spare_name']} for {alert['product_name']} is {reminder_status}. "
            "Please confirm replacement status."
        )
        alert['whatsapp_url'] = build_whatsapp_url(phone, reminder_message)
    _enrich_admin_spare_alerts_with_reminder_status(spare_alerts)
    return spare_alerts


@login_required
def admin_dashboard(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    days_filter_raw = (request.GET.get('days') or '10').strip()
    try:
        days_filter = int(days_filter_raw)
    except ValueError:
        days_filter = 10
    if days_filter <= 0:
        days_filter = 10

    sync_spare_notifications_for_user(request.user)
    total_clients = User.objects.filter(role='client').count()
    pending_clients = User.objects.filter(role='client', is_approved=False).count()
    assigned_clients = User.objects.filter(role='client', is_approved=True).count()
    total_products = Product.objects.count()

    spare_alerts = _admin_dashboard_spare_alerts(request, days_filter)

    overdue_alerts = [alert for alert in spare_alerts if alert['status'] == 'overdue']
    due_soon_alerts = [
        alert
        for alert in spare_alerts
        if alert['status'] in ['due_today', 'due_soon']
    ]

    return render(
        request,
        'admin/dashboard.html',
        {
            'total_clients': total_clients,
            'pending_clients': pending_clients,
            'assigned_clients': assigned_clients,
            'total_products': total_products,
            'spare_alerts': spare_alerts[:10],
            'spare_alert_total': len(spare_alerts),
            'spare_alert_limit': 10,
            'overdue_alert_count': len(overdue_alerts),
            'due_soon_alert_count': len(due_soon_alerts),
            'days_filter': days_filter,
            'days_filter_options': [5, 10, 15, 20, 30, 45, 60, 90],
        },
    )


def _manual_spare_reminder_config_error(config):
    if not config.get('enabled'):
        return 'WhatsApp spare reminder notifications are disabled.'
    if not config.get('phone_number_id'):
        return 'WhatsApp phone number ID is not configured.'
    if not config.get('access_token'):
        return 'WhatsApp access token is not configured.'
    if not config.get('template_name'):
        return 'WhatsApp spare expiry reminder template is not configured.'
    return ''


def _manual_spare_reminder_status(alert):
    if alert['status'] == 'overdue':
        return f"overdue by {alert['days_overdue']} day(s)"
    if alert['status'] == 'due_today':
        return 'due today'
    return f"due in {alert['days_left']} day(s)"


@login_required
def send_dashboard_spare_reminders(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    if request.method != 'POST':
        return redirect('admin_dashboard')

    days_filter_raw = (request.POST.get('days') or '10').strip()
    try:
        days_filter = int(days_filter_raw)
    except ValueError:
        days_filter = 10
    if days_filter <= 0:
        days_filter = 10

    selected_keys = set(request.POST.getlist('selected_alert_keys'))
    redirect_url = f"{reverse('admin_dashboard')}?{urlencode({'days': days_filter})}"
    if not selected_keys:
        messages.warning(request, 'Select at least one spare reminder to send.')
        return redirect(redirect_url)

    visible_alerts = _admin_dashboard_spare_alerts(request, days_filter)[:10]
    selected_alerts = [
        alert for alert in visible_alerts if alert.get('alert_key') in selected_keys
    ]
    if not selected_alerts:
        messages.warning(request, 'Selected reminders are no longer visible on the dashboard.')
        return redirect(redirect_url)

    config = get_spare_whatsapp_config()
    config_error = _manual_spare_reminder_config_error(config)
    batch_id = uuid.uuid4().hex
    sent_rows = 0
    failed_rows = 0
    skipped_rows = 0

    for alert in selected_alerts:
        client = alert['client']
        phone = getattr(client, 'phone', '')
        row_error = config_error
        if not row_error and not phone:
            row_error = 'Client phone number is missing.'

        if row_error:
            SpareReminderSendLog.objects.create(
                batch_id=batch_id,
                admin=request.user,
                client=client,
                client_product_id=alert['client_product_id'],
                spare_id=alert['spare_id'],
                due_date=alert['due_date'],
                status=SpareReminderSendLog.STATUS_SKIPPED,
                error=row_error,
            )
            skipped_rows += 1
            continue

        reminder_line = (
            f"{alert['spare_name']} for {alert['product_name']} - "
            f"{alert['due_date'].strftime('%b %d, %Y')} "
            f"({_manual_spare_reminder_status(alert)})"
        )
        notification = Notification.objects.create(
            user=client,
            title='Spare Replacement Reminder',
            message=reminder_line,
            notification_type='spare_change',
            redirect_url=build_client_product_detail_url(alert['client_product_id']),
            dedupe_key=(
                f"manual_spare_reminder:{batch_id}:{client.id}:"
                f"{alert['client_product_id']}:{alert['spare_id']}:"
                f"{alert['due_date'].isoformat()}"
            ),
        )
        prepare_client_whatsapp_delivery(notification)
        deliver_pending_spare_whatsapp_notifications()
        delivery = (
            WhatsAppDelivery.objects.filter(notification=notification)
            .order_by('-created_at')
            .first()
        )

        if delivery and delivery.status == 'sent':
            row_status = SpareReminderSendLog.STATUS_SENT
            row_error = ''
            sent_rows += 1
        else:
            row_status = SpareReminderSendLog.STATUS_FAILED
            row_error = (
                delivery.last_error
                if delivery and delivery.last_error
                else 'WhatsApp delivery failed.'
            )
            failed_rows += 1

        SpareReminderSendLog.objects.create(
            batch_id=batch_id,
            admin=request.user,
            client=client,
            client_product_id=alert['client_product_id'],
            spare_id=alert['spare_id'],
            due_date=alert['due_date'],
            status=row_status,
            error=row_error,
            client_notification=notification,
            whatsapp_delivery=delivery,
        )

    summary_parts = []
    if sent_rows:
        summary_parts.append(f'{sent_rows} reminder(s) sent')
    if failed_rows:
        summary_parts.append(f'{failed_rows} failed')
    if skipped_rows:
        summary_parts.append(f'{skipped_rows} skipped')
    summary_text = ', '.join(summary_parts) or 'No reminders sent'
    Notification.objects.create(
        user=request.user,
        title='Dashboard Spare Reminder Summary',
        message=(
            f'{summary_text}. Rows: {sent_rows} sent, '
            f'{failed_rows} failed, {skipped_rows} skipped.'
        ),
        notification_type='spare_change',
        redirect_url=redirect_url,
        dedupe_key=f'manual_spare_reminder_summary:{batch_id}',
    )

    if sent_rows and not failed_rows and not skipped_rows:
        messages.success(request, summary_text + '.')
    elif sent_rows:
        messages.warning(request, summary_text + '.')
    else:
        messages.error(request, summary_text + '.')
    return redirect(redirect_url)


@login_required
def manage_users(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    add_client_errors = []
    add_client_form = {}

    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        email = (request.POST.get('email') or '').strip()
        password = request.POST.get('password') or ''
        phone = (request.POST.get('phone') or '').strip()
        address = (request.POST.get('address') or '').strip()
        location = (request.POST.get('location') or '').strip()

        add_client_form = {
            'username': username,
            'email': email,
            'phone': phone,
            'address': address,
            'location': location,
        }

        if not username:
            add_client_errors.append('Username is required.')
        elif User.objects.filter(username__iexact=username).exists():
            add_client_errors.append('Username is already in use.')

        if email:
            try:
                from django.core.validators import validate_email as _ve
                _ve(email)
            except Exception:
                add_client_errors.append('Enter a valid email address.')
            else:
                if User.objects.filter(email__iexact=email).exists():
                    add_client_errors.append('Email is already in use.')

        if not password:
            add_client_errors.append('Password is required.')

        if phone and User.objects.filter(phone=phone).exists():
            add_client_errors.append('Phone number is already in use.')

        if not add_client_errors:
            User.objects.create_user(
                username=username,
                email=email,
                password=password,
                phone=phone,
                address=address,
                location=location,
            )
            messages.success(
                request,
                f'Client "{username}" created. Assign a machine from Pending Approvals.',
            )
            return redirect('pending_approvals')

    clients = User.objects.filter(role='client').order_by('-created_at')
    return render(request, 'admin/manage_users.html', {
        'clients': clients,
        'add_client_errors': add_client_errors,
        'add_client_form': add_client_form,
    })


@login_required
def toggle_user_status(request, user_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    user = get_object_or_404(User, id=user_id)
    user.is_active = not user.is_active
    user.save()
    
    status = 'activated' if user.is_active else 'deactivated'
    messages.success(request, f'User {user.username} has been {status}.')
    return redirect('manage_users')

@login_required
def notifications_list(request):
    sync_spare_notifications_for_user(request.user)
    notifications = list(
        Notification.objects.filter(user=request.user).order_by('-created_at')
    )
    company_name = get_support_contact_data().get('company_name', 'Pure H2O')
    notifications_list_url = reverse('notifications_list')
    notifications_to_update = []
    for notification in notifications:
        enrich_notification(notification, company_name=company_name)
        resolved_redirect_url = (notification.resolved_redirect_url or '').strip()
        if (
            not notification.redirect_url
            and resolved_redirect_url
            and resolved_redirect_url != notifications_list_url
        ):
            notification.redirect_url = resolved_redirect_url
            notifications_to_update.append(notification)

    if notifications_to_update:
        Notification.objects.bulk_update(notifications_to_update, ['redirect_url'])

    template_name = (
        'admin/notifications.html'
        if request.user.role == 'admin'
        else 'notifications/list.html'
    )
    return render(request, template_name, {'notifications': notifications})


@login_required
def mark_notification_read(request, notification_id):
    if request.method not in {'GET', 'POST'}:
        return redirect('notifications_list')

    notification = get_object_or_404(Notification, id=notification_id, user=request.user)
    notifications_list_url = reverse('notifications_list')
    resolved_redirect_url = resolve_notification_redirect(notification).strip()

    update_fields = []
    if not notification.is_read:
        notification.is_read = True
        update_fields.append('is_read')
    if (
        not notification.redirect_url
        and resolved_redirect_url
        and resolved_redirect_url != notifications_list_url
    ):
        notification.redirect_url = resolved_redirect_url
        update_fields.append('redirect_url')
    if update_fields:
        notification.save(update_fields=update_fields)

    submitted_next = (
        request.POST.get('next', '').strip()
        if request.method == 'POST'
        else request.GET.get('next', '').strip()
    )
    next_url = submitted_next or resolved_redirect_url or (notification.redirect_url or '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
    ):
        return redirect(next_url)
    return redirect('notifications_list')


@login_required
def mark_all_notifications_read(request):
    if request.method != 'POST':
        return redirect('notifications_list')

    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    messages.success(request, 'All notifications marked as read.')

    next_url = request.POST.get('next', '').strip()
    if next_url:
        return redirect(next_url)
    return redirect('notifications_list')

@login_required
def reports(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    now = timezone.now()
    thirty_days_ago = now - timedelta(days=30)

    # Calculate report data.
    total_clients = User.objects.filter(role='client').count()
    active_clients = User.objects.filter(role='client', is_active=True).count()
    pending_clients = User.objects.filter(role='client', is_approved=False).count()
    assigned_clients = User.objects.filter(role='client', is_approved=True).count()
    total_products = Product.objects.count()
    total_assignments = ClientProduct.objects.filter(is_active=True).count()

    # Calculate percentages.
    assigned_percentage = round(
        (assigned_clients / total_clients * 100) if total_clients > 0 else 0
    )
    pending_percentage = round(
        (pending_clients / total_clients * 100) if total_clients > 0 else 0
    )
    assignment_rate = round(
        (assigned_clients / total_clients * 100) if total_clients > 0 else 0
    )

    # Recent registrations (last 30 days).
    recent_registrations = User.objects.filter(
        role='client',
        created_at__gte=thirty_days_ago
    ).count()

    # Parts sales statistics. "accepted" represents completed spare replacements.
    sales_start_raw = (request.GET.get('sales_start') or '').strip()
    sales_end_raw = (request.GET.get('sales_end') or '').strip()
    sales_start = parse_date(sales_start_raw) if sales_start_raw else None
    sales_end = parse_date(sales_end_raw) if sales_end_raw else None

    if sales_start is None:
        sales_start = thirty_days_ago.date()
    if sales_end is None:
        sales_end = now.date()
    if sales_start > sales_end:
        sales_start, sales_end = sales_end, sales_start

    parts_sales_queryset = SpareHistory.objects.filter(action='accepted')
    parts_denied_queryset = SpareHistory.objects.filter(action='denied')
    parts_sales_total = parts_sales_queryset.count()
    parts_sales_last_30_days = parts_sales_queryset.filter(
        created_at__gte=thirty_days_ago
    ).count()
    parts_denied_total = parts_denied_queryset.count()
    parts_decisions_total = parts_sales_total + parts_denied_total
    parts_acceptance_rate = round(
        (parts_sales_total / parts_decisions_total * 100)
        if parts_decisions_total > 0
        else 0
    )

    parts_sales_selected_queryset = parts_sales_queryset.filter(
        created_at__date__gte=sales_start,
        created_at__date__lte=sales_end,
    )
    parts_denied_selected_queryset = parts_denied_queryset.filter(
        created_at__date__gte=sales_start,
        created_at__date__lte=sales_end,
    )
    parts_sales_selected_range = parts_sales_selected_queryset.count()
    parts_denied_selected_range = parts_denied_selected_queryset.count()
    parts_range_decisions_total = parts_sales_selected_range + parts_denied_selected_range
    parts_acceptance_rate_range = round(
        (parts_sales_selected_range / parts_range_decisions_total * 100)
        if parts_range_decisions_total > 0
        else 0
    )

    top_parts_sales = list(
        parts_sales_selected_queryset
        .values('spare__name', 'client_product__product__name')
        .annotate(total_sold=Count('id'))
        .order_by('-total_sold', 'spare__name')[:5]
    )
    sales_range_label = f'{sales_start.isoformat()} to {sales_end.isoformat()}'

    return render(request, 'admin/reports.html', {
        'total_clients': total_clients,
        'active_clients': active_clients,
        'pending_clients': pending_clients,
        'assigned_clients': assigned_clients,
        'total_products': total_products,
        'total_assignments': total_assignments,
        'recent_registrations': recent_registrations,
        'assigned_percentage': assigned_percentage,
        'pending_percentage': pending_percentage,
        'assignment_rate': assignment_rate,
        'parts_sales_total': parts_sales_total,
        'parts_sales_last_30_days': parts_sales_last_30_days,
        'parts_denied_total': parts_denied_total,
        'parts_acceptance_rate': parts_acceptance_rate,
        'parts_sales_selected_range': parts_sales_selected_range,
        'parts_denied_selected_range': parts_denied_selected_range,
        'parts_acceptance_rate_range': parts_acceptance_rate_range,
        'sales_start': sales_start.isoformat(),
        'sales_end': sales_end.isoformat(),
        'sales_range_label': sales_range_label,
        'top_parts_sales': top_parts_sales,
    })

@login_required
def pending_approvals(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    pending_clients = User.objects.filter(role='client', is_approved=False).order_by('-created_at')
    return render(request, 'admin/pending_approvals.html', {'pending_clients': pending_clients})

@login_required
def assigned_clients(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    search_query = (request.GET.get('q') or '').strip()
    assigned_clients = User.objects.filter(role='client', is_approved=True).order_by('-created_at')
    if search_query:
        search_filter = (
            Q(username__icontains=search_query)
            | Q(first_name__icontains=search_query)
            | Q(last_name__icontains=search_query)
        )
        phone_digits = _phone_digits_only(search_query)
        if phone_digits:
            normalized_phone = Replace(
                Replace(
                    Replace(
                        Replace(
                            Replace(
                                Replace(
                                    Replace('phone', Value(' '), Value('')),
                                    Value('.'),
                                    Value(''),
                                ),
                                Value('/'),
                                Value(''),
                            ),
                            Value('-'),
                            Value(''),
                        ),
                        Value('('),
                        Value(''),
                    ),
                    Value(')'),
                    Value(''),
                ),
                Value('+'),
                Value(''),
            )
            assigned_clients = assigned_clients.annotate(
                normalized_phone=normalized_phone
            ).filter(search_filter | Q(normalized_phone__icontains=phone_digits))
        else:
            assigned_clients = assigned_clients.filter(
                search_filter | Q(phone__icontains=search_query)
            )
    assigned_clients = assigned_clients.prefetch_related(
        Prefetch(
            'clientproduct_set',
            queryset=(
                ClientProduct.objects.filter(is_active=True)
                .select_related('product')
                .order_by('-assigned_date')
            ),
            to_attr='active_product_assignments',
        )
    )
    
    # Get client products for each client
    clients_with_products = []
    for client in assigned_clients:
        assignments = list(getattr(client, 'active_product_assignments', []))
        client_product = assignments[0] if assignments else None
        clients_with_products.append({
            'client': client,
            'product_assignment': client_product,
            'product_assignments': assignments,
            'active_assignment_count': len(assignments),
        })
    
    return render(request, 'admin/assigned_clients.html', {
        'clients_with_products': clients_with_products,
        'search_query': search_query,
    })

@login_required
def edit_client(request, client_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    client = get_object_or_404(User, id=client_id, role='client')
    company_name = get_support_contact_data().get('company_name', 'Pure H2O')
    is_edit_mode = (request.GET.get('mode') or '').strip().lower() == 'edit'
    maintenance_filter = (request.GET.get('maintenance_filter') or 'all').strip().lower()
    valid_maintenance_filters = {
        'all',
        'overdue',
        'due_today',
        'due_soon',
        'upcoming',
        'denied',
        'approval_pending',
    }
    if maintenance_filter not in valid_maintenance_filters:
        maintenance_filter = 'all'

    selected_assignment_raw = (
        request.GET.get('assignment_id')
        or request.POST.get('assignment_id')
        or ''
    ).strip()
    client_products = list(
        ClientProduct.objects.filter(client=client, is_active=True)
        .select_related('product')
        .prefetch_related('product__spares')
        .order_by('-assigned_date')
    )
    selected_assignment = None
    if client_products:
        if selected_assignment_raw.isdigit():
            selected_assignment_id = int(selected_assignment_raw)
            selected_assignment = next(
                (
                    assignment
                    for assignment in client_products
                    if assignment.id == selected_assignment_id
                ),
                None,
            )
        if selected_assignment is None:
            selected_assignment = client_products[0]

    client_product = None
    if selected_assignment is not None:
        client_product = (
            ClientProduct.objects.filter(id=selected_assignment.id)
            .select_related('product')
            .prefetch_related('product__spares', 'spare_schedules')
            .first()
        )

    current_assignment_id = client_product.id if client_product else None

    def build_client_url(edit_mode, assignment_id):
        query_params = {}
        if edit_mode:
            query_params['mode'] = 'edit'
        if maintenance_filter != 'all':
            query_params['maintenance_filter'] = maintenance_filter
        if assignment_id:
            query_params['assignment_id'] = assignment_id
        base_url = reverse('edit_client', kwargs={'client_id': client.id})
        if not query_params:
            return base_url
        return f"{base_url}?{urlencode(query_params)}"

    assigned_product_ids = [assignment.product_id for assignment in client_products]
    available_products = Product.objects.exclude(id__in=assigned_product_ids).order_by('name')

    due_soon_days = getattr(client, 'spare_alert_lead_days', 30)
    maintenance_counts = {
        'all': 0,
        'overdue': 0,
        'due_today': 0,
        'due_soon': 0,
        'upcoming': 0,
        'denied': 0,
        'approval_pending': 0,
    }
    spare_schedule_entries_all = []
    if client_product:
        schedule_map = {item.spare_id: item for item in client_product.spare_schedules.all()}
        for spare in client_product.product.spares.all():
            state = resolve_spare_schedule(
                client_product,
                spare,
                schedule=schedule_map.get(spare.id),
            )
            maintenance_status = (
                'approval_pending'
                if state['client_response'] == 'accepted'
                else (
                'denied'
                if state['client_response'] == 'denied'
                else status_for_days_left(state['days_left'], due_soon_days)
                )
            )
            history_entries = list(
                SpareHistory.objects.filter(
                    client_product=client_product,
                    spare=spare,
                )
                .select_related('actor')
                .order_by('-created_at')[:25]
            )
            last_replacement_entry = (
                SpareHistory.objects.filter(
                    client_product=client_product,
                    spare=spare,
                    action='accepted',
                )
                .select_related('actor')
                .order_by('-created_at')
                .first()
            )
            client_whatsapp_url = ''
            if client.phone:
                if maintenance_status == 'overdue':
                    reminder_status = f'overdue by {abs(state["days_left"])} day(s)'
                elif maintenance_status == 'due_today':
                    reminder_status = 'due today'
                elif maintenance_status == 'due_soon':
                    reminder_status = f'due in {state["days_left"]} day(s)'
                elif maintenance_status == 'approval_pending':
                    reminder_status = 'awaiting your replacement confirmation'
                else:
                    reminder_status = f'scheduled for {state["due_date"].strftime("%b %d, %Y")}'

                reminder_message = (
                    f'Hello {client.username}, this is {company_name}. '
                    f'Reminder: {spare.name} for {client_product.product.name} is {reminder_status}. '
                    'Please confirm replacement status.'
                )
                client_whatsapp_url = build_whatsapp_url(client.phone, reminder_message)
            maintenance_counts[maintenance_status] += 1
            spare_schedule_entries_all.append(
                {
                    'spare': spare,
                    'duration_label': state['duration_label'],
                    'duration_days': state['cycle_days'],
                    'next_change': state['due_date'],
                    'days_left': state['days_left'],
                    'progress_percent': state['progress_percent'],
                    'maintenance_status': maintenance_status,
                    'maintenance_label': {
                        'overdue': 'Overdue',
                        'due_today': 'Due Today',
                        'due_soon': 'Due Soon',
                        'upcoming': 'Upcoming',
                        'denied': 'Denied',
                        'approval_pending': 'Awaiting Approval',
                    }.get(maintenance_status, 'Upcoming'),
                    'maintenance_badge': {
                        'overdue': 'danger',
                        'due_today': 'warning',
                        'due_soon': 'info',
                        'upcoming': 'success',
                        'denied': 'secondary',
                        'approval_pending': 'primary',
                    }.get(maintenance_status, 'secondary'),
                    'client_response': state['client_response'],
                    'response_note': state['response_note'],
                    'responded_at': state['responded_at'],
                    'history': history_entries,
                    'replacement_count': SpareHistory.objects.filter(
                        client_product=client_product,
                        spare=spare,
                        action='accepted',
                    ).count(),
                    'last_replacement_entry': last_replacement_entry,
                    'whatsapp_url': client_whatsapp_url,
                }
            )
    maintenance_counts['all'] = len(spare_schedule_entries_all)

    if maintenance_filter == 'all':
        spare_schedule_entries = spare_schedule_entries_all
    else:
        spare_schedule_entries = [
            entry
            for entry in spare_schedule_entries_all
            if entry['maintenance_status'] == maintenance_filter
        ]

    edit_mode_url = build_client_url(True, current_assignment_id)
    view_mode_url = build_client_url(False, current_assignment_id)

    if request.method == 'POST':
        form_action = (request.POST.get('form_action') or 'profile').strip().lower()
        if form_action == 'add_assignment':
            product_id_raw = (request.POST.get('product_id') or '').strip()
            if not product_id_raw:
                messages.error(request, 'Select a product to assign.')
                return redirect(build_client_url(is_edit_mode, current_assignment_id))

            assignment_datetime = parse_assignment_datetime(request.POST.get('assigned_date'))
            warranty_payload, warranty_errors = parse_warranty_payload(request.POST)
            if assignment_datetime is None:
                messages.error(request, 'Choose a valid assigned date.')
                return redirect(build_client_url(is_edit_mode, current_assignment_id))
            if warranty_errors:
                for error_list in warranty_errors.values():
                    for error in error_list:
                        messages.error(request, error)
                return redirect(build_client_url(is_edit_mode, current_assignment_id))

            product = get_object_or_404(Product, id=product_id_raw)
            if ClientProduct.objects.filter(
                client=client,
                product=product,
                is_active=True,
            ).exists():
                messages.info(
                    request,
                    f'{product.name} is already assigned to {client.username}.',
                )
                return redirect(build_client_url(is_edit_mode, current_assignment_id))

            new_assignment = ClientProduct.objects.create(
                client=client,
                product=product,
                assigned_date=assignment_datetime,
                is_active=True,
                **warranty_payload,
            )
            if not client.is_approved:
                client.is_approved = True
                client.save(update_fields=['is_approved'])

            create_assignment_whatsapp_notification(
                new_assignment,
                redirect_url=build_client_product_detail_url(new_assignment.id),
            )
            messages.success(
                request,
                f'{product.name} assigned to {client.username}.',
            )
            return redirect(build_client_url(is_edit_mode, new_assignment.id))

        if form_action == 'remove_assignment':
            assignment_id_raw = (request.POST.get('assignment_id') or '').strip()
            if not assignment_id_raw.isdigit():
                messages.error(request, 'Invalid assignment selected.')
                return redirect(build_client_url(is_edit_mode, current_assignment_id))

            assignment = get_object_or_404(
                ClientProduct.objects.select_related('product'),
                id=int(assignment_id_raw),
                client=client,
                is_active=True,
            )
            removed_product_name = assignment.product.name
            assignment.is_active = False
            assignment.save(update_fields=['is_active'])
            Notification.objects.create(
                user=client,
                title='Product Assignment Removed',
                message=f'{removed_product_name} assignment has been removed.',
                notification_type='maintenance',
                redirect_url=build_client_dashboard_url(),
            )
            next_assignment_id = (
                ClientProduct.objects.filter(client=client, is_active=True)
                .order_by('-assigned_date')
                .values_list('id', flat=True)
                .first()
            )
            messages.success(
                request,
                f'{removed_product_name} removed from {client.username}.',
            )
            return redirect(build_client_url(is_edit_mode, next_assignment_id))

        if form_action == 'reset_password':
            new_password = request.POST.get('new_password') or ''
            confirm_new_password = request.POST.get('confirm_new_password') or ''
            redirect_url = build_client_url(is_edit_mode, current_assignment_id)

            if not new_password or not confirm_new_password:
                messages.error(request, 'Both password fields are required.')
                return redirect(redirect_url)

            if new_password != confirm_new_password:
                messages.error(request, 'New password and confirm password do not match.')
                return redirect(redirect_url)

            if len(new_password) < 8:
                messages.error(request, 'New password must be at least 8 characters.')
                return redirect(redirect_url)

            client.set_password(new_password)
            client.save()
            messages.success(
                request,
                f'Password reset successfully for {client.username}.',
            )
            return redirect(redirect_url)

        old_values = {
            field: getattr(client, field, None)
            for field in TRACKED_PROFILE_FIELDS
        }

        username = (request.POST.get('username') or '').strip()
        email = (request.POST.get('email') or '').strip()
        phone = (request.POST.get('phone') or '').strip()
        address = (request.POST.get('address') or '').strip()
        location = (request.POST.get('location') or '').strip()
        spare_alert_lead_days_raw = (request.POST.get('spare_alert_lead_days') or '').strip()

        if not username:
            messages.error(request, 'Username is required.')
            return redirect(edit_mode_url)
        if (
            User.objects.exclude(id=client.id)
            .filter(username__iexact=username)
            .exists()
        ):
            messages.error(request, 'Username is already in use.')
            return redirect(edit_mode_url)

        if email:
            try:
                validate_email(email)
            except ValidationError:
                messages.error(request, 'Enter a valid email address.')
                return redirect(edit_mode_url)
            if (
                User.objects.exclude(id=client.id)
                .filter(email__iexact=email)
                .exists()
            ):
                messages.error(request, 'Email is already in use.')
                return redirect(edit_mode_url)

        if not phone:
            messages.error(request, 'Phone number is required.')
            return redirect(edit_mode_url)
        if User.objects.exclude(id=client.id).filter(phone=phone).exists():
            messages.error(request, 'Phone number is already in use.')
            return redirect(edit_mode_url)

        if not address:
            messages.error(request, 'Address is required.')
            return redirect(edit_mode_url)

        spare_alert_lead_days = None
        if spare_alert_lead_days_raw:
            try:
                spare_alert_lead_days = int(spare_alert_lead_days_raw)
            except ValueError:
                spare_alert_lead_days = None
            if spare_alert_lead_days is not None and (spare_alert_lead_days < 1 or spare_alert_lead_days > 365):
                spare_alert_lead_days = None

        client.username = username
        client.email = email
        client.phone = phone
        client.address = address
        client.location = location
        if spare_alert_lead_days is not None:
            client.spare_alert_lead_days = spare_alert_lead_days

        client.save()
        new_values = {
            field: getattr(client, field, None)
            for field in TRACKED_PROFILE_FIELDS
        }
        record_profile_history(
            user=client,
            changed_by=request.user,
            old_values=old_values,
            new_values=new_values,
        )
        
        messages.success(request, f'Client {client.username} updated successfully!')
        return redirect(view_mode_url)

    return render(request, 'admin/edit_client.html', {
        'client': client,
        'client_products': client_products,
        'available_products': available_products,
        'client_product': client_product,
        'spare_schedule_entries': spare_schedule_entries,
        'is_edit_mode': is_edit_mode,
        'maintenance_filter': maintenance_filter,
        'maintenance_counts': maintenance_counts,
        'maintenance_filter_options': [
            ('all', 'All'),
            ('overdue', 'Overdue'),
            ('due_today', 'Due Today'),
            ('due_soon', 'Due Soon'),
            ('upcoming', 'Upcoming'),
            ('approval_pending', 'Awaiting Approval'),
            ('denied', 'Denied'),
        ],
        'current_page_url': request.get_full_path(),
        'view_mode_url': view_mode_url,
        'edit_mode_url': edit_mode_url,
    })

@login_required
def profile(request):
    support_settings_obj = None
    form_data = None
    profile_old_values = None
    is_edit_mode = request.GET.get('edit') == '1'
    if request.user.role == 'admin':
        support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)

    base_template = 'admin_base.html' if request.user.role == 'admin' else 'base.html'

    def _resolved_phone_form_values():
        if request.user.role == 'admin':
            return DEFAULT_COUNTRY_CODE, ''
        if form_data is not None:
            return (
                _normalize_country_code(form_data.get('phone_country_code', DEFAULT_COUNTRY_CODE)),
                (form_data.get('phone') or '').strip(),
            )
        return _split_phone_country_code_and_local(getattr(request.user, 'phone', ''))

    if request.method == 'POST':
        form_data = request.POST
        is_edit_mode = True
        validation_errors = []

        if request.user.role == 'admin' and support_settings_obj is not None:
            company_name = request.POST.get('company_name', '').strip()
            company_logo_url = request.POST.get('company_logo_url', '').strip()
            support_phone = request.POST.get('support_phone', '').strip()
            support_phone_optional = request.POST.get('support_phone_optional', '').strip()
            support_email = request.POST.get('support_email', '').strip()
            support_address = request.POST.get('support_address', '').strip()

            if not company_name:
                validation_errors.append('Company name is required.')
            if not support_phone:
                validation_errors.append('Support phone is required.')
            if not support_email:
                validation_errors.append('Support email is required.')
            else:
                try:
                    validate_email(support_email)
                except ValidationError:
                    validation_errors.append('Enter a valid support email address.')
            if not support_address:
                validation_errors.append('Support address is required.')

            if company_logo_url:
                try:
                    URLValidator()(company_logo_url)
                except ValidationError:
                    validation_errors.append('Enter a valid company logo URL.')

            uploaded_logo = request.FILES.get('company_logo_file')

            if not validation_errors:
                support_settings_obj.company_name = company_name
                support_settings_obj.company_logo_url = company_logo_url
                support_settings_obj.support_phone = support_phone
                support_settings_obj.support_phone_optional = support_phone_optional
                support_settings_obj.support_email = support_email
                support_settings_obj.support_address = support_address
                if uploaded_logo:
                    support_settings_obj.company_logo_file = uploaded_logo
                support_settings_obj.save()

        else:
            username = request.POST.get('username', '').strip()
            email = request.POST.get('email', '').strip()
            phone_country_code = request.POST.get(
                'phone_country_code',
                DEFAULT_COUNTRY_CODE,
            ).strip()
            phone_local = request.POST.get('phone', '').strip()
            phone = _compose_phone_with_country_code(phone_country_code, phone_local)
            address = request.POST.get('address', '').strip()
            location = request.POST.get('location', '').strip()
            spare_alert_lead_days_raw = request.POST.get('spare_alert_lead_days', '').strip()
            spare_alert_lead_days = None

            if not username:
                validation_errors.append('Username is required.')
            elif User.objects.exclude(id=request.user.id).filter(username=username).exists():
                validation_errors.append('Username is already in use.')

            if email:
                try:
                    validate_email(email)
                except ValidationError:
                    validation_errors.append('Enter a valid email address.')
                if User.objects.exclude(id=request.user.id).filter(email__iexact=email).exists():
                    validation_errors.append('Email is already in use.')

            if not phone_local:
                validation_errors.append('Phone number is required.')
            elif User.objects.exclude(id=request.user.id).filter(phone=phone).exists():
                validation_errors.append('Phone number is already in use.')

            if not address:
                validation_errors.append('Address is required.')

            if not spare_alert_lead_days_raw:
                validation_errors.append('Spare alert lead days are required.')
            else:
                try:
                    spare_alert_lead_days = int(spare_alert_lead_days_raw)
                except ValueError:
                    validation_errors.append('Spare alert lead days must be a valid number.')
                else:
                    if spare_alert_lead_days <= 0 or spare_alert_lead_days > 365:
                        validation_errors.append(
                            'Spare alert lead days must be between 1 and 365.'
                        )

            if not validation_errors:
                profile_old_values = {
                    field: getattr(request.user, field, None)
                    for field in TRACKED_PROFILE_FIELDS
                }
                request.user.username = username
                request.user.email = email
                request.user.phone = phone
                request.user.address = address
                request.user.location = location
                request.user.spare_alert_lead_days = spare_alert_lead_days

        if validation_errors:
            for error in validation_errors:
                messages.error(request, error)
            return render(
                request,
                'profile.html',
                {
                    **_build_profile_context(
                        request,
                        support_settings_obj=support_settings_obj,
                        form_data=form_data,
                        is_edit_mode=is_edit_mode,
                        base_template=base_template,
                    ),
                    'selected_phone_country_code': _resolved_phone_form_values()[0],
                    'phone_local_value': _resolved_phone_form_values()[1],
                },
            )

        if request.user.role != 'admin':
            if 'logo' in request.FILES:
                request.user.logo = request.FILES['logo']
            request.user.save()
            if profile_old_values is not None:
                new_values = {
                    field: getattr(request.user, field, None)
                    for field in TRACKED_PROFILE_FIELDS
                }
                record_profile_history(
                    user=request.user,
                    changed_by=request.user,
                    old_values=profile_old_values,
                    new_values=new_values,
                )
        
        messages.success(request, 'Profile updated successfully!')
        return redirect('profile')
    
    return render(
        request,
        'profile.html',
        {
            **_build_profile_context(
                request,
                support_settings_obj=support_settings_obj,
                form_data=form_data,
                is_edit_mode=is_edit_mode,
                base_template=base_template,
            ),
            'selected_phone_country_code': _resolved_phone_form_values()[0],
            'phone_local_value': _resolved_phone_form_values()[1],
        },
    )


@login_required
def whatsapp_integration(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    form_data = None

    if request.method == 'POST':
        form_data = request.POST
        validation_errors = []
        whatsapp_business_account_id = request.POST.get(
            'whatsapp_business_account_id',
            '',
        ).strip()
        whatsapp_phone_number_id = request.POST.get(
            'whatsapp_phone_number_id',
            '',
        ).strip()
        whatsapp_access_token = request.POST.get(
            'whatsapp_access_token',
            '',
        ).strip()
        spare_whatsapp_notifications_enabled = (
            request.POST.get('spare_whatsapp_notifications_enabled') == 'on'
        )
        spare_whatsapp_assignment_enabled = (
            request.POST.get('spare_whatsapp_assignment_enabled') == 'on'
        )
        spare_whatsapp_replacement_enabled = (
            request.POST.get('spare_whatsapp_replacement_enabled') == 'on'
        )
        try:
            spare_whatsapp_reminder_lead_days = int(
                request.POST.get('spare_whatsapp_reminder_lead_days', '30')
            )
        except (TypeError, ValueError):
            spare_whatsapp_reminder_lead_days = 0
        spare_whatsapp_template_name = request.POST.get(
            'spare_whatsapp_template_name',
            '',
        ).strip()
        spare_whatsapp_template_language = request.POST.get(
            'spare_whatsapp_template_language',
            '',
        ).strip() or 'en_US'
        spare_whatsapp_assignment_template_name = request.POST.get(
            'spare_whatsapp_assignment_template_name',
            '',
        ).strip()
        spare_whatsapp_assignment_template_language = request.POST.get(
            'spare_whatsapp_assignment_template_language',
            '',
        ).strip() or 'en_US'
        spare_whatsapp_replacement_template_name = request.POST.get(
            'spare_whatsapp_replacement_template_name',
            '',
        ).strip()
        spare_whatsapp_replacement_template_language = request.POST.get(
            'spare_whatsapp_replacement_template_language',
            '',
        ).strip() or 'en_US'

        if spare_whatsapp_reminder_lead_days < 1:
            validation_errors.append('Reminder lead days must be at least 1.')

        missing_template_labels = []
        if spare_whatsapp_assignment_enabled and not spare_whatsapp_assignment_template_name:
            missing_template_labels.append('Product Assignment')
        if spare_whatsapp_replacement_enabled and not spare_whatsapp_replacement_template_name:
            missing_template_labels.append('Replacement Completed')
        if spare_whatsapp_notifications_enabled and not spare_whatsapp_template_name:
            missing_template_labels.append('Spare Expiry Reminder')

        if validation_errors:
            for error in validation_errors:
                messages.error(request, error)
            return render(
                request,
                'admin/whatsapp_integration.html',
                _build_whatsapp_integration_context(
                    support_settings_obj=support_settings_obj,
                    form_data=form_data,
                    user=request.user,
                ),
            )

        support_settings_obj.whatsapp_business_account_id = whatsapp_business_account_id
        support_settings_obj.whatsapp_phone_number_id = whatsapp_phone_number_id
        if whatsapp_access_token:
            support_settings_obj.whatsapp_access_token = whatsapp_access_token
        support_settings_obj.spare_whatsapp_notifications_enabled = (
            spare_whatsapp_notifications_enabled
        )
        support_settings_obj.spare_whatsapp_assignment_enabled = (
            spare_whatsapp_assignment_enabled
        )
        support_settings_obj.spare_whatsapp_assignment_template_name = (
            spare_whatsapp_assignment_template_name
        )
        support_settings_obj.spare_whatsapp_assignment_template_language = (
            spare_whatsapp_assignment_template_language
        )
        support_settings_obj.spare_whatsapp_replacement_enabled = (
            spare_whatsapp_replacement_enabled
        )
        support_settings_obj.spare_whatsapp_replacement_template_name = (
            spare_whatsapp_replacement_template_name
        )
        support_settings_obj.spare_whatsapp_replacement_template_language = (
            spare_whatsapp_replacement_template_language
        )
        support_settings_obj.spare_whatsapp_reminder_lead_days = (
            spare_whatsapp_reminder_lead_days
        )
        support_settings_obj.spare_whatsapp_template_name = spare_whatsapp_template_name
        support_settings_obj.spare_whatsapp_template_language = (
            spare_whatsapp_template_language
        )
        support_settings_obj.save()

        messages.success(request, 'WhatsApp integration updated successfully!')
        if missing_template_labels:
            messages.warning(
                request,
                'Template name is still required for enabled WhatsApp message type(s): '
                f'{", ".join(missing_template_labels)}.',
            )
        whatsapp_config_status = get_spare_whatsapp_config()
        if (
            whatsapp_config_status['any_message_enabled']
            and not whatsapp_config_status['is_ready']
        ):
            messages.warning(
                request,
                'WhatsApp messages are enabled, but Meta API credentials are not fully configured yet.',
            )
        return redirect('whatsapp_integration')

    return render(
        request,
        'admin/whatsapp_integration.html',
        _build_whatsapp_integration_context(
            support_settings_obj=support_settings_obj,
            form_data=form_data,
            user=request.user,
        ),
    )


def _ensure_admin_whatsapp_action_access(request):
    if request.user.role != 'admin':
        messages.error(request, 'Only admin users can manage WhatsApp settings.')
        return False
    return True


@login_required
def whatsapp_test_connection(request):
    if request.method != 'POST':
        return _admin_whatsapp_redirect()
    if not _ensure_admin_whatsapp_action_access(request):
        return redirect('client_dashboard')

    try:
        result = test_whatsapp_connection()
    except WhatsAppAdminError as exc:
        messages.error(request, f'WhatsApp connection test failed: {exc}')
        return _admin_whatsapp_redirect()

    account = result['account']
    account_name = (account.get('name') or account.get('id') or 'WABA').strip()
    if result['linked_phone_found']:
        messages.success(
            request,
            'WhatsApp connection successful. '
            f'{account_name} is reachable and the configured phone number is linked.',
        )
    else:
        messages.warning(
            request,
            'Meta connection succeeded, but the configured Phone Number ID was not found '
            'under this WhatsApp Business Account.',
        )

    messages.info(
        request,
        f"Templates visible: {result['template_count_preview']} | "
        f"Phone numbers visible: {result['phone_numbers_count']}",
    )
    return _admin_whatsapp_redirect()


@login_required
def whatsapp_send_test_message(request):
    if request.method != 'POST':
        return _admin_whatsapp_redirect()
    if not _ensure_admin_whatsapp_action_access(request):
        return redirect('client_dashboard')

    support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    recipient_phone = (
        (request.POST.get('recipient_phone') or '').strip()
        or _default_whatsapp_test_recipient(support_settings_obj, request.user)
    )
    message_target = (request.POST.get('message_target') or 'reminder').strip().lower()
    message_text = (request.POST.get('message_text') or '').strip()

    result = send_test_whatsapp_message(
        recipient_phone=recipient_phone,
        message_target=message_target,
        message_text=message_text,
    )
    if result['sent']:
        messages.success(
            request,
            'WhatsApp test message sent successfully '
            f"using {result['template_name']} ({result['template_language']}). "
            f"Message ID: {result['external_message_id'] or 'accepted by Meta'}.",
        )
    else:
        messages.error(
            request,
            'WhatsApp test message failed: '
            f"{result['error'] or 'Unknown error.'}",
        )
    return _admin_whatsapp_redirect()


@login_required
def whatsapp_import_templates_view(request):
    if request.method != 'POST':
        return _admin_whatsapp_redirect()
    if not _ensure_admin_whatsapp_action_access(request):
        return redirect('client_dashboard')

    try:
        result = import_whatsapp_templates()
    except WhatsAppAdminError as exc:
        messages.error(request, f'Could not import WhatsApp templates: {exc}')
        return _admin_whatsapp_redirect()

    messages.success(
        request,
        f"Imported {result['imported']} WhatsApp template record(s) from Meta.",
    )
    return _admin_whatsapp_redirect()


@login_required
def whatsapp_create_template_view(request):
    if request.method != 'POST':
        return _admin_whatsapp_redirect()
    if not _ensure_admin_whatsapp_action_access(request):
        return redirect('client_dashboard')

    template_name = (request.POST.get('template_name') or '').strip()
    template_language = (request.POST.get('template_language') or 'en_US').strip()
    example_text = (request.POST.get('example_text') or '').strip()
    template_target = (request.POST.get('template_target') or 'reminder').strip().lower()

    if not template_name:
        messages.error(request, 'Template name is required to create a WhatsApp template.')
        return _admin_whatsapp_redirect()

    try:
        result = create_spare_template(
            template_name=template_name,
            language=template_language,
            example_text=example_text,
        )
    except WhatsAppAdminError as exc:
        messages.error(request, f'Could not create WhatsApp template: {exc}')
        return _admin_whatsapp_redirect()

    support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    update_fields = ['updated_at']
    if template_target == 'assignment':
        support_settings_obj.spare_whatsapp_assignment_template_name = result['template'].name
        support_settings_obj.spare_whatsapp_assignment_template_language = result['template'].language
        update_fields.extend([
            'spare_whatsapp_assignment_template_name',
            'spare_whatsapp_assignment_template_language',
        ])
        target_label = 'product assignment messages'
    elif template_target == 'replacement':
        support_settings_obj.spare_whatsapp_replacement_template_name = result['template'].name
        support_settings_obj.spare_whatsapp_replacement_template_language = result['template'].language
        update_fields.extend([
            'spare_whatsapp_replacement_template_name',
            'spare_whatsapp_replacement_template_language',
        ])
        target_label = 'replacement completed messages'
    else:
        support_settings_obj.spare_whatsapp_template_name = result['template'].name
        support_settings_obj.spare_whatsapp_template_language = result['template'].language
        update_fields.extend([
            'spare_whatsapp_template_name',
            'spare_whatsapp_template_language',
        ])
        target_label = 'spare expiry reminders'
    support_settings_obj.save(update_fields=update_fields)

    status = (result['response'].get('status') or 'submitted').strip()
    messages.success(
        request,
        f"WhatsApp template '{result['template'].name}' created and selected for {target_label}. "
        f'Status: {status}.',
    )
    return _admin_whatsapp_redirect()


@login_required
def whatsapp_use_template_view(request, template_id):
    if request.method != 'POST':
        return _admin_whatsapp_redirect()
    if not _ensure_admin_whatsapp_action_access(request):
        return redirect('client_dashboard')

    template = get_object_or_404(WhatsAppTemplate, id=template_id)
    template_target = (request.POST.get('template_target') or 'reminder').strip().lower()
    support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    update_fields = ['updated_at']
    if template_target == 'assignment':
        support_settings_obj.spare_whatsapp_assignment_template_name = template.name
        support_settings_obj.spare_whatsapp_assignment_template_language = template.language
        update_fields.extend([
            'spare_whatsapp_assignment_template_name',
            'spare_whatsapp_assignment_template_language',
        ])
        target_label = 'product assignment messages'
    elif template_target == 'replacement':
        support_settings_obj.spare_whatsapp_replacement_template_name = template.name
        support_settings_obj.spare_whatsapp_replacement_template_language = template.language
        update_fields.extend([
            'spare_whatsapp_replacement_template_name',
            'spare_whatsapp_replacement_template_language',
        ])
        target_label = 'replacement completed messages'
    else:
        support_settings_obj.spare_whatsapp_template_name = template.name
        support_settings_obj.spare_whatsapp_template_language = template.language
        update_fields.extend([
            'spare_whatsapp_template_name',
            'spare_whatsapp_template_language',
        ])
        target_label = 'spare expiry reminders'
    support_settings_obj.save(update_fields=update_fields)
    messages.success(
        request,
        f"Selected '{template.name}' ({template.language}) for {target_label}.",
    )
    return _admin_whatsapp_redirect()


@login_required
def support_call_action(request):
    if request.method != 'POST':
        return JsonResponse({'detail': 'POST required.'}, status=405)

    payload = {}
    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except json.JSONDecodeError:
            payload = {}
    else:
        payload = request.POST

    action = (payload.get('action') or '').strip()
    source_screen = (payload.get('source_screen') or '').strip()
    phone_number = (payload.get('phone_number') or '').strip()
    note = (payload.get('note') or '').strip()

    if action != 'call_now':
        return JsonResponse(
            {'detail': 'Use action "call_now".'},
            status=400,
        )

    if not phone_number:
        phone_number = get_support_contact_data().get('support_phone', '')
    if not phone_number:
        return JsonResponse(
            {'detail': 'Support phone is not configured.'},
            status=400,
        )

    log_entry = SupportCallLog.objects.create(
        user=request.user,
        action=action,
        phone_number=phone_number,
        source_screen=source_screen[:120],
        note=note,
    )

    return JsonResponse(
        {
            'status': 'ok',
            'id': log_entry.id,
            'action': log_entry.action,
        }
    )


@login_required
def contact_us(request):
    if request.user.role == 'admin':
        return redirect('admin_dashboard')
    return render(request, 'contact_us.html')


@login_required
def support_settings(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    return redirect(f"{reverse('profile')}?edit=1")
