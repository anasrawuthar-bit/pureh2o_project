from datetime import timedelta
import json
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.db.models import Count, Prefetch, Q, Value
from django.db.models.functions import Replace
from django.http import FileResponse, Http404, JsonResponse
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.utils.dateparse import parse_date
from . import whatsapp_bridge as whatsapp_bridge_client
from .models import (
    DEFAULT_WHATSAPP_ASSIGNMENT_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS,
    DEFAULT_WHATSAPP_REMINDER_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REPLACEMENT_MESSAGE_TEMPLATE,
    SupportCallLog,
    SupportSettings,
    User,
)
from .phone_utils import (
    PhoneNumberFormatError,
    compose_phone_with_country_code,
    find_user_by_phone_number,
    normalize_country_code,
    normalize_phone_number,
    phone_digits_only,
    split_phone_country_code_and_local,
)
from .profile_history import TRACKED_PROFILE_FIELDS, record_profile_history
from .support_utils import get_support_contact_data
from .whatsapp_messages import (
    WHATSAPP_MESSAGE_PLACEHOLDERS,
    is_whatsapp_message_enabled,
    render_whatsapp_assignment_message,
    render_whatsapp_reminder_message,
    render_whatsapp_replacement_message,
    send_whatsapp_message_if_enabled,
)
from notifications.models import (
    Notification,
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
from products.models import (
    ClientProduct,
    ClientProductWarrantyItem,
    Product,
    SpareHistory,
)
from products.assignment_utils import parse_assignment_datetime, parse_warranty_payload
from products.spare_utils import (
    REPLACEMENT_WINDOW_DAYS,
    resolve_spare_schedule,
    status_for_days_left,
)

User = get_user_model()

DEFAULT_COUNTRY_CODE = '+91'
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


def _product_warranty_component_payload(products):
    payload = {}
    for product in products:
        payload[str(product.id)] = [
            {
                'id': component.id,
                'name': component.name,
                'periodValue': component.warranty_period_value,
                'periodUnit': component.warranty_period_unit,
                'periodLabel': component.warranty_period_label,
                'includeByDefault': component.include_by_default,
            }
            for component in product.warranty_components.all()
        ]
    return payload


def _product_variant_payload(products, client=None):
    assigned_variant_ids = set()
    assigned_product_without_variant_ids = set()
    if client is not None:
        for assignment in ClientProduct.objects.filter(client=client, is_active=True):
            if assignment.variant_id:
                assigned_variant_ids.add(assignment.variant_id)
            else:
                assigned_product_without_variant_ids.add(assignment.product_id)

    payload = {}
    for product in products:
        variants = []
        for variant in product.variants.all():
            if not variant.is_active:
                continue
            variants.append(
                {
                    'id': variant.id,
                    'name': variant.name,
                    'colorCode': variant.color_code,
                    'sku': variant.sku,
                    'imageUrl': variant.image.url if variant.image else '',
                    'isAssigned': variant.id in assigned_variant_ids,
                }
            )
        payload[str(product.id)] = {
            'hasVariants': bool(variants),
            'assignedWithoutVariant': product.id in assigned_product_without_variant_ids,
            'variants': variants,
        }
    return payload


def _available_products_for_client(client):
    return (
        Product.objects.all()
        .prefetch_related('spares', 'variants', 'warranty_components')
        .order_by('name')
    )


def _resolve_assignment_variant(product, client, data):
    active_variants = [variant for variant in product.variants.all() if variant.is_active]
    raw_variant_id = str(data.get('variant_id') or '').strip()

    if not active_variants:
        return None
    if not raw_variant_id:
        if len(active_variants) == 1:
            variant = active_variants[0]
        else:
            raise ValidationError({'variant_id': ['Select a product color.']})
    else:
        if not raw_variant_id.isdigit():
            raise ValidationError({'variant_id': ['Select a valid product color.']})
        variant = next(
            (item for item in active_variants if item.id == int(raw_variant_id)),
            None,
        )
        if variant is None:
            raise ValidationError({'variant_id': ['Select an available product color.']})

    return variant


def _assignment_installation_payload(data):
    return {
        'installation_label': (data.get('installation_label') or 'Home').strip() or 'Home',
        'installation_address': (data.get('installation_address') or '').strip(),
        'serial_number': (data.get('serial_number') or '').strip(),
    }


def _duplicate_assignment_exists(*, client, product, variant, installation_payload):
    queryset = ClientProduct.objects.filter(
        client=client,
        product=product,
        variant=variant,
        is_active=True,
    )
    serial_number = installation_payload.get('serial_number') or ''
    if serial_number:
        return queryset.filter(serial_number__iexact=serial_number).exists()
    return queryset.filter(
        installation_label__iexact=installation_payload['installation_label'],
    ).exists()


def _selected_component_ids(data):
    ids = []
    seen = set()
    for raw_id in data.getlist('warranty_component_ids'):
        raw_value = str(raw_id or '').strip()
        if not raw_value.isdigit():
            continue
        component_id = int(raw_value)
        if component_id in seen:
            continue
        seen.add(component_id)
        ids.append(component_id)
    return ids


def _create_warranty_items_for_assignment(client_product, data, warranty_payload):
    if str(data.get('warranty_enabled') or '').lower() not in {'1', 'true', 'yes', 'on'}:
        return []

    product = client_product.product
    start_date = (
        warranty_payload.get('warranty_start_date')
        if warranty_payload
        else None
    ) or client_product.assigned_date.date()
    selected_component_ids = _selected_component_ids(data)
    has_component_input = _has_component_warranty_selection(data)
    product_components = list(product.warranty_components.all())

    if product_components and not has_component_input:
        selected_component_ids = [
            component.id for component in product_components if component.include_by_default
        ]

    if product_components:
        components_by_id = {component.id: component for component in product_components}
        created_items = []
        for component_id in selected_component_ids:
            component = components_by_id.get(component_id)
            if component is None:
                continue
            try:
                period_value = int(
                    str(
                        data.get(f'warranty_component_period_value_{component.id}')
                        or component.warranty_period_value
                    ).strip()
                )
            except (TypeError, ValueError):
                period_value = component.warranty_period_value
            period_unit = (
                data.get(f'warranty_component_period_unit_{component.id}')
                or component.warranty_period_unit
            ).strip().lower()
            if period_value < 1 or period_value > 120:
                period_value = component.warranty_period_value
            if period_unit not in {'months', 'years'}:
                period_unit = component.warranty_period_unit

            created_items.append(
                ClientProductWarrantyItem.objects.create(
                    client_product=client_product,
                    source_component=component,
                    name=component.name,
                    warranty_start_date=start_date,
                    warranty_period_value=period_value,
                    warranty_period_unit=period_unit,
                    coverage_source='included',
                )
            )
        return created_items

    if warranty_payload and warranty_payload.get('warranty_period_value'):
        return [
            ClientProductWarrantyItem.objects.create(
                client_product=client_product,
                name='Whole Product',
                warranty_start_date=start_date,
                warranty_period_value=warranty_payload['warranty_period_value'],
                warranty_period_unit=warranty_payload['warranty_period_unit'],
                coverage_source='included',
            )
        ]

    return []


def _has_component_warranty_selection(data):
    return (
        'warranty_component_selection_present' in data
        or 'warranty_component_ids' in data
    )


def _assignment_warranty_payload_for_product(product, data, warranty_payload):
    if not warranty_payload:
        return warranty_payload
    if product.warranty_components.all() and _has_component_warranty_selection(data):
        return {
            'warranty_start_date': warranty_payload.get('warranty_start_date'),
            'warranty_period_value': None,
            'warranty_period_unit': '',
        }
    return warranty_payload


def _phone_digits_only(value):
    return phone_digits_only(value)


def _normalize_country_code(value):
    return normalize_country_code(value, DEFAULT_COUNTRY_CODE)


def _android_apk_path():
    return Path(settings.ANDROID_APK_PATH)


def _android_apk_is_available():
    return _android_apk_path().is_file()


def _absolute_route_url(request, route_name):
    return request.build_absolute_uri(reverse(route_name))


def _send_product_assignment_whatsapp(request, client_product, company_name, support_phone):
    message = render_whatsapp_assignment_message(
        client_name=client_product.client.username,
        company_name=company_name,
        product_name=client_product.product.name,
        web_login_url=_absolute_route_url(request, 'login'),
        android_app_url=_absolute_route_url(request, 'android_app_download'),
        client_dashboard_url=_absolute_route_url(request, 'client_dashboard'),
        support_phone=support_phone,
    )
    return send_whatsapp_message_if_enabled(
        phone=client_product.client.phone,
        message_type='assignment',
        message=message,
    )


def _show_whatsapp_send_warning(request, result, label):
    if result.get('reason') == 'bridge_error':
        messages.warning(
            request,
            f'{label} saved, but WhatsApp message was not sent: {result.get("error")}',
        )


def _compose_phone_with_country_code(country_code, local_number):
    return compose_phone_with_country_code(country_code, local_number)


def _split_phone_country_code_and_local(phone_value):
    return split_phone_country_code_and_local(
        phone_value,
        country_code_options=COUNTRY_CODE_OPTIONS,
        default_country_code=DEFAULT_COUNTRY_CODE,
    )


def _normalize_client_phone(phone, *, default_country_code=DEFAULT_COUNTRY_CODE):
    return normalize_phone_number(phone, default_country_code=default_country_code)


def _phone_is_used_by_another_user(phone, user_id=None, *, default_country_code=DEFAULT_COUNTRY_CODE):
    return find_user_by_phone_number(
        User,
        phone,
        exclude_id=user_id,
        default_country_code=default_country_code,
    ) is not None


def _client_profile_requires_setup(user):
    if getattr(user, 'role', None) != 'client':
        return False
    return not bool((user.phone or '').strip() and (user.address or '').strip())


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

        normalized_phone = phone
        if phone:
            try:
                normalized_phone = _normalize_client_phone(phone)
            except PhoneNumberFormatError as exc:
                validation_errors.append(str(exc))
            else:
                if _phone_is_used_by_another_user(normalized_phone):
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
            phone=normalized_phone,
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
        .select_related('product', 'variant')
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
            'android_apk_available': _android_apk_is_available(),
            'android_apk_download_name': settings.ANDROID_APK_DOWNLOAD_NAME,
        },
    )


@login_required
def android_app_download(request):
    apk_path = _android_apk_path()
    if not apk_path.is_file():
        raise Http404('Android app file is not available.')

    return FileResponse(
        apk_path.open('rb'),
        as_attachment=True,
        filename=settings.ANDROID_APK_DOWNLOAD_NAME,
        content_type='application/vnd.android.package-archive',
    )


def _spare_alert_key(alert):
    return (
        f"{alert['client_product_id']}:"
        f"{alert['spare_id']}:"
        f"{alert['due_date'].isoformat()}"
    )


def _admin_dashboard_spare_alerts(request, days_filter):
    spare_alerts = collect_spare_alerts_for_user(
        request.user,
        lookahead_days=days_filter,
    )
    support_data = get_support_contact_data()
    company_name = support_data.get('company_name', 'Pure H2O')
    support_phone = support_data.get('support_phone', '')
    reminder_whatsapp_enabled = is_whatsapp_message_enabled('reminder')
    for alert in spare_alerts:
        alert['alert_key'] = _spare_alert_key(alert)
        alert['whatsapp_url'] = ''
        phone = getattr(alert.get('client'), 'phone', '')
        if not phone or not reminder_whatsapp_enabled:
            continue
        if alert['status'] == 'overdue':
            reminder_status = f"overdue by {alert['days_overdue']} day(s)"
        elif alert['status'] == 'due_today':
            reminder_status = 'due today'
        else:
            reminder_status = f"due in {alert['days_left']} day(s)"
        reminder_message = render_whatsapp_reminder_message(
            client_name=alert['client_username'],
            company_name=company_name,
            spare_name=alert['spare_name'],
            product_name=alert['product_name'],
            reminder_status=reminder_status,
            due_date=alert['due_date'].strftime('%b %d, %Y'),
            support_phone=support_phone,
        )
        alert['whatsapp_url'] = build_whatsapp_url(phone, reminder_message)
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


def _manual_spare_reminder_status(alert):
    if alert['status'] == 'overdue':
        return f"overdue by {alert['days_overdue']} day(s)"
    if alert['status'] == 'due_today':
        return 'due today'
    return f"due in {alert['days_left']} day(s)"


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

        normalized_phone = phone
        if phone:
            try:
                normalized_phone = _normalize_client_phone(phone)
            except PhoneNumberFormatError as exc:
                add_client_errors.append(str(exc))
            else:
                if _phone_is_used_by_another_user(normalized_phone):
                    add_client_errors.append('Phone number is already in use.')

        if not add_client_errors:
            User.objects.create_user(
                username=username,
                email=email,
                password=password,
                phone=normalized_phone,
                address=address,
                location=location,
            )
            messages.success(
                request,
                f'Client "{username}" created. Assign a machine from Pending Approvals.',
            )
            return redirect('pending_approvals')

    clients = (
        User.objects.filter(role='client')
        .prefetch_related(
            Prefetch(
                'clientproduct_set',
                queryset=(
                    ClientProduct.objects.filter(is_active=True)
                    .select_related('product', 'variant')
                    .prefetch_related('product__spares')
                    .order_by('-assigned_date')
                ),
                to_attr='active_product_assignments',
            )
        )
        .order_by('-created_at')
    )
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
                .select_related('product', 'variant')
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
    support_data = get_support_contact_data()
    company_name = support_data.get('company_name', 'Pure H2O')
    support_phone = support_data.get('support_phone', '')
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
        .select_related('product', 'variant')
        .prefetch_related('product__spares', 'warranty_items')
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
            .select_related('product', 'variant')
            .prefetch_related('product__spares', 'spare_schedules', 'warranty_items')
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

    available_products = _available_products_for_client(client)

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
            if client.phone and is_whatsapp_message_enabled('reminder'):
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

                reminder_message = render_whatsapp_reminder_message(
                    client_name=client.username,
                    company_name=company_name,
                    spare_name=spare.name,
                    product_name=client_product.product.name,
                    reminder_status=reminder_status,
                    due_date=state['due_date'].strftime('%b %d, %Y'),
                    support_phone=support_phone,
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
                    'can_replace': state['days_left'] <= REPLACEMENT_WINDOW_DAYS,
                    'replacement_window_start': state['due_date'] - timedelta(days=REPLACEMENT_WINDOW_DAYS),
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

            product = get_object_or_404(
                Product.objects.prefetch_related('variants', 'warranty_components'),
                id=product_id_raw,
            )
            try:
                variant = _resolve_assignment_variant(product, client, request.POST)
            except ValidationError as exc:
                _add_validation_messages(request, exc)
                return redirect(build_client_url(is_edit_mode, current_assignment_id))

            installation_payload = _assignment_installation_payload(request.POST)
            if _duplicate_assignment_exists(
                client=client,
                product=product,
                variant=variant,
                installation_payload=installation_payload,
            ):
                messages.info(
                    request,
                    (
                        f'{variant.display_name if variant else product.name} is already assigned '
                        f'to {client.username} at {installation_payload["installation_label"]}.'
                    ),
                )
                return redirect(build_client_url(is_edit_mode, current_assignment_id))

            assignment_warranty_payload = _assignment_warranty_payload_for_product(
                product,
                request.POST,
                warranty_payload,
            )
            new_assignment = ClientProduct.objects.create(
                client=client,
                product=product,
                variant=variant,
                **installation_payload,
                assigned_date=assignment_datetime,
                is_active=True,
                **assignment_warranty_payload,
            )
            _create_warranty_items_for_assignment(
                new_assignment,
                request.POST,
                warranty_payload,
            )
            if not client.is_approved:
                client.is_approved = True
                client.save(update_fields=['is_approved'])

            whatsapp_result = _send_product_assignment_whatsapp(
                request,
                new_assignment,
                company_name,
                support_phone,
            )
            _show_whatsapp_send_warning(
                request,
                whatsapp_result,
                f'{new_assignment.assignment_display_name} assignment',
            )
            messages.success(
                request,
                f'{new_assignment.assignment_display_name} assigned to {client.username}.',
            )
            return redirect(build_client_url(is_edit_mode, new_assignment.id))

        if form_action == 'remove_assignment':
            assignment_id_raw = (request.POST.get('assignment_id') or '').strip()
            if not assignment_id_raw.isdigit():
                messages.error(request, 'Invalid assignment selected.')
                return redirect(build_client_url(is_edit_mode, current_assignment_id))

            assignment = get_object_or_404(
                ClientProduct.objects.select_related('product', 'variant'),
                id=int(assignment_id_raw),
                client=client,
                is_active=True,
            )
            removed_product_name = assignment.assignment_display_name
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
        try:
            normalized_phone = _normalize_client_phone(phone)
        except PhoneNumberFormatError as exc:
            messages.error(request, str(exc))
            return redirect(edit_mode_url)
        if _phone_is_used_by_another_user(normalized_phone, client.id):
            messages.error(request, 'Phone number is already in use.')
            return redirect(edit_mode_url)

        if not address:
            messages.error(request, 'Address is required.')
            return redirect(edit_mode_url)

        client.username = username
        client.email = email
        client.phone = normalized_phone
        client.address = address
        client.location = location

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
        'warranty_component_data_json': json.dumps(
            _product_warranty_component_payload(available_products)
        ),
        'variant_data_json': json.dumps(
            _product_variant_payload(available_products, client=client)
        ),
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
            phone = ''
            if phone_local:
                try:
                    phone = _compose_phone_with_country_code(
                        phone_country_code,
                        phone_local,
                    )
                except PhoneNumberFormatError as exc:
                    validation_errors.append(str(exc))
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
            elif phone and _phone_is_used_by_another_user(phone, request.user.id):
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


@login_required
def whatsapp_integration(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    reminder_lead_days_value = getattr(
        support_settings_obj,
        'whatsapp_reminder_lead_days',
        DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS,
    )
    reminder_lead_days = max(0, int(reminder_lead_days_value))
    return render(
        request,
        'admin/whatsapp_integration.html',
        {
            'bridge_status': whatsapp_bridge_client.get_session_status(),
            'bridge_url': whatsapp_bridge_client.get_bridge_base_url(),
            'support_settings': support_settings_obj,
            'whatsapp_message_placeholders': WHATSAPP_MESSAGE_PLACEHOLDERS,
            'sample_assignment_message': render_whatsapp_assignment_message(
                client_name='Anas',
                company_name=support_settings_obj.company_name or 'Pure H2O',
                product_name='Aqua Purifier',
                web_login_url=request.build_absolute_uri(reverse('login')),
                android_app_url=request.build_absolute_uri(reverse('android_app_download')),
                client_dashboard_url=request.build_absolute_uri(reverse('client_dashboard')),
                support_phone=support_settings_obj.support_phone,
            ),
            'sample_reminder_message': render_whatsapp_reminder_message(
                client_name='Anas',
                company_name=support_settings_obj.company_name or 'Pure H2O',
                spare_name='Carbon Filter',
                product_name='Aqua Purifier',
                reminder_status=(
                    'due today'
                    if reminder_lead_days == 0
                    else f'due in {reminder_lead_days} day(s)'
                ),
                due_date='May 18, 2026',
                support_phone=support_settings_obj.support_phone,
            ),
            'sample_replacement_message': render_whatsapp_replacement_message(
                client_name='Anas',
                company_name=support_settings_obj.company_name or 'Pure H2O',
                spare_name='Carbon Filter',
                product_name='Aqua Purifier',
                replacement_date='May 13, 2026',
                next_due_date='Jun 12, 2026',
                support_phone=support_settings_obj.support_phone,
            ),
        },
    )


@login_required
def whatsapp_bridge_status(request):
    if request.user.role != 'admin':
        return JsonResponse(
            {'detail': 'Only admin users can view WhatsApp bridge status.'},
            status=403,
        )

    return JsonResponse(whatsapp_bridge_client.get_session_status())


def _redirect_to_whatsapp_integration():
    return redirect('whatsapp_integration')


@login_required
def whatsapp_bridge_restart(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    if request.method != 'POST':
        return _redirect_to_whatsapp_integration()

    try:
        whatsapp_bridge_client.restart_session()
    except whatsapp_bridge_client.WhatsAppBridgeError as exc:
        messages.error(request, f'WhatsApp bridge restart failed: {exc}')
    else:
        messages.success(request, 'WhatsApp bridge restarted. A fresh QR will appear shortly.')
    return _redirect_to_whatsapp_integration()


@login_required
def whatsapp_bridge_logout(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    if request.method != 'POST':
        return _redirect_to_whatsapp_integration()

    try:
        whatsapp_bridge_client.logout_session()
    except whatsapp_bridge_client.WhatsAppBridgeError as exc:
        messages.error(request, f'WhatsApp logout failed: {exc}')
    else:
        messages.success(request, 'WhatsApp session logged out. Scan the new QR to reconnect.')
    return _redirect_to_whatsapp_integration()


@login_required
def whatsapp_message_settings(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    if request.method != 'POST':
        return _redirect_to_whatsapp_integration()

    support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    template_defaults = {
        'whatsapp_assignment_message_template': DEFAULT_WHATSAPP_ASSIGNMENT_MESSAGE_TEMPLATE,
        'whatsapp_reminder_message_template': DEFAULT_WHATSAPP_REMINDER_MESSAGE_TEMPLATE,
        'whatsapp_replacement_message_template': DEFAULT_WHATSAPP_REPLACEMENT_MESSAGE_TEMPLATE,
    }
    templates_to_save = {}
    for field_name, default_template in template_defaults.items():
        message_template = (request.POST.get(field_name) or '').strip()
        if not message_template:
            message_template = default_template
        if len(message_template) > 1500:
            messages.error(request, 'WhatsApp message templates must be 1500 characters or less.')
            return _redirect_to_whatsapp_integration()
        templates_to_save[field_name] = message_template

    support_settings_obj.whatsapp_messages_enabled = (
        request.POST.get('whatsapp_messages_enabled') == 'on'
    )
    support_settings_obj.whatsapp_assignment_messages_enabled = (
        request.POST.get('whatsapp_assignment_messages_enabled') == 'on'
    )
    support_settings_obj.whatsapp_spare_reminder_messages_enabled = (
        request.POST.get('whatsapp_spare_reminder_messages_enabled') == 'on'
    )
    support_settings_obj.whatsapp_replacement_messages_enabled = (
        request.POST.get('whatsapp_replacement_messages_enabled') == 'on'
    )
    reminder_lead_days_raw = (
        request.POST.get('whatsapp_reminder_lead_days') or ''
    ).strip()
    try:
        reminder_lead_days = int(reminder_lead_days_raw)
    except ValueError:
        reminder_lead_days = DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS
    support_settings_obj.whatsapp_reminder_lead_days = max(
        0,
        min(365, reminder_lead_days),
    )
    for field_name, message_template in templates_to_save.items():
        setattr(support_settings_obj, field_name, message_template)

    support_settings_obj.save(
        update_fields=[
            'whatsapp_messages_enabled',
            'whatsapp_assignment_messages_enabled',
            'whatsapp_spare_reminder_messages_enabled',
            'whatsapp_replacement_messages_enabled',
            'whatsapp_reminder_lead_days',
            'whatsapp_assignment_message_template',
            'whatsapp_reminder_message_template',
            'whatsapp_replacement_message_template',
            'updated_at',
        ]
    )
    messages.success(request, 'WhatsApp message settings saved.')
    return _redirect_to_whatsapp_integration()


@login_required
def whatsapp_bridge_send_test(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    if request.method != 'POST':
        return _redirect_to_whatsapp_integration()

    recipient_phone = (request.POST.get('recipient_phone') or '').strip()
    message_text = (request.POST.get('message_text') or '').strip()

    if not recipient_phone:
        messages.error(request, 'Enter a recipient WhatsApp number.')
        return _redirect_to_whatsapp_integration()
    if not message_text:
        message_text = 'Pure H2O WhatsApp test message. QR bridge is connected.'

    try:
        result = whatsapp_bridge_client.send_text_message(
            to=recipient_phone,
            message=message_text,
        )
    except whatsapp_bridge_client.WhatsAppBridgeError as exc:
        messages.error(request, f'WhatsApp test message failed: {exc}')
    else:
        message_id = result.get('messageId') or 'accepted by bridge'
        messages.success(request, f'WhatsApp test message sent. Message ID: {message_id}.')
    return _redirect_to_whatsapp_integration()
