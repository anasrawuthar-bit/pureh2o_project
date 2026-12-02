from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
import logging
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.db import transaction
from django.core.validators import URLValidator, validate_email
from django.db.models import Count, Prefetch, Q, Value, Sum
from django.db.models.functions import Replace
from django.http import FileResponse, Http404, JsonResponse
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from .apk_metadata import read_apk_metadata
from . import whatsapp_bridge as whatsapp_bridge_client
from .forms import GalleryPhotoForm, WebsiteProductForm
from .models import (
    DEFAULT_WHATSAPP_ASSIGNMENT_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS,
    DEFAULT_WHATSAPP_REMINDER_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REPLACEMENT_MESSAGE_TEMPLATE,
    AppRelease,
    GalleryPhoto,
    WebsiteProduct,
    WhatsAppOutboundMessage,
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
    add_admin_whatsapp_warning,
    format_whatsapp_error_reason,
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
    ServiceRecord,
    ServiceType,
    SpareHistory,
    Technician,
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

        if password and confirm_password is not None and password != confirm_password:
            validation_errors.append('Password and confirm password do not match.')

        normalized_phone = phone
        if not phone:
            validation_errors.append('Mobile number is required.')
        else:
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
            password=password or None,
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
            'android_apk_available': bool(_customer_app_release()) or _android_apk_is_available(),
            'android_apk_download_name': settings.ANDROID_APK_DOWNLOAD_NAME,
        },
    )


def _customer_app_release():
    return AppRelease.objects.filter(app_type='customer', is_active=True).exclude(apk_file='').exclude(apk_file__isnull=True).first()


def android_app_download(request):
    app_type = request.GET.get('type', 'customer')
    active_release = AppRelease.objects.filter(app_type=app_type, is_active=True).first()
    if active_release and active_release.apk_file:
        try:
            return FileResponse(
                active_release.apk_file.open('rb'),
                as_attachment=True,
                filename=f"pureh2o_{app_type}_v{active_release.version_name}.apk",
                content_type='application/vnd.android.package-archive',
            )
        except Exception:
            pass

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

        # Password not required for clients (phone-based authentication)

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
                password=password or None,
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
def mark_notification_read(request, notification_id):
    if request.method not in {'GET', 'POST'}:
        return redirect('dashboard')

    notification = get_object_or_404(Notification, id=notification_id, user=request.user)
    resolved_redirect_url = resolve_notification_redirect(notification).strip()

    update_fields = []
    if not notification.is_read:
        notification.is_read = True
        update_fields.append('is_read')
    if (
        (not notification.redirect_url or notification.redirect_url == '/app/notifications/')
        and resolved_redirect_url
        and resolved_redirect_url != '/app/notifications/'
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
    if (
        next_url
        and next_url != '/app/notifications/'
        and url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={request.get_host()},
        )
    ):
        return redirect(next_url)
    return redirect('dashboard')


@login_required
def mark_all_notifications_read(request):
    if request.method != 'POST':
        return redirect('dashboard')

    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    messages.success(request, 'All notifications marked as read.')

    next_url = request.POST.get('next', '').strip()
    if next_url and next_url != '/app/notifications/' and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
    ):
        return redirect(next_url)
    return redirect('dashboard')

@login_required
def reports(request):
    """Product Assignment Report (no sales/parts sales)."""
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    now = timezone.now()
    today = timezone.localdate()
    thirty_days_ago = now - timedelta(days=30)

    total_clients = User.objects.filter(role='client').count()
    active_clients = User.objects.filter(role='client', is_active=True).count()
    pending_clients = User.objects.filter(role='client', is_approved=False).count()
    assigned_clients = User.objects.filter(role='client', is_approved=True).count()
    total_products = Product.objects.count()
    total_assignments = ClientProduct.objects.filter(is_active=True).count()
    assignment_rate = round((assigned_clients / total_clients * 100) if total_clients > 0 else 0)
    recent_registrations = User.objects.filter(
        role='client',
        created_at__gte=thirty_days_ago,
    ).count()

    start_raw = (request.GET.get('start_date') or '').strip()
    end_raw = (request.GET.get('end_date') or '').strip()
    status_filter = (request.GET.get('status') or 'active').strip()
    search_query = (request.GET.get('q') or '').strip()
    product_filter = (request.GET.get('product') or '').strip()

    start_date = parse_date(start_raw) if start_raw else None
    end_date = parse_date(end_raw) if end_raw else None
    if start_date and end_date and start_date > end_date:
        start_date, end_date = end_date, start_date

    assignments_qs = ClientProduct.objects.select_related('client', 'product').prefetch_related('warranty_items')
    if status_filter == 'active':
        assignments_qs = assignments_qs.filter(is_active=True)
    elif status_filter == 'inactive':
        assignments_qs = assignments_qs.filter(is_active=False)

    if start_date:
        assignments_qs = assignments_qs.filter(assigned_date__date__gte=start_date)
    if end_date:
        assignments_qs = assignments_qs.filter(assigned_date__date__lte=end_date)
    if product_filter:
        assignments_qs = assignments_qs.filter(product_id=product_filter)
    if search_query:
        assignments_qs = assignments_qs.filter(
            Q(client__username__icontains=search_query)
            | Q(client__phone__icontains=search_query)
            | Q(product__name__icontains=search_query)
            | Q(serial_number__icontains=search_query)
        )

    assignments_qs = assignments_qs.order_by('-assigned_date')
    assignments_list = list(assignments_qs[:200])
    products_list = Product.objects.all().order_by('name')

    range_label = (
        f'{start_date.isoformat()} to {end_date.isoformat()}'
        if start_date and end_date
        else f'From {start_date.isoformat()}' if start_date
        else f'Until {end_date.isoformat()}' if end_date
        else 'All Time'
    )

    return render(request, 'admin/reports.html', {
        'total_clients': total_clients,
        'active_clients': active_clients,
        'pending_clients': pending_clients,
        'assigned_clients': assigned_clients,
        'total_products': total_products,
        'total_assignments': total_assignments,
        'recent_registrations': recent_registrations,
        'assignment_rate': assignment_rate,
        'assignments': assignments_list,
        'filtered_count': len(assignments_list),
        'products_list': products_list,
        'start_date': start_date.isoformat() if start_date else '',
        'end_date': end_date.isoformat() if end_date else '',
        'status_filter': status_filter,
        'product_filter': product_filter,
        'search_query': search_query,
        'range_label': range_label,
        'today': today.isoformat(),
    })


@login_required
def reports_services(request):
    """Service & Technician Performance Report with date & technician filters."""
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    today = timezone.localdate()
    month_start = today.replace(day=1)

    preset = (request.GET.get('preset') or '').strip()
    start_raw = (request.GET.get('start_date') or '').strip()
    end_raw = (request.GET.get('end_date') or '').strip()
    tech_filter = (request.GET.get('technician') or '').strip()
    status_filter = (request.GET.get('status') or 'all').strip()
    payment_filter = (request.GET.get('payment_status') or 'all').strip()

    if preset == 'this_month':
        start_date, end_date = month_start, today
    elif preset == 'last_month':
        prev_end = month_start - timedelta(days=1)
        start_date, end_date = prev_end.replace(day=1), prev_end
    elif preset == 'last_30':
        start_date, end_date = today - timedelta(days=30), today
    elif preset == 'all':
        start_date, end_date = None, None
    else:
        start_date = parse_date(start_raw) if start_raw else (None if (start_raw == '' and end_raw == '' and request.GET) else month_start)
        end_date = parse_date(end_raw) if end_raw else (None if (start_raw == '' and end_raw == '' and request.GET) else today)

    if start_date and end_date and start_date > end_date:
        start_date, end_date = end_date, start_date

    # Current month summary (always shown for quick monthly visibility)
    month_qs = ServiceRecord.objects.filter(scheduled_date__gte=month_start, scheduled_date__lte=today)
    month_total = month_qs.count()
    month_completed = month_qs.filter(status='completed').count()
    month_revenue = month_qs.filter(payment_status='paid').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    month_due = month_qs.filter(payment_status='pending').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    # Filtered queryset
    services_qs = ServiceRecord.objects.select_related('client', 'client_product__product', 'technician')
    if start_date:
        services_qs = services_qs.filter(scheduled_date__gte=start_date)
    if end_date:
        services_qs = services_qs.filter(scheduled_date__lte=end_date)
    if tech_filter == 'unassigned':
        services_qs = services_qs.filter(technician__isnull=True)
    elif tech_filter:
        services_qs = services_qs.filter(technician_id=tech_filter)
    if status_filter and status_filter != 'all':
        services_qs = services_qs.filter(status=status_filter)
    if payment_filter and payment_filter != 'all':
        services_qs = services_qs.filter(payment_status=payment_filter)

    services_list = list(services_qs.order_by('-scheduled_date', '-created_at'))

    filtered_total = len(services_list)
    filtered_completed = sum(1 for s in services_list if s.status == 'completed')
    filtered_pending = sum(1 for s in services_list if s.status in ('pending', 'in_progress'))
    filtered_revenue = sum((s.amount for s in services_list if s.payment_status == 'paid'), Decimal('0.00'))
    filtered_due = sum((s.amount for s in services_list if s.payment_status == 'pending'), Decimal('0.00'))

    # Per-technician breakdown for the date/status/payment window (excluding tech_filter if we want all, or matching services_list)
    tech_map = {}
    for tech in Technician.objects.all().order_by('name'):
        tech_map[tech.id] = {
            'id': tech.id,
            'name': tech.name,
            'phone': tech.phone,
            'is_active': tech.is_active,
            'total_jobs': 0,
            'completed_jobs': 0,
            'pending_jobs': 0,
            'paid_revenue': Decimal('0.00'),
            'due_amount': Decimal('0.00'),
            'total_amount': Decimal('0.00'),
            'completion_rate': 0,
        }

    unassigned_row = {
        'id': None,
        'name': 'Unassigned',
        'phone': '-',
        'is_active': True,
        'total_jobs': 0,
        'completed_jobs': 0,
        'pending_jobs': 0,
        'paid_revenue': Decimal('0.00'),
        'due_amount': Decimal('0.00'),
        'total_amount': Decimal('0.00'),
        'completion_rate': 0,
    }

    for s in services_list:
        row = tech_map.get(s.technician_id) if s.technician_id else unassigned_row
        if row is None:
            continue
        row['total_jobs'] += 1
        if s.status == 'completed':
            row['completed_jobs'] += 1
        elif s.status in ('pending', 'in_progress'):
            row['pending_jobs'] += 1
        if s.payment_status == 'paid':
            row['paid_revenue'] += s.amount
        elif s.payment_status == 'pending':
            row['due_amount'] += s.amount
        row['total_amount'] += s.amount

    technician_rows = []
    for row in tech_map.values():
        if row['total_jobs'] > 0 or not tech_filter:
            row['completion_rate'] = round((row['completed_jobs'] / row['total_jobs'] * 100) if row['total_jobs'] > 0 else 0)
            technician_rows.append(row)
    if unassigned_row['total_jobs'] > 0:
        unassigned_row['completion_rate'] = round((unassigned_row['completed_jobs'] / unassigned_row['total_jobs'] * 100))
        technician_rows.append(unassigned_row)

    technician_rows.sort(key=lambda r: (-r['total_jobs'], -r['paid_revenue'], r['name']))

    range_label = (
        f'{start_date.isoformat()} to {end_date.isoformat()}'
        if start_date and end_date
        else f'From {start_date.isoformat()}' if start_date
        else f'Until {end_date.isoformat()}' if end_date
        else 'All Time'
    )

    return render(request, 'admin/reports_services.html', {
        'month_name': today.strftime('%B %Y'),
        'month_total': month_total,
        'month_completed': month_completed,
        'month_revenue': month_revenue,
        'month_due': month_due,
        'filtered_total': filtered_total,
        'filtered_completed': filtered_completed,
        'filtered_pending': filtered_pending,
        'filtered_revenue': filtered_revenue,
        'filtered_due': filtered_due,
        'technician_rows': technician_rows,
        'services': services_list[:150],
        'technicians': Technician.objects.all().order_by('name'),
        'start_date': start_date.isoformat() if start_date else '',
        'end_date': end_date.isoformat() if end_date else '',
        'tech_filter': tech_filter,
        'status_filter': status_filter,
        'payment_filter': payment_filter,
        'preset': preset,
        'range_label': range_label,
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
            add_admin_whatsapp_warning(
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
    conversations = _whatsapp_hub_conversations()
    active_tab = request.GET.get('tab', 'chats')
    if active_tab not in {'chats', 'qr', 'settings'}:
        active_tab = 'chats'

    return render(
        request,
        'admin/whatsapp_integration.html',
        {
            'bridge_status': whatsapp_bridge_client.get_session_status(),
            'bridge_url': whatsapp_bridge_client.get_bridge_base_url(),
            'support_settings': support_settings_obj,
            'whatsapp_message_placeholders': WHATSAPP_MESSAGE_PLACEHOLDERS,
            'conversations': conversations,
            'active_tab': active_tab,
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


@login_required
def whatsapp_chats(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    return redirect(f"{reverse('whatsapp_integration')}?tab=chats")


def _whatsapp_hub_conversations():
    try:
        live = whatsapp_bridge_client.get_conversations().get('conversations', [])
    except whatsapp_bridge_client.WhatsAppBridgeError:
        live = []
    chats = {chat['id']: chat for chat in live}
    by_phone = {chat['phone']: chat for chat in chats.values() if chat.get('phone')}
    for item in WhatsAppOutboundMessage.objects.all()[:500]:
        phone = item.recipient_phone
        chat = chats.get(item.recipient_id) or by_phone.get(phone)
        timestamp = item.sent_at.isoformat()
        if chat is None:
            chat = {'id': item.recipient_id, 'name': phone or 'WhatsApp contact', 'phone': phone}
            chats[item.recipient_id] = chat
            if phone:
                by_phone[phone] = chat
        elif phone and not chat.get('phone'):
            chat['phone'] = phone
            by_phone[phone] = chat
        if timestamp > (chat.get('lastTimestamp') or ''):
            chat.update(lastTimestamp=timestamp, lastMessage=item.body)
    return sorted(chats.values(), key=lambda chat: chat.get('lastTimestamp') or '', reverse=True)


@login_required
def whatsapp_chat_list(request):
    if request.user.role != 'admin':
        return JsonResponse({'detail': 'Admin only'}, status=403)
    return JsonResponse({'ok': True, 'conversations': _whatsapp_hub_conversations()})


@login_required
def whatsapp_chat_messages(request, chat_id):
    if request.user.role != 'admin':
        return JsonResponse({'detail': 'Only admin users can view WhatsApp chats.'}, status=403)
    try:
        conversation = whatsapp_bridge_client.get_conversation_messages(chat_id)
    except whatsapp_bridge_client.WhatsAppBridgeError:
        conversation = {}
    phone = conversation.get('phone') or ''
    outbox = WhatsAppOutboundMessage.objects.filter(recipient_id=chat_id)
    if phone and len(phone) <= 32:
        outbox.filter(recipient_phone='').update(recipient_phone=phone)
    else:
        phone = outbox.exclude(recipient_phone='').values_list('recipient_phone', flat=True).first() or ''
    if phone:
        outbox = WhatsAppOutboundMessage.objects.filter(Q(recipient_id=chat_id) | Q(recipient_phone=phone))
    live = {message['id']: message for message in conversation.get('messages', [])}
    for item in outbox[:300]:
        message_id = item.bridge_message_id or f'outbox-{item.pk}'
        live.setdefault(message_id, {
            'id': message_id, 'body': item.body, 'fromMe': True,
            'timestamp': item.sent_at.isoformat(), 'status': 'sent',
        })
    messages = sorted(live.values(), key=lambda message: message.get('timestamp') or '')
    return JsonResponse({'ok': True, 'phone': phone, 'messages': messages})


@login_required
def whatsapp_chat_send(request):
    if request.user.role != 'admin':
        return JsonResponse({'ok': False, 'detail': 'Admin only'}, status=403)
    if request.method == 'POST':
        chat_id = (request.POST.get('chat_id') or '').strip()
        message = (request.POST.get('message') or '').strip()
        if not chat_id or not message:
            return JsonResponse({'ok': False, 'detail': 'Recipient and message required.'}, status=400)
        try:
            res = whatsapp_bridge_client.send_text_message(to=chat_id, message=message)
            return JsonResponse({'ok': True, 'result': res})
        except whatsapp_bridge_client.WhatsAppBridgeError as exc:
            return JsonResponse(
                {'ok': False, 'detail': format_whatsapp_error_reason(exc)},
                status=502,
            )
    return JsonResponse({'ok': False, 'detail': 'POST required'}, status=405)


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
        messages.error(
            request,
            f'Could not restart WhatsApp service. Reason: {format_whatsapp_error_reason(exc)}',
        )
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
        messages.error(
            request,
            f'Could not log out of WhatsApp. Reason: {format_whatsapp_error_reason(exc)}',
        )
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
    try:
        delay_seconds = int((request.POST.get('whatsapp_message_delay_seconds') or '6').strip())
        jitter_seconds = int((request.POST.get('whatsapp_message_delay_jitter_seconds') or '4').strip())
    except ValueError:
        messages.error(request, 'Message delay values must be whole seconds.')
        return _redirect_to_whatsapp_integration()
    support_settings_obj.whatsapp_message_delay_seconds = max(2, min(120, delay_seconds))
    support_settings_obj.whatsapp_message_delay_jitter_seconds = max(0, min(60, jitter_seconds))
    for field_name, message_template in templates_to_save.items():
        setattr(support_settings_obj, field_name, message_template)

    support_settings_obj.save(
        update_fields=[
            'whatsapp_messages_enabled',
            'whatsapp_assignment_messages_enabled',
            'whatsapp_spare_reminder_messages_enabled',
            'whatsapp_replacement_messages_enabled',
            'whatsapp_reminder_lead_days',
            'whatsapp_message_delay_seconds',
            'whatsapp_message_delay_jitter_seconds',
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
        messages.error(
            request,
            f'Test message could not be sent. Reason: {format_whatsapp_error_reason(exc)}',
        )
    else:
        message_id = result.get('messageId') or 'accepted by bridge'
        messages.success(request, f'WhatsApp test message sent. Message ID: {message_id}.')
    return _redirect_to_whatsapp_integration()


DEFAULT_SERVICE_TYPES = [
    'Filter Change / Replacement',
    'RO Membrane Service',
    'Leakage & Tube Repair',
    'New Purifier Installation',
    'General Maintenance & Cleaning',
    'TDS & Water Quality Inspection',
    'Booster Pump / Electrical Repair',
]


def _ensure_default_service_types():
    if not ServiceType.objects.exists():
        ServiceType.objects.bulk_create([ServiceType(name=name) for name in DEFAULT_SERVICE_TYPES])


def _parse_service_types_input(request):
    raw_json = (request.POST.get('service_types_json') or '').strip()
    items = []
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                items = [str(x).strip() for x in parsed if str(x).strip()]
        except ValueError:
            items = []
    if not items:
        raw_list = request.POST.getlist('service_types')
        if raw_list:
            items = [str(x).strip() for x in raw_list if str(x).strip()]
    if not items:
        single = (request.POST.get('service_type') or '').strip()
        if single:
            items = [part.strip() for part in single.split(',') if part.strip()]
    # Deduplicate preserving order
    seen = set()
    unique_items = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            unique_items.append(item)
    return unique_items


@login_required
def admin_services(request):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')

    _ensure_default_service_types()

    status_filter = (request.GET.get('status') or '').strip() or 'pending'
    tech_filter = request.GET.get('technician', '').strip()
    client_filter = request.GET.get('client', '').strip()

    services_qs = ServiceRecord.objects.select_related('client', 'client_product__product', 'technician')

    if status_filter and status_filter != 'all':
        services_qs = services_qs.filter(status=status_filter)
    if tech_filter:
        services_qs = services_qs.filter(technician_id=tech_filter)
    if client_filter:
        services_qs = services_qs.filter(client_id=client_filter)

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_qs = ServiceRecord.objects.filter(scheduled_date__gte=month_start, scheduled_date__lte=today)

    total_services = ServiceRecord.objects.count()
    pending_services = ServiceRecord.objects.filter(status='pending').count()
    in_progress_services = ServiceRecord.objects.filter(status='in_progress').count()
    completed_services = ServiceRecord.objects.filter(status='completed').count()
    total_revenue = ServiceRecord.objects.filter(payment_status='paid').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    pending_payments = ServiceRecord.objects.filter(payment_status='pending').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    month_total_services = month_qs.count()
    month_completed_services = month_qs.filter(status='completed').count()
    month_revenue = month_qs.filter(payment_status='paid').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    technicians = Technician.objects.all().order_by('name')
    clients = list(
        User.objects.filter(role='client', is_active=True)
        .prefetch_related(
            Prefetch(
                'clientproduct_set',
                queryset=ClientProduct.objects.filter(is_active=True)
                .select_related('product', 'variant')
                .order_by('-assigned_date', '-id'),
                to_attr='active_service_assignments',
            )
        )
        .order_by('username')
    )
    client_assignments_map = {
        str(client.id): [
            {
                'id': assignment.id,
                'label': assignment.assignment_display_name,
                'serial': assignment.serial_number or '',
            }
            for assignment in getattr(client, 'active_service_assignments', [])
        ]
        for client in clients
    }
    service_types = ServiceType.objects.all().order_by('name')

    return render(request, 'admin/services.html', {
        'services': services_qs[:100],
        'total_services': total_services,
        'pending_services': pending_services,
        'in_progress_services': in_progress_services,
        'completed_services': completed_services,
        'total_revenue': total_revenue,
        'pending_payments': pending_payments,
        'month_name': today.strftime('%B %Y'),
        'month_total_services': month_total_services,
        'month_completed_services': month_completed_services,
        'month_revenue': month_revenue,
        'technicians': technicians,
        'clients': clients,
        'client_assignments_map': client_assignments_map,
        'service_types': service_types,
        'status_filter': status_filter,
        'tech_filter': tech_filter,
        'client_filter': client_filter,
        'today': today.isoformat(),
    })


@login_required
def admin_service_create(request):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    if request.method == 'POST':
        client_id = request.POST.get('client_id')
        if not client_id:
            messages.error(request, 'Please select or add a client.')
            return redirect('admin_services')

        client_product_id = request.POST.get('client_product_id') or None
        machine_name = (request.POST.get('machine_name') or '').strip()
        technician_id = request.POST.get('technician_id') or None
        service_types_list = _parse_service_types_input(request)
        if not service_types_list:
            service_types_list = ['General Maintenance & Cleaning']
        primary_service_type = service_types_list[0][:120]

        status_val = request.POST.get('status', 'pending')
        amount_val = request.POST.get('amount', '0.00').strip() or '0.00'
        payment_method = request.POST.get('payment_method', 'cash')
        payment_status = request.POST.get('payment_status', 'pending')
        work_notes = request.POST.get('work_notes', '').strip()
        client_complaint = request.POST.get('client_complaint', '').strip()
        scheduled_date_str = request.POST.get('scheduled_date', '').strip()

        client = get_object_or_404(User, id=client_id, role='client')
        technician = get_object_or_404(Technician, id=technician_id) if technician_id else None
        client_product = (
            ClientProduct.objects.filter(id=client_product_id, client=client).first()
            if client_product_id and str(client_product_id).isdigit()
            else None
        )

        sched_date = parse_date(scheduled_date_str) if scheduled_date_str else timezone.localdate()
        if not sched_date:
            sched_date = timezone.localdate()

        completed_at = timezone.now() if status_val == 'completed' else None
        try:
            parsed_amount = Decimal(amount_val)
        except (InvalidOperation, ValueError):
            messages.error(request, 'Enter a valid numeric service amount.')
            return redirect('admin_services')

        ServiceRecord.objects.create(
            client=client,
            client_product=client_product,
            machine_name=machine_name,
            technician=technician,
            service_type=primary_service_type,
            service_types=service_types_list,
            status=status_val,
            amount=parsed_amount,
            payment_method=payment_method,
            payment_status=payment_status,
            work_notes=work_notes,
            client_complaint=client_complaint,
            scheduled_date=sched_date,
            completed_at=completed_at,
        )
        messages.success(request, f'Service job created successfully for {client.username}.')
    return redirect('admin_services')


@login_required
def admin_service_update(request, service_id):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    service = get_object_or_404(ServiceRecord, id=service_id)
    if request.method == 'POST':
        status_val = request.POST.get('status', service.status)
        technician_id = request.POST.get('technician_id') or None
        amount_val = request.POST.get('amount', str(service.amount)).strip() or '0.00'
        payment_method = request.POST.get('payment_method', service.payment_method)
        payment_status = request.POST.get('payment_status', service.payment_status)
        work_notes = request.POST.get('work_notes', service.work_notes).strip()

        try:
            parsed_amount = Decimal(amount_val)
        except (InvalidOperation, ValueError):
            messages.error(request, 'Enter a valid numeric service amount.')
            return redirect('admin_services')

        if 'machine_name' in request.POST:
            service.machine_name = (request.POST.get('machine_name') or '').strip()
        if 'client_complaint' in request.POST:
            service.client_complaint = (request.POST.get('client_complaint') or '').strip()
        if 'scheduled_date' in request.POST:
            parsed_sched = parse_date((request.POST.get('scheduled_date') or '').strip())
            if parsed_sched:
                service.scheduled_date = parsed_sched

        parsed_types = _parse_service_types_input(request)
        if parsed_types:
            service.service_types = parsed_types
            service.service_type = parsed_types[0][:120]

        if technician_id:
            service.technician = get_object_or_404(Technician, id=technician_id)
        else:
            service.technician = None

        service.status = status_val
        service.amount = parsed_amount
        service.payment_method = payment_method
        service.payment_status = payment_status
        service.work_notes = work_notes
        if status_val == 'completed' and not service.completed_at:
            service.completed_at = timezone.now()
        service.save()
        messages.success(request, f'Service job #{service.id} updated.')
    return redirect('admin_services')


@login_required
def admin_service_type_create(request):
    if getattr(request.user, 'role', None) != 'admin':
        if 'application/json' in request.headers.get('Accept', ''):
            return JsonResponse({'error': 'Forbidden'}, status=403)
        return redirect('client_dashboard')

    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        wants_json = 'application/json' in request.headers.get('Accept', '')
        if not name:
            if wants_json:
                return JsonResponse({'error': 'Service type name is required.'}, status=400)
            messages.error(request, 'Service type name is required.')
            return redirect('admin_services')

        obj, created = ServiceType.objects.get_or_create(name__iexact=name, defaults={'name': name})
        if wants_json:
            return JsonResponse({'id': obj.id, 'name': obj.name, 'created': created})
        if created:
            messages.success(request, f'Service type "{obj.name}" added.')
        else:
            messages.info(request, f'Service type "{obj.name}" already exists.')
    return redirect('admin_services')


@login_required
def admin_service_type_delete(request, type_id):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    stype = get_object_or_404(ServiceType, id=type_id)
    if request.method == 'POST':
        name = stype.name
        stype.delete()
        messages.success(request, f'Service type "{name}" deleted.')
    return redirect('admin_services')


@login_required
def admin_quick_client_create(request):
    if getattr(request.user, 'role', None) != 'admin':
        return JsonResponse({'error': 'Forbidden'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)

    username = (request.POST.get('username') or '').strip()
    phone = (request.POST.get('phone') or '').strip()
    address = (request.POST.get('address') or '').strip()
    location = (request.POST.get('location') or '').strip()

    if not username or not phone:
        return JsonResponse({'error': 'Client name and mobile number are required.'}, status=400)

    try:
        normalized_phone = normalize_phone_number(phone)
    except PhoneNumberFormatError as exc:
        return JsonResponse({'error': str(exc)}, status=400)

    existing = find_user_by_phone_number(User, normalized_phone)
    if existing:
        return JsonResponse({
            'id': existing.id,
            'username': existing.username,
            'phone': existing.phone,
            'existing': True,
        })

    base_username = username
    suffix = 1
    while User.objects.filter(username__iexact=username).exists():
        suffix += 1
        username = f'{base_username} {suffix}'

    client = User.objects.create_user(
        username=username,
        phone=normalized_phone,
        address=address,
        location=location,
        role='client',
        is_approved=True,
        is_active=True,
    )
    return JsonResponse({
        'id': client.id,
        'username': client.username,
        'phone': client.phone,
        'existing': False,
    }, status=201)


@login_required
def admin_service_delete(request, service_id):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    service = get_object_or_404(ServiceRecord, id=service_id)
    if request.method == 'POST':
        service.delete()
        messages.success(request, 'Service job deleted.')
    return redirect('admin_services')


@login_required
def admin_technician_create(request):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()
        skills = request.POST.get('skills', '').strip() or 'Water Purifier Technician'
        notes = request.POST.get('notes', '').strip()

        if not name or not phone:
            messages.error(request, 'Technician name and phone are required.')
        elif Technician.objects.filter(phone=phone).exists():
            messages.error(request, 'A technician with this phone number already exists.')
        else:
            Technician.objects.create(name=name, phone=phone, email=email, skills=skills, notes=notes)
            messages.success(request, f'Technician {name} added successfully.')
    return redirect('admin_services')


@login_required
def admin_technician_toggle(request, tech_id):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    technician = get_object_or_404(Technician, id=tech_id)
    if request.method == 'POST':
        technician.is_active = not technician.is_active
        technician.save()
        messages.info(request, f'Technician {technician.name} is now {"Active" if technician.is_active else "Inactive"}.')
    return redirect('admin_services')


@login_required
def admin_app_release_inspect(request):
    if request.user.role != 'admin':
        return JsonResponse({'error': 'Administrator access required.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST to inspect an APK.'}, status=405)
    try:
        return JsonResponse(read_apk_metadata(request.FILES.get('apk_file')))
    except ValidationError as error:
        return JsonResponse({'error': error.messages[0]}, status=400)


@login_required
def admin_app_releases(request):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')

    if request.method == 'POST':
        app_type = request.POST.get('app_type', 'customer')
        version_name = request.POST.get('version_name', '').strip()
        version_code_str = request.POST.get('version_code', '').strip()
        min_code_str = request.POST.get('min_supported_version_code', '1').strip()
        release_notes = request.POST.get('release_notes', '').strip()
        is_active = request.POST.get('is_active') == 'on'
        is_mandatory = request.POST.get('is_mandatory_update') == 'on'
        apk_file = request.FILES.get('apk_file')

        if app_type not in dict(AppRelease.APP_TYPE_CHOICES):
            messages.error(request, 'Select a valid target application.')
        elif not apk_file or Path(apk_file.name).suffix.lower() != '.apk':
            messages.error(request, 'Select an APK file.')
        elif not version_name or len(version_name) > 30 or not version_code_str:
            messages.error(request, 'Version name and version code are required.')
        else:
            try:
                version_code = int(version_code_str)
                min_code = int(min_code_str) if min_code_str else 1
                if not 1 <= min_code <= version_code <= 2147483647:
                    raise ValueError
            except ValueError:
                messages.error(request, 'Enter positive version codes. The minimum supported code cannot exceed the release code.')
            else:
                release = AppRelease.objects.create(
                    app_type=app_type,
                    version_name=version_name,
                    version_code=version_code,
                    min_supported_version_code=min_code,
                    apk_file=apk_file,
                    release_notes=release_notes,
                    is_active=is_active,
                    is_mandatory_update=is_mandatory,
                )
                messages.success(request, f'Release v{release.version_name} ({release.get_app_type_display()}) uploaded!')
                return redirect('admin_app_releases')

    releases = AppRelease.objects.all().order_by('-created_at')
    active_customer = AppRelease.objects.filter(app_type='customer', is_active=True).first()
    active_admin = AppRelease.objects.filter(app_type='admin', is_active=True).first()

    return render(request, 'admin/app_releases.html', {
        'releases': releases,
        'active_customer': active_customer,
        'active_admin': active_admin,
    })


def _website_context():
    return {
        'site_whatsapp': '919087495253',
        'site_phone_ashif': '+91 90874 95253',
        'site_phone_arif': '+91 89431 25734',
        'site_email': 'pureh2opattambi@gmail.com',
        'site_instagram': 'https://www.instagram.com/_pure_h2o/',
        'site_instagram_handle': '@_pure_h2o',
    }


def website_home(request):
    context = _website_context()
    context['hero_product'] = WebsiteProduct.objects.filter(is_published=True).order_by(
        '-is_homepage_featured', 'position', 'pk',
    ).first()
    context['customer_release'] = _customer_app_release()
    context['gallery_photos'] = GalleryPhoto.objects.all()[:3]
    return render(request, 'website/home.html', context)


def website_about(request):
    return render(request, 'website/about.html', _website_context())


def website_products(request):
    context = _website_context()
    context['featured_products'] = WebsiteProduct.objects.filter(is_published=True)
    return render(request, 'website/products.html', context)


@login_required
def admin_website_products(request, product_id=None):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    product = get_object_or_404(WebsiteProduct, pk=product_id) if product_id is not None else None
    if request.method == 'POST':
        if product and request.POST.get('action') == 'feature':
            with transaction.atomic():
                WebsiteProduct.objects.filter(is_homepage_featured=True).exclude(pk=product.pk).update(is_homepage_featured=False)
                if not WebsiteProduct.objects.filter(pk=product.pk, is_published=True).update(is_homepage_featured=True):
                    transaction.set_rollback(True)
                    messages.error(request, 'Publish the product before featuring it.')
                else:
                    messages.success(request, 'Homepage product updated.')
            return redirect('admin_website_products')
        if product and request.POST.get('action') == 'delete':
            product.delete()
            messages.success(request, 'Product card removed from the website.')
            return redirect('admin_website_products')
        form = WebsiteProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            form.save()
            messages.success(request, 'Website product saved.')
            return redirect('admin_website_products')
    else:
        form = WebsiteProductForm(instance=product)

    return render(request, 'admin/website_products.html', {
        'form': form,
        'product': product,
        'website_products': WebsiteProduct.objects.all(),
    })


def website_solutions(request):
    return render(request, 'website/solutions.html', _website_context())


def website_gallery(request):
    return render(request, 'website/gallery.html', {
        **_website_context(),
        'gallery_photos': GalleryPhoto.objects.all(),
    })


@login_required
def admin_gallery(request, photo_id=None):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    photo = get_object_or_404(GalleryPhoto, pk=photo_id) if photo_id is not None else None
    form = GalleryPhotoForm(instance=photo)
    if request.method == 'POST':
        if photo and request.POST.get('action') == 'delete':
            photo.delete()
            messages.success(request, 'Photo removed from the gallery.')
            return redirect('admin_gallery')
        form = GalleryPhotoForm(request.POST, request.FILES, instance=photo)
        if form.is_valid():
            form.save()
            messages.success(request, 'Gallery photo saved.')
            return redirect('admin_gallery')

    return render(request, 'admin/gallery.html', {
        'form': form,
        'photo': photo,
        'photos': GalleryPhoto.objects.all(),
    })


def website_contact(request):
    return render(request, 'website/contact.html', _website_context())


def website_privacy_policy(request):
    return render(request, 'website/privacy_policy.html', _website_context())


def website_delete_account(request):
    context = _website_context()
    deleted = False
    if request.method == 'POST':
        if not request.user.is_authenticated:
            messages.error(request, 'Please sign in first to permanently delete your account.')
            return redirect(f"{reverse('login')}?next={reverse('website_delete_account')}")
        if getattr(request.user, 'role', None) == 'admin' or request.user.is_superuser:
            messages.error(request, 'Administrator accounts cannot be deleted from this self-service page.')
            return redirect('website_delete_account')
        if request.POST.get('confirm_delete') != 'on':
            messages.error(request, 'Please tick the confirmation box to proceed.')
            return redirect('website_delete_account')

        from django.contrib.auth import logout as auth_logout

        target_user = request.user
        auth_logout(request)
        if target_user.logo:
            try:
                target_user.logo.delete(save=False)
            except Exception:
                pass
        target_user.delete()
        deleted = True

    context['deleted'] = deleted
    return render(request, 'website/delete_account.html', context)


@login_required
def admin_app_release_toggle(request, release_id):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    release = get_object_or_404(AppRelease, id=release_id)
    if request.method == 'POST':
        release.is_active = not release.is_active
        release.save()
        messages.info(request, f'Release {release.version_name} active status toggled.')
    return redirect('admin_app_releases')


@login_required
def admin_app_release_delete(request, release_id):
    if getattr(request.user, 'role', None) != 'admin':
        return redirect('client_dashboard')
    release = get_object_or_404(AppRelease, id=release_id)
    if request.method == 'POST':
        release.delete()
        messages.success(request, 'Release deleted.')
    return redirect('admin_app_releases')

