from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from rest_framework import status, permissions
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.authtoken.models import Token
from django.db import transaction
from django.db.models import Count, Prefetch, Q, Sum
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from .apk_metadata import read_apk_metadata
from .forms import GalleryPhotoForm, WebsiteProductForm
from .models import (
    DEFAULT_WHATSAPP_ASSIGNMENT_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS,
    DEFAULT_WHATSAPP_REMINDER_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REPLACEMENT_MESSAGE_TEMPLATE,
    AppRelease,
    GalleryPhoto,
    SupportCallLog,
    SupportSettings,
    User,
    WebsiteProduct,
    WhatsAppOutboundMessage,
)
from .serializers import (
    UserSerializer,
    LoginSerializer,
    CustomerPhoneLoginSerializer,
    RegisterSerializer,
    AdminClientSerializer,
)
from .profile_history import TRACKED_PROFILE_FIELDS, record_profile_history
from .support_utils import get_support_contact_data
from . import whatsapp_bridge as whatsapp_bridge_client
from .whatsapp_messages import (
    format_whatsapp_error_reason,
    is_whatsapp_message_enabled,
    render_whatsapp_assignment_message,
    render_whatsapp_reminder_message,
    send_whatsapp_message_if_enabled,
)
from notifications.models import Notification
from notifications.redirects import (
    build_client_dashboard_url,
    build_client_product_detail_url,
    build_whatsapp_url,
    build_pending_approvals_url,
)
from notifications.services import collect_spare_alerts_for_user, sync_spare_notifications_for_user
from products.assignment_utils import parse_assignment_datetime, parse_warranty_payload
from products.models import (
    ClientProduct,
    ClientProductWarrantyItem,
    Product,
    ServiceRecord,
    SpareHistory,
    Technician,
)
from products.serializers import ServiceRecordSerializer

ADMIN_SPARE_DAYS_OPTIONS = [5, 10, 15, 20, 30, 45, 60, 90]
ADMIN_SPARE_ALERT_LIMIT = 10


def _create_default_warranty_items(assignment, warranty_payload, request_data=None):
    if not warranty_payload or not warranty_payload.get('warranty_start_date'):
        return []
    components = list(assignment.product.warranty_components.all())
    if components:
        custom_ids = None
        period_overrides = {}
        if request_data is not None:
            raw_ids = request_data.get('warranty_component_ids')
            if isinstance(raw_ids, list):
                custom_ids = {int(x) for x in raw_ids if str(x).isdigit()}
            raw_periods = request_data.get('warranty_component_periods')
            if isinstance(raw_periods, dict):
                period_overrides = raw_periods

        created_items = []
        for component in components:
            include = component.id in custom_ids if custom_ids is not None else component.include_by_default
            if not include:
                continue
            override = period_overrides.get(str(component.id)) or period_overrides.get(component.id) or {}
            p_val = component.warranty_period_value
            p_unit = component.warranty_period_unit
            if isinstance(override, dict):
                try:
                    cand = int(override.get('value') or 0)
                    if 1 <= cand <= 120:
                        p_val = cand
                except (TypeError, ValueError):
                    pass
                cand_unit = str(override.get('unit') or '').strip().lower()
                if cand_unit in {'months', 'years'}:
                    p_unit = cand_unit
            created_items.append(
                ClientProductWarrantyItem.objects.create(
                    client_product=assignment,
                    source_component=component,
                    name=component.name,
                    warranty_start_date=warranty_payload['warranty_start_date'],
                    warranty_period_value=p_val,
                    warranty_period_unit=p_unit,
                    coverage_source='included',
                )
            )
        return created_items
    return [
        ClientProductWarrantyItem.objects.create(
            client_product=assignment,
            name='Whole Product',
            warranty_start_date=warranty_payload['warranty_start_date'],
            warranty_period_value=warranty_payload['warranty_period_value'],
            warranty_period_unit=warranty_payload['warranty_period_unit'],
            coverage_source='included',
        )
    ]


def _assignment_warranty_payload_for_product(product, warranty_payload):
    if not warranty_payload:
        return warranty_payload
    if product.warranty_components.all():
        return {
            'warranty_start_date': warranty_payload.get('warranty_start_date'),
            'warranty_period_value': None,
            'warranty_period_unit': '',
        }
    return warranty_payload


def _resolve_assignment_variant(product, client, payload, *, allow_existing=False):
    active_variants = [variant for variant in product.variants.all() if variant.is_active]
    raw_variant_id = str(payload.get('variant_id') or '').strip()

    if not active_variants:
        return None, None
    if not raw_variant_id:
        if len(active_variants) == 1:
            variant = active_variants[0]
        else:
            return None, {'variant_id': ['Select a product color.']}
    else:
        if not raw_variant_id.isdigit():
            return None, {'variant_id': ['Select a valid product color.']}
        variant = next(
            (item for item in active_variants if item.id == int(raw_variant_id)),
            None,
        )
        if variant is None:
            return None, {'variant_id': ['Select an available product color.']}

    return variant, None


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


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def login_api(request):
    serializer = LoginSerializer(data=request.data)
    if serializer.is_valid():
        user = serializer.validated_data['user']
        token, created = Token.objects.get_or_create(user=user)
        return Response({
            'token': token.key,
            'user': UserSerializer(user).data
        })
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def customer_login_api(request):
    serializer = CustomerPhoneLoginSerializer(data=request.data)
    if serializer.is_valid():
        user = serializer.validated_data['user']
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'token': token.key, 'user': UserSerializer(user).data})
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def app_version_api(request):
    try:
        cust_download_url = request.build_absolute_uri(reverse('android_app_download') + '?type=customer')
        admin_download_url = request.build_absolute_uri(reverse('android_app_download') + '?type=admin')
    except Exception:
        cust_download_url = ''
        admin_download_url = ''

    from accounts.models import AppRelease
    cust_rel = AppRelease.objects.filter(app_type='customer', is_active=True).first()
    admin_rel = AppRelease.objects.filter(app_type='admin', is_active=True).first()

    customer_info = {
        'latest_version': cust_rel.version_name if cust_rel else '1.0.0',
        'latest_version_code': cust_rel.version_code if cust_rel else 1,
        'min_supported_version_code': cust_rel.min_supported_version_code if cust_rel else 1,
        'apk_download_url': cust_download_url,
        'release_notes': cust_rel.release_notes if cust_rel else '',
        'is_mandatory_update': cust_rel.is_mandatory_update if cust_rel else False,
    }

    admin_info = {
        'latest_version': admin_rel.version_name if admin_rel else '1.0.0',
        'latest_version_code': admin_rel.version_code if admin_rel else 1,
        'min_supported_version_code': admin_rel.min_supported_version_code if admin_rel else 1,
        'apk_download_url': admin_download_url,
        'release_notes': admin_rel.release_notes if admin_rel else '',
        'is_mandatory_update': admin_rel.is_mandatory_update if admin_rel else False,
    }

    return Response({
        'app_name': 'PureH2O',
        'customer_app': customer_info,
        'admin_app': admin_info,
    })


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def admin_login_api(request):
    payload = request.data.copy()
    payload['account_type'] = 'admin'
    serializer = LoginSerializer(data=payload)
    if serializer.is_valid():
        user = serializer.validated_data['user']
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'token': token.key, 'user': UserSerializer(user).data})
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


def _spare_alert_key(alert):
    return (
        f"{alert['client_product_id']}:"
        f"{alert['spare_id']}:"
        f"{alert['due_date'].isoformat()}"
    )


def _coerce_admin_spare_days(raw_value):
    try:
        days = int(str(raw_value or '10').strip())
    except ValueError:
        days = 10
    return days if days > 0 else 10


def _manual_spare_reminder_status(alert):
    if alert['status'] == 'overdue':
        return f"overdue by {alert['days_overdue']} day(s)"
    if alert['status'] == 'due_today':
        return 'due today'
    return f"due in {alert['days_left']} day(s)"


def _admin_spare_alerts(user, days_filter):
    alerts = collect_spare_alerts_for_user(user, lookahead_days=days_filter)
    support_data = get_support_contact_data()
    company_name = support_data.get('company_name', 'Pure H2O')
    support_phone = support_data.get('support_phone', '')
    reminder_whatsapp_enabled = is_whatsapp_message_enabled('reminder')
    for alert in alerts:
        alert['alert_key'] = _spare_alert_key(alert)
        client = alert.get('client')
        phone = getattr(client, 'phone', '')
        alert['whatsapp_url'] = ''
        if phone and reminder_whatsapp_enabled:
            reminder_message = render_whatsapp_reminder_message(
                client_name=alert['client_username'],
                company_name=company_name,
                spare_name=alert['spare_name'],
                product_name=alert['product_name'],
                reminder_status=_manual_spare_reminder_status(alert),
                due_date=alert['due_date'].strftime('%b %d, %Y'),
                support_phone=support_phone,
            )
            alert['whatsapp_url'] = build_whatsapp_url(phone, reminder_message)
    return alerts


def _serialize_admin_spare_alert(alert):
    client = alert.get('client')
    return {
        'alert_key': alert['alert_key'],
        'client_id': getattr(client, 'id', None),
        'client_username': alert['client_username'],
        'client_phone': getattr(client, 'phone', ''),
        'client_address': getattr(client, 'address', ''),
        'client_location': getattr(client, 'location', ''),
        'google_maps_directions_url': getattr(client, 'google_maps_directions_url', ''),
        'client_product_id': alert['client_product_id'],
        'product_name': alert['product_name'],
        'spare_id': alert['spare_id'],
        'spare_name': alert['spare_name'],
        'duration': alert['duration'],
        'duration_days': alert['duration_days'],
        'due_date': alert['due_date'].isoformat(),
        'days_left': alert['days_left'],
        'days_overdue': alert['days_overdue'],
        'status': alert['status'],
        'client_response': alert['client_response'],
        'response_note': alert['response_note'],
        'responded_at': alert['responded_at'],
        'whatsapp_url': alert['whatsapp_url'],
    }


def _send_product_assignment_whatsapp(request, assignment, company_name, support_phone):
    message = render_whatsapp_assignment_message(
        client_name=assignment.client.username,
        company_name=company_name,
        product_name=assignment.product.name,
        web_login_url=request.build_absolute_uri(reverse('login')),
        android_app_url=request.build_absolute_uri(reverse('android_app_download')),
        client_dashboard_url=request.build_absolute_uri(reverse('client_dashboard')),
        support_phone=support_phone,
    )
    return send_whatsapp_message_if_enabled(
        phone=assignment.client.phone,
        message_type='assignment',
        message=message,
    )


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def register_api(request):
    serializer = RegisterSerializer(data=request.data)
    if serializer.is_valid():
        user = serializer.save()
        
        # Notify admin
        admin_users = User.objects.filter(role='admin')
        for admin in admin_users:
            Notification.objects.create(
                user=admin,
                title='New Client Registration',
                message=f'New client {user.username} has registered and needs approval.',
                notification_type='registration',
                redirect_url=build_pending_approvals_url(),
            )
        
        return Response({
            'message': 'Registration successful! Wait for admin approval.',
            'user': UserSerializer(user).data
        }, status=status.HTTP_201_CREATED)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

@api_view(['GET'])
def dashboard_api(request):
    user = request.user
    sync_spare_notifications_for_user(user)
    if user.role == 'admin':
        days_filter = _coerce_admin_spare_days(request.query_params.get('days'))
        total_clients = User.objects.filter(role='client').count()
        pending_clients = User.objects.filter(role='client', is_approved=False).count()
        assigned_clients = User.objects.filter(role='client', is_approved=True).count()
        total_products = Product.objects.count()
        spare_alerts = _admin_spare_alerts(user, days_filter)
        overdue_count = len([alert for alert in spare_alerts if alert['status'] == 'overdue'])
        due_soon_count = len(
            [alert for alert in spare_alerts if alert['status'] in ['due_today', 'due_soon']]
        )
        
        return Response({
            'role': 'admin',
            'total_clients': total_clients,
            'pending_clients': pending_clients,
            'assigned_clients': assigned_clients,
            'total_products': total_products,
            'spare_alert_total': len(spare_alerts),
            'spare_alert_overdue': overdue_count,
            'spare_alert_due_soon': due_soon_count,
            'spare_alert_limit': ADMIN_SPARE_ALERT_LIMIT,
            'days_filter': days_filter,
            'days_filter_options': ADMIN_SPARE_DAYS_OPTIONS,
            'spare_alerts': [
                _serialize_admin_spare_alert(alert)
                for alert in spare_alerts[:ADMIN_SPARE_ALERT_LIMIT]
            ],
        })
    else:
        client_products = ClientProduct.objects.filter(
            client=user,
            is_active=True,
        ).select_related('product', 'variant').prefetch_related('warranty_items')
        from products.serializers import ClientProductSerializer
        spare_alerts = collect_spare_alerts_for_user(user)
        return Response({
            'role': 'client',
            'products': ClientProductSerializer(client_products, many=True).data,
            'spare_alerts': [
                {
                    'client_product_id': alert['client_product_id'],
                    'spare_id': alert['spare_id'],
                    'product_name': alert['product_name'],
                    'spare_name': alert['spare_name'],
                    'duration': alert['duration'],
                    'duration_days': alert['duration_days'],
                    'due_date': alert['due_date'],
                    'days_left': alert['days_left'],
                    'status': alert['status'],
                    'client_response': alert['client_response'],
                    'response_note': alert['response_note'],
                    'responded_at': alert['responded_at'],
                }
                for alert in spare_alerts
            ],
        })

@api_view(['GET'])
def profile_api(request):
    return Response(UserSerializer(request.user).data)

@api_view(['PUT'])
def update_profile_api(request):
    allowed_fields = {
        'username',
        'email',
        'phone',
        'address',
        'location',
        'spare_alert_lead_days',
    }
    payload = {
        field: request.data.get(field)
        for field in allowed_fields
        if field in request.data
    }
    if 'logo' in request.FILES:
        payload['logo'] = request.FILES['logo']

    if not payload:
        return Response(
            {'detail': 'No editable profile fields were provided.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    old_values = {field: getattr(request.user, field, None) for field in TRACKED_PROFILE_FIELDS}
    serializer = UserSerializer(request.user, data=payload, partial=True)
    if serializer.is_valid():
        serializer.save()
        new_values = {
            field: getattr(request.user, field, None) for field in TRACKED_PROFILE_FIELDS
        }
        record_profile_history(
            user=request.user,
            changed_by=request.user,
            old_values=old_values,
            new_values=new_values,
        )
        return Response(serializer.data)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def update_profile_photo_api(request):
    uploaded_logo = request.FILES.get('logo') or request.FILES.get('profile_photo')
    if not uploaded_logo:
        return Response(
            {'logo': ['Choose a profile photo to upload.']},
            status=status.HTTP_400_BAD_REQUEST,
        )

    old_values = {field: getattr(request.user, field, None) for field in TRACKED_PROFILE_FIELDS}
    serializer = UserSerializer(request.user, data={'logo': uploaded_logo}, partial=True)
    if serializer.is_valid():
        serializer.save()
        new_values = {field: getattr(request.user, field, None) for field in TRACKED_PROFILE_FIELDS}
        record_profile_history(
            user=request.user,
            changed_by=request.user,
            old_values=old_values,
            new_values=new_values,
        )
        return Response(serializer.data)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def support_contact_api(request):
    return Response(get_support_contact_data())


@api_view(['POST'])
def support_call_api(request):
    action = (request.data.get('action') or '').strip()
    source_screen = (request.data.get('source_screen') or '').strip()
    phone_number = (request.data.get('phone_number') or '').strip()
    note = (request.data.get('note') or '').strip()

    if action != 'call_now':
        return Response(
            {'action': ['Use action: call_now.']},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not phone_number:
        phone_number = get_support_contact_data().get('support_phone', '')
    if not phone_number:
        return Response(
            {'phone_number': ['Support phone is not configured.']},
            status=status.HTTP_400_BAD_REQUEST,
        )

    log_entry = SupportCallLog.objects.create(
        user=request.user,
        action=action,
        phone_number=phone_number,
        source_screen=source_screen[:120],
        note=note,
    )

    return Response(
        {
            'message': 'Call action logged successfully.',
            'id': log_entry.id,
            'action': log_entry.action,
        }
    )


def _deny_if_not_admin(request):
    if not request.user.is_authenticated or getattr(request.user, 'role', None) != 'admin':
        return Response(
            {'detail': 'Only admin users can perform this action.'},
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


def _is_truthy(value):
    return str(value or '').strip().lower() in {'1', 'true', 'yes', 'on'}


@api_view(['GET'])
def admin_clients_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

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
                to_attr='admin_active_assignments',
            )
        )
        .order_by('-created_at')
    )
    serializer = AdminClientSerializer(clients, many=True)
    return Response(serializer.data)


@api_view(['POST'])
def create_admin_client_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    email = str(request.data.get('email') or '').strip()
    if email and User.objects.filter(email__iexact=email).exists():
        return Response(
            {'email': ['Email is already in use.']},
            status=status.HTTP_400_BAD_REQUEST,
        )

    serializer = RegisterSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    client = serializer.save()
    return Response(
        {
            'message': f'Client {client.username} created.',
            'client': AdminClientSerializer(client).data,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
def assign_product_api(request, client_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    product_id = request.data.get('product_id')
    if not product_id:
        return Response(
            {'product_id': ['This field is required.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    assignment_datetime = parse_assignment_datetime(request.data.get('assigned_date'))
    if assignment_datetime is None:
        return Response(
            {'assigned_date': ['Choose a valid assigned date.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    warranty_payload, warranty_errors = parse_warranty_payload(request.data)
    if warranty_errors:
        return Response(warranty_errors, status=status.HTTP_400_BAD_REQUEST)

    client = get_object_or_404(User, id=client_id, role='client')
    product = get_object_or_404(
        Product.objects.prefetch_related('variants', 'warranty_components'),
        id=product_id,
    )
    replace_current = _is_truthy(request.data.get('replace_current'))
    variant, variant_errors = _resolve_assignment_variant(
        product,
        client,
        request.data,
        allow_existing=replace_current,
    )
    if variant_errors:
        return Response(variant_errors, status=status.HTTP_400_BAD_REQUEST)
    installation_payload = _assignment_installation_payload(request.data)

    active_assignments = ClientProduct.objects.filter(client=client, is_active=True)
    if replace_current:
        keep_filter = {'product': product, 'variant': variant}
        active_assignments.exclude(**keep_filter).update(is_active=False)

    assignment = None
    duplicate_query = active_assignments.filter(product=product, variant=variant)
    if installation_payload['serial_number']:
        assignment = duplicate_query.filter(
            serial_number__iexact=installation_payload['serial_number'],
        ).first()
    else:
        assignment = duplicate_query.filter(
            installation_label__iexact=installation_payload['installation_label'],
        ).first()
    created_new_assignment = False
    if assignment is None:
        assignment_warranty_payload = _assignment_warranty_payload_for_product(
            product,
            warranty_payload,
        )
        assignment = ClientProduct.objects.create(
            client=client,
            product=product,
            variant=variant,
            **installation_payload,
            assigned_date=assignment_datetime,
            **assignment_warranty_payload,
        )
        _create_default_warranty_items(assignment, warranty_payload, request.data)
        created_new_assignment = True
    elif replace_current:
        assignment_warranty_payload = _assignment_warranty_payload_for_product(
            product,
            warranty_payload,
        )
        assignment.assigned_date = assignment_datetime
        assignment.installation_label = installation_payload['installation_label']
        assignment.installation_address = installation_payload['installation_address']
        assignment.serial_number = installation_payload['serial_number']
        assignment.warranty_start_date = assignment_warranty_payload['warranty_start_date']
        assignment.warranty_period_value = assignment_warranty_payload['warranty_period_value']
        assignment.warranty_period_unit = assignment_warranty_payload['warranty_period_unit']
        assignment.warranty_items.filter(replaced_at__isnull=True).update(
            replaced_at=timezone.now(),
            replaced_on=timezone.localdate(),
            replacement_note='Closed by product reassignment.',
        )
        assignment.save(
            update_fields=[
                'assigned_date',
                'installation_label',
                'installation_address',
                'serial_number',
                'warranty_start_date',
                'warranty_period_value',
                'warranty_period_unit',
            ]
        )
        _create_default_warranty_items(assignment, warranty_payload, request.data)

    if not client.is_approved:
        client.is_approved = True
        client.save(update_fields=['is_approved'])

    if created_new_assignment:
        support_data = get_support_contact_data()
        _send_product_assignment_whatsapp(
            request,
            assignment,
            support_data.get('company_name', 'Pure H2O'),
            support_data.get('support_phone', ''),
        )

    return Response(
        {
            'message': (
                f'{assignment.assignment_display_name} assigned to {client.username}.'
                if created_new_assignment
                else f'{assignment.assignment_display_name} is already assigned to {client.username}.'
            ),
            'client_is_approved': client.is_approved,
            'assignment': {
                'client_product_id': assignment.id,
                'product_id': product.id,
                'product_name': product.name,
                'product_image': (
                    variant.image.url
                    if variant and variant.image
                    else (product.primary_image.url if product.primary_image else '')
                ),
                'variant_id': variant.id if variant else None,
                'variant_name': variant.name if variant else '',
                'variant_color_code': variant.color_code if variant else '',
                'product_display_name': assignment.product_display_name,
                'assignment_display_name': assignment.assignment_display_name,
                'installation_label': assignment.installation_label,
                'installation_address': assignment.installation_address,
                'serial_number': assignment.serial_number,
                'assigned_date': assignment.assigned_date,
                'has_warranty': assignment.has_warranty,
                'is_warranty_active': assignment.is_warranty_active,
                'warranty_start_date': assignment.warranty_start_date,
                'warranty_period_value': assignment.warranty_period_value,
                'warranty_period_unit': assignment.warranty_period_unit,
                'warranty_end_date': assignment.warranty_end_date,
                'warranty_period_label': assignment.warranty_period_label,
                'warranty_status_label': assignment.warranty_status_label,
                'warranty_component_summary': assignment.warranty_component_summary,
                'warranty_items': [
                    {
                        'id': item.id,
                        'name': item.name,
                        'warranty_start_date': item.warranty_start_date,
                        'warranty_end_date': item.warranty_end_date,
                        'warranty_period_label': item.warranty_period_label,
                        'is_warranty_active': item.is_warranty_active,
                        'warranty_status_label': item.warranty_status_label,
                        'coverage_source': item.coverage_source,
                    }
                    for item in assignment.warranty_items.all()
                    if item.is_current
                ],
            },
            'created': created_new_assignment,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['POST'])
def remove_assignment_api(request, client_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    client = get_object_or_404(User, id=client_id, role='client')
    assignment_id = str(request.data.get('assignment_id') or '').strip()
    assignment = None
    if assignment_id:
        if not assignment_id.isdigit():
            return Response(
                {'assignment_id': ['Choose a valid assignment.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        assignment = get_object_or_404(
            ClientProduct.objects.select_related('product', 'variant'),
            id=int(assignment_id),
            client=client,
            is_active=True,
        )
        removed_product_name = assignment.assignment_display_name
        assignment.is_active = False
        assignment.save(update_fields=['is_active'])
        removed_count = 1
    else:
        removed_product_name = 'Current product'
        removed_count = ClientProduct.objects.filter(
            client=client,
            is_active=True,
        ).update(is_active=False)

    if removed_count:
        Notification.objects.create(
            user=client,
            title='Product Assignment Removed',
            message=f'{removed_product_name} assignment has been removed.',
            notification_type='maintenance',
            redirect_url=build_client_dashboard_url(),
        )

    return Response(
        {
            'message': (
                f'{removed_product_name} removed from {client.username}.'
                if removed_count
                else 'No active assignment found.'
            ),
            'removed': removed_count > 0,
        }
    )


@api_view(['PUT', 'PATCH'])
def update_admin_client_api(request, client_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    client = get_object_or_404(User, id=client_id, role='client')
    allowed_fields = {
        'username',
        'email',
        'phone',
        'address',
        'location',
        'spare_alert_lead_days',
    }
    payload = {
        field: request.data.get(field)
        for field in allowed_fields
        if field in request.data
    }
    if not payload:
        return Response(
            {'detail': 'No editable client fields were provided.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not str(payload.get('username', client.username) or '').strip():
        return Response(
            {'username': ['Username is required.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if 'phone' in payload and not str(payload.get('phone') or '').strip():
        return Response(
            {'phone': ['Phone number is required.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if 'address' in payload and not str(payload.get('address') or '').strip():
        return Response(
            {'address': ['Address is required.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    email = str(payload.get('email') or '').strip()
    if email and User.objects.exclude(id=client.id).filter(email__iexact=email).exists():
        return Response(
            {'email': ['Email is already in use.']},
            status=status.HTTP_400_BAD_REQUEST,
        )

    old_values = {field: getattr(client, field, None) for field in TRACKED_PROFILE_FIELDS}
    serializer = UserSerializer(client, data=payload, partial=True)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    serializer.save()
    new_values = {field: getattr(client, field, None) for field in TRACKED_PROFILE_FIELDS}
    record_profile_history(
        user=client,
        changed_by=request.user,
        old_values=old_values,
        new_values=new_values,
    )
    return Response(AdminClientSerializer(client).data)


@api_view(['POST'])
def toggle_client_status_api(request, client_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    client = get_object_or_404(User, id=client_id, role='client')
    client.is_active = not client.is_active
    client.save(update_fields=['is_active'])

    return Response(
        {
            'id': client.id,
            'username': client.username,
            'is_active': client.is_active,
        }
    )


@api_view(['GET'])
def admin_reports_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    now = timezone.now()
    thirty_days_ago = now - timedelta(days=30)
    ninety_days_ago = now - timedelta(days=90)

    total_clients = User.objects.filter(role='client').count()
    active_clients = User.objects.filter(role='client', is_active=True).count()
    pending_clients = User.objects.filter(role='client', is_approved=False).count()
    assigned_clients = User.objects.filter(role='client', is_approved=True).count()
    total_products = Product.objects.count()
    total_assignments = ClientProduct.objects.filter(is_active=True).count()

    assigned_percentage = round((assigned_clients / total_clients * 100) if total_clients else 0)
    pending_percentage = round((pending_clients / total_clients * 100) if total_clients else 0)
    assignment_rate = round((total_assignments / total_clients * 100) if total_clients else 0)

    recent_registrations = User.objects.filter(
        role='client',
        created_at__gte=thirty_days_ago,
    ).count()

    parts_sales_queryset = SpareHistory.objects.filter(action='accepted')
    parts_sales_total = parts_sales_queryset.count()
    parts_sales_last_30_days = parts_sales_queryset.filter(
        created_at__gte=thirty_days_ago,
    ).count()
    parts_sales_last_90_days = parts_sales_queryset.filter(
        created_at__gte=ninety_days_ago,
    ).count()
    parts_denied_total = SpareHistory.objects.filter(action='denied').count()
    parts_decisions_total = parts_sales_total + parts_denied_total
    parts_acceptance_rate = round(
        (parts_sales_total / parts_decisions_total * 100)
        if parts_decisions_total
        else 0
    )
    top_parts_sales = list(
        parts_sales_queryset
        .values('spare__name', 'client_product__product__name')
        .annotate(total_sold=Count('id'))
        .order_by('-total_sold', 'spare__name')[:5]
    )

    spare_alerts = collect_spare_alerts_for_user(request.user)
    due_soon_count = len(
        [alert for alert in spare_alerts if alert['status'] in ['due_today', 'due_soon']]
    )
    overdue_count = len([alert for alert in spare_alerts if alert['status'] == 'overdue'])

    # Detailed Assignment Report filters matching Web Admin (/app/reports/)
    q = str(request.query_params.get('q') or '').strip()
    status_filter = str(request.query_params.get('status') or 'active').strip().lower()
    product_id_raw = str(request.query_params.get('product_id') or '').strip()
    start_date_raw = str(request.query_params.get('start_date') or '').strip()
    end_date_raw = str(request.query_params.get('end_date') or '').strip()

    assignments_qs = ClientProduct.objects.select_related('client', 'product', 'variant').prefetch_related(
        'product__spares',
        'warranty_items',
    )
    if status_filter == 'active':
        assignments_qs = assignments_qs.filter(is_active=True)
    elif status_filter == 'inactive':
        assignments_qs = assignments_qs.filter(is_active=False)

    if product_id_raw.isdigit():
        assignments_qs = assignments_qs.filter(product_id=int(product_id_raw))
    if q:
        assignments_qs = assignments_qs.filter(
            Q(client__username__icontains=q)
            | Q(client__phone__icontains=q)
            | Q(product__name__icontains=q)
            | Q(installation_label__icontains=q)
            | Q(installation_address__icontains=q)
            | Q(variant__name__icontains=q)
        )
    start_date = parse_date(start_date_raw) if start_date_raw else None
    end_date = parse_date(end_date_raw) if end_date_raw else None
    if start_date:
        assignments_qs = assignments_qs.filter(assigned_date__date__gte=start_date)
    if end_date:
        assignments_qs = assignments_qs.filter(assigned_date__date__lte=end_date)

    assignment_rows = list(assignments_qs.order_by('-assigned_date', '-id')[:200])
    warranty_active_count = sum(1 for row in assignment_rows if row.is_warranty_active)
    serialized_assignments = [
        {
            'client_product_id': row.id,
            'client_id': row.client_id,
            'client_name': row.client.username,
            'client_phone': row.client.phone or '',
            'product_id': row.product_id,
            'product_name': row.product.name,
            'product_image': (
                row.variant.image.url
                if row.variant_id and row.variant.image
                else (row.product.primary_image.url if row.product.primary_image else '')
            ),
            'variant_name': row.variant.name if row.variant_id else '',
            'installation_label': row.installation_label or 'Home',
            'installation_address': row.installation_address or '',
            'assigned_date': row.assigned_date,
            'is_active': row.is_active,
            'has_warranty': row.has_warranty,
            'is_warranty_active': row.is_warranty_active,
            'warranty_end_date': row.warranty_end_date,
            'warranty_status_label': row.warranty_status_label,
            'spares_count': row.product.spares.count(),
        }
        for row in assignment_rows
    ]

    parts_sales_items = list(
        parts_sales_queryset
        .values('spare__name', 'client_product__product__name')
        .annotate(total_sold=Count('id'))
        .order_by('-total_sold', 'spare__name')[:25]
    )
    products_filter = list(Product.objects.order_by('name').values('id', 'name'))

    return Response(
        {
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
            'maintenance_due_soon': due_soon_count,
            'maintenance_overdue': overdue_count,
            'parts_sales_total': parts_sales_total,
            'parts_sales_last_30_days': parts_sales_last_30_days,
            'parts_sales_last_90_days': parts_sales_last_90_days,
            'parts_denied_total': parts_denied_total,
            'parts_acceptance_rate': parts_acceptance_rate,
            'top_parts_sales': top_parts_sales,
            'parts_sales_items': parts_sales_items,
            'products_filter': products_filter,
            'filtered_summary': {
                'total': len(serialized_assignments),
                'active': sum(1 for item in serialized_assignments if item['is_active']),
                'inactive': sum(1 for item in serialized_assignments if not item['is_active']),
                'warranty_active': warranty_active_count,
            },
            'assignments': serialized_assignments,
        }
    )


@api_view(['GET'])
def admin_service_reports_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    today = timezone.localdate()
    month_start = today.replace(day=1)
    preset = str(request.query_params.get('preset') or 'this_month').strip()
    start_raw = str(request.query_params.get('start_date') or '').strip()
    end_raw = str(request.query_params.get('end_date') or '').strip()
    tech_filter = str(request.query_params.get('technician_id') or '').strip()
    status_filter = str(request.query_params.get('status') or 'all').strip().lower()
    payment_filter = str(request.query_params.get('payment_status') or 'all').strip().lower()
    q = str(request.query_params.get('q') or '').strip()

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
        start_date = parse_date(start_raw) if start_raw else None
        end_date = parse_date(end_raw) if end_raw else None

    if start_date and end_date and start_date > end_date:
        start_date, end_date = end_date, start_date

    month_qs = ServiceRecord.objects.filter(scheduled_date__gte=month_start, scheduled_date__lte=today)
    month_total = month_qs.count()
    month_completed = month_qs.filter(status='completed').count()
    month_revenue = month_qs.filter(payment_status='paid').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    month_due = month_qs.filter(payment_status='pending').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    services_qs = ServiceRecord.objects.select_related('client', 'client_product__product', 'technician')
    if start_date:
        services_qs = services_qs.filter(scheduled_date__gte=start_date)
    if end_date:
        services_qs = services_qs.filter(scheduled_date__lte=end_date)
    if tech_filter == 'unassigned':
        services_qs = services_qs.filter(technician__isnull=True)
    elif tech_filter.isdigit():
        services_qs = services_qs.filter(technician_id=int(tech_filter))
    if status_filter and status_filter != 'all':
        services_qs = services_qs.filter(status=status_filter)
    if payment_filter and payment_filter != 'all':
        services_qs = services_qs.filter(payment_status=payment_filter)
    if q:
        services_qs = services_qs.filter(
            Q(client__username__icontains=q)
            | Q(client__phone__icontains=q)
            | Q(machine_name__icontains=q)
            | Q(service_type__icontains=q)
            | Q(technician__name__icontains=q)
        )

    services_list = list(services_qs.order_by('-scheduled_date', '-created_at'))
    total_jobs = len(services_list)
    completed_jobs = sum(1 for item in services_list if item.status == 'completed')
    pending_jobs = sum(1 for item in services_list if item.status == 'pending')
    in_progress_jobs = sum(1 for item in services_list if item.status == 'in_progress')
    cancelled_jobs = sum(1 for item in services_list if item.status == 'cancelled')
    total_revenue = sum((item.amount for item in services_list), Decimal('0.00'))
    paid_revenue = sum((item.amount for item in services_list if item.payment_status == 'paid'), Decimal('0.00'))
    due_amount = sum((item.amount for item in services_list if item.payment_status == 'pending'), Decimal('0.00'))
    completion_rate = round((completed_jobs / total_jobs * 100) if total_jobs else 0)

    tech_map = {}
    for tech in Technician.objects.all().order_by('name'):
        tech_map[tech.id] = {
            'id': tech.id,
            'name': tech.name,
            'phone': tech.phone or '',
            'skills': tech.skills or '',
            'is_active': tech.is_active,
            'total_jobs': 0,
            'completed_jobs': 0,
            'pending_jobs': 0,
            'in_progress_jobs': 0,
            'cancelled_jobs': 0,
            'total_revenue': Decimal('0.00'),
            'paid_revenue': Decimal('0.00'),
            'due_amount': Decimal('0.00'),
        }

    unassigned_bucket = {
        'id': None,
        'name': 'Unassigned',
        'phone': '',
        'skills': '',
        'is_active': True,
        'total_jobs': 0,
        'completed_jobs': 0,
        'pending_jobs': 0,
        'in_progress_jobs': 0,
        'cancelled_jobs': 0,
        'total_revenue': Decimal('0.00'),
        'paid_revenue': Decimal('0.00'),
        'due_amount': Decimal('0.00'),
    }

    service_type_map = {}
    for record in services_list:
        bucket = tech_map.get(record.technician_id) if record.technician_id else unassigned_bucket
        if bucket is None:
            bucket = {
                'id': record.technician_id,
                'name': record.technician.name if record.technician else 'Technician',
                'phone': record.technician.phone if record.technician else '',
                'skills': record.technician.skills if record.technician else '',
                'is_active': False,
                'total_jobs': 0,
                'completed_jobs': 0,
                'pending_jobs': 0,
                'in_progress_jobs': 0,
                'cancelled_jobs': 0,
                'total_revenue': Decimal('0.00'),
                'paid_revenue': Decimal('0.00'),
                'due_amount': Decimal('0.00'),
            }
            tech_map[record.technician_id] = bucket
        bucket['total_jobs'] += 1
        if record.status == 'completed':
            bucket['completed_jobs'] += 1
        elif record.status == 'pending':
            bucket['pending_jobs'] += 1
        elif record.status == 'in_progress':
            bucket['in_progress_jobs'] += 1
        elif record.status == 'cancelled':
            bucket['cancelled_jobs'] += 1
        bucket['total_revenue'] += record.amount
        if record.payment_status == 'paid':
            bucket['paid_revenue'] += record.amount
        elif record.payment_status == 'pending':
            bucket['due_amount'] += record.amount

        type_label = record.service_types_display or record.service_type or 'Service'
        t_entry = service_type_map.setdefault(type_label, {'name': type_label, 'count': 0, 'revenue': Decimal('0.00')})
        t_entry['count'] += 1
        if record.payment_status == 'paid':
            t_entry['revenue'] += record.amount

    technician_metrics = []
    for entry in list(tech_map.values()) + ([unassigned_bucket] if unassigned_bucket['total_jobs'] > 0 else []):
        t_total = entry['total_jobs']
        technician_metrics.append({
            **entry,
            'total_revenue': float(entry['total_revenue']),
            'paid_revenue': float(entry['paid_revenue']),
            'due_amount': float(entry['due_amount']),
            'completion_rate': round((entry['completed_jobs'] / t_total * 100) if t_total else 0),
        })
    technician_metrics.sort(key=lambda x: (-x['total_jobs'], x['name']))

    service_type_breakdown = sorted(
        [
            {'name': item['name'], 'count': item['count'], 'revenue': float(item['revenue'])}
            for item in service_type_map.values()
        ],
        key=lambda x: (-x['count'], x['name']),
    )

    return Response({
        'overview': {
            'total_jobs': total_jobs,
            'completed_jobs': completed_jobs,
            'pending_jobs': pending_jobs,
            'in_progress_jobs': in_progress_jobs,
            'cancelled_jobs': cancelled_jobs,
            'total_revenue': float(total_revenue),
            'paid_revenue': float(paid_revenue),
            'due_amount': float(due_amount),
            'completion_rate': completion_rate,
            'preset': preset,
            'start_date': start_date.isoformat() if start_date else None,
            'end_date': end_date.isoformat() if end_date else None,
        },
        'monthly_summary': {
            'total_jobs': month_total,
            'completed_jobs': month_completed,
            'paid_revenue': float(month_revenue),
            'due_amount': float(month_due),
        },
        'technician_metrics': technician_metrics,
        'service_type_breakdown': service_type_breakdown,
        'records': ServiceRecordSerializer(services_list[:150], many=True).data,
    })


@api_view(['POST'])
def admin_reset_client_password_api(request, client_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    client = get_object_or_404(User, id=client_id, role='client')
    new_password = str(request.data.get('new_password') or '')
    confirm_password = str(request.data.get('confirm_password') or '')
    if not new_password:
        return Response({'new_password': ['New password is required.']}, status=status.HTTP_400_BAD_REQUEST)
    if confirm_password and new_password != confirm_password:
        return Response({'confirm_password': ['Passwords do not match.']}, status=status.HTTP_400_BAD_REQUEST)
    if len(new_password) < 8:
        return Response({'new_password': ['Password must be at least 8 characters.']}, status=status.HTTP_400_BAD_REQUEST)

    client.set_password(new_password)
    client.save()
    return Response({'message': f'Password reset successfully for {client.username}.'})


def _serialize_gallery_photo(photo):
    return {
        'id': photo.id,
        'title': photo.title,
        'image': photo.image.url if photo.image else None,
        'image_url': photo.image_url,
        'created_at': photo.created_at,
    }


@api_view(['GET', 'POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def admin_gallery_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    if request.method == 'GET':
        photos = GalleryPhoto.objects.all()
        return Response([_serialize_gallery_photo(photo) for photo in photos])

    title = str(request.data.get('title') or '').strip()
    if not title:
        return Response({'title': ['Photo title is required.']}, status=status.HTTP_400_BAD_REQUEST)
    image = request.FILES.get('image')
    if not image:
        return Response({'image': ['Select an image file to upload.']}, status=status.HTTP_400_BAD_REQUEST)
    form = GalleryPhotoForm({'title': title}, {'image': image})
    if not form.is_valid():
        return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)
    photo = form.save()
    return Response(_serialize_gallery_photo(photo), status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'PUT', 'DELETE'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def admin_gallery_detail_api(request, photo_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    photo = get_object_or_404(GalleryPhoto, id=photo_id)
    if request.method == 'DELETE':
        photo.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    title = str(request.data.get('title', photo.title) or '').strip()
    if not title:
        return Response({'title': ['Photo title is required.']}, status=status.HTTP_400_BAD_REQUEST)
    files = {'image': request.FILES['image']} if 'image' in request.FILES else None
    form = GalleryPhotoForm({'title': title}, files, instance=photo)
    if not form.is_valid():
        return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)
    updated = form.save()
    return Response(_serialize_gallery_photo(updated))


def _serialize_website_product(item):
    from django.templatetags.static import static

    resolved_url = (
        item.image.url
        if item.image
        else static(item.bundled_image or 'website/img/logo.png')
    )
    return {
        'id': item.id,
        'title': item.title,
        'description': item.description,
        'image': item.image.url if item.image else None,
        'image_url': resolved_url,
        'position': item.position,
        'is_published': item.is_published,
        'is_homepage_featured': item.is_homepage_featured,
    }


@api_view(['GET', 'POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def admin_website_products_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    if request.method == 'GET':
        items = WebsiteProduct.objects.all()
        return Response([_serialize_website_product(item) for item in items])

    title = str(request.data.get('title') or '').strip()
    description = str(request.data.get('description') or '').strip()
    raw_pos = str(request.data.get('position') or '0').strip()
    try:
        position = max(0, int(raw_pos))
    except ValueError:
        position = 0
    is_published = _is_truthy(request.data.get('is_published', True))
    is_featured = _is_truthy(request.data.get('is_homepage_featured', False))

    form = WebsiteProductForm(
        {
            'title': title,
            'description': description,
            'position': position,
            'is_published': is_published,
        },
        request.FILES if 'image' in request.FILES else None,
    )
    if not form.is_valid():
        return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)
    item = form.save()
    if is_featured and item.is_published:
        with transaction.atomic():
            WebsiteProduct.objects.filter(is_homepage_featured=True).exclude(pk=item.pk).update(is_homepage_featured=False)
            WebsiteProduct.objects.filter(pk=item.pk).update(is_homepage_featured=True)
            item.refresh_from_db()
    return Response(_serialize_website_product(item), status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'PUT', 'DELETE'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def admin_website_product_detail_api(request, product_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    item = get_object_or_404(WebsiteProduct, id=product_id)
    if request.method == 'DELETE':
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    action = str(request.data.get('action') or '').strip().lower()
    if action == 'feature':
        with transaction.atomic():
            WebsiteProduct.objects.filter(is_homepage_featured=True).exclude(pk=item.pk).update(is_homepage_featured=False)
            if not WebsiteProduct.objects.filter(pk=item.pk, is_published=True).update(is_homepage_featured=True):
                transaction.set_rollback(True)
                return Response({'detail': 'Publish the product before featuring it on homepage.'}, status=status.HTTP_400_BAD_REQUEST)
        item.refresh_from_db()
        return Response(_serialize_website_product(item))

    title = str(request.data.get('title', item.title) or '').strip()
    description = str(request.data.get('description', item.description) or '').strip()
    raw_pos = request.data.get('position', item.position)
    try:
        position = max(0, int(raw_pos))
    except (TypeError, ValueError):
        position = item.position
    is_published = _is_truthy(request.data.get('is_published', item.is_published))

    form = WebsiteProductForm(
        {
            'title': title,
            'description': description,
            'position': position,
            'is_published': is_published,
        },
        request.FILES if 'image' in request.FILES else None,
        instance=item,
    )
    if not form.is_valid():
        return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)
    updated = form.save()
    if 'is_homepage_featured' in request.data:
        want_featured = _is_truthy(request.data.get('is_homepage_featured'))
        if want_featured:
            if not updated.is_published:
                return Response({'detail': 'Publish the product before featuring it on homepage.'}, status=status.HTTP_400_BAD_REQUEST)
            with transaction.atomic():
                WebsiteProduct.objects.filter(is_homepage_featured=True).exclude(pk=updated.pk).update(is_homepage_featured=False)
                WebsiteProduct.objects.filter(pk=updated.pk).update(is_homepage_featured=True)
        else:
            WebsiteProduct.objects.filter(pk=updated.pk).update(is_homepage_featured=False)
        updated.refresh_from_db()
    return Response(_serialize_website_product(updated))


def _serialize_app_release(request, release):
    return {
        'id': release.id,
        'app_type': release.app_type,
        'app_type_display': release.get_app_type_display(),
        'version_name': release.version_name,
        'version_code': release.version_code,
        'min_supported_version_code': release.min_supported_version_code,
        'file_size_bytes': release.file_size_bytes,
        'release_notes': release.release_notes,
        'is_active': release.is_active,
        'is_mandatory_update': release.is_mandatory_update,
        'download_url': request.build_absolute_uri(f"{reverse('android_app_download')}?type={release.app_type}"),
        'created_at': release.created_at,
    }


@api_view(['GET', 'POST'])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def admin_app_releases_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    if request.method == 'GET':
        releases = AppRelease.objects.all().order_by('-created_at')
        return Response([_serialize_app_release(request, release) for release in releases])

    app_type = str(request.data.get('app_type') or 'customer').strip()
    if app_type not in dict(AppRelease.APP_TYPE_CHOICES):
        return Response({'app_type': ['Select customer or admin app type.']}, status=status.HTTP_400_BAD_REQUEST)

    apk_file = request.FILES.get('apk_file')
    if not apk_file or Path(apk_file.name).suffix.lower() != '.apk':
        return Response({'apk_file': ['Select an APK file to upload.']}, status=status.HTTP_400_BAD_REQUEST)

    version_name = str(request.data.get('version_name') or '').strip()
    version_code_raw = str(request.data.get('version_code') or '').strip()
    if (not version_name or not version_code_raw):
        try:
            meta = read_apk_metadata(apk_file)
            version_name = version_name or str(meta.get('version_name') or '').strip()
            version_code_raw = version_code_raw or str(meta.get('version_code') or '').strip()
        except Exception:
            pass

    if not version_name or len(version_name) > 30 or not version_code_raw:
        return Response({'detail': 'Version name and version code are required.'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        version_code = int(version_code_raw)
        min_raw = str(request.data.get('min_supported_version_code') or '1').strip()
        min_code = int(min_raw) if min_raw else 1
        if not 1 <= min_code <= version_code <= 2147483647:
            raise ValueError
    except ValueError:
        return Response({'detail': 'Invalid version code or minimum supported code.'}, status=status.HTTP_400_BAD_REQUEST)

    release = AppRelease.objects.create(
        app_type=app_type,
        version_name=version_name,
        version_code=version_code,
        min_supported_version_code=min_code,
        apk_file=apk_file,
        release_notes=str(request.data.get('release_notes') or '').strip(),
        is_active=_is_truthy(request.data.get('is_active', True)),
        is_mandatory_update=_is_truthy(request.data.get('is_mandatory_update', False)),
    )
    return Response(_serialize_app_release(request, release), status=status.HTTP_201_CREATED)


@api_view(['POST'])
def admin_app_release_toggle_api(request, release_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied
    release = get_object_or_404(AppRelease, id=release_id)
    release.is_active = not release.is_active
    release.save(update_fields=['is_active', 'updated_at'])
    return Response(_serialize_app_release(request, release))


@api_view(['DELETE'])
def admin_app_release_delete_api(request, release_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied
    release = get_object_or_404(AppRelease, id=release_id)
    release.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET'])
def admin_whatsapp_status_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied
    support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    bridge_status = whatsapp_bridge_client.get_session_status()
    return Response({
        'bridge_status': bridge_status,
        'settings': {
            'whatsapp_messages_enabled': support_settings_obj.whatsapp_messages_enabled,
            'whatsapp_assignment_messages_enabled': support_settings_obj.whatsapp_assignment_messages_enabled,
            'whatsapp_spare_reminder_messages_enabled': support_settings_obj.whatsapp_spare_reminder_messages_enabled,
            'whatsapp_replacement_messages_enabled': support_settings_obj.whatsapp_replacement_messages_enabled,
            'whatsapp_reminder_lead_days': support_settings_obj.whatsapp_reminder_lead_days,
            'whatsapp_message_delay_seconds': support_settings_obj.whatsapp_message_delay_seconds,
            'whatsapp_message_delay_jitter_seconds': support_settings_obj.whatsapp_message_delay_jitter_seconds,
        },
        'recent_outbound': [
            {
                'id': item.id,
                'recipient_phone': item.recipient_phone,
                'recipient_id': item.recipient_id,
                'body': item.body,
                'sent_at': item.sent_at,
            }
            for item in WhatsAppOutboundMessage.objects.all()[:20]
        ],
    })


@api_view(['POST'])
def admin_whatsapp_action_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    action = str(request.data.get('action') or '').strip().lower()
    if action == 'restart':
        try:
            whatsapp_bridge_client.restart_session()
        except whatsapp_bridge_client.WhatsAppBridgeError as exc:
            return Response({'detail': format_whatsapp_error_reason(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({'message': 'WhatsApp bridge restarted.'})

    if action == 'logout':
        try:
            whatsapp_bridge_client.logout_session()
        except whatsapp_bridge_client.WhatsAppBridgeError as exc:
            return Response({'detail': format_whatsapp_error_reason(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({'message': 'WhatsApp session logged out.'})

    if action == 'send_test':
        phone = str(request.data.get('recipient_phone') or '').strip()
        message_text = str(request.data.get('message_text') or '').strip() or 'Pure H2O WhatsApp test message.'
        if not phone:
            return Response({'recipient_phone': ['Enter a recipient WhatsApp number.']}, status=status.HTTP_400_BAD_REQUEST)
        try:
            res = whatsapp_bridge_client.send_text_message(to=phone, message=message_text)
        except whatsapp_bridge_client.WhatsAppBridgeError as exc:
            return Response({'detail': format_whatsapp_error_reason(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({'message': f'Test message sent to {phone}.', 'result': res})

    if action == 'save_settings':
        support_settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
        for field in [
            'whatsapp_messages_enabled',
            'whatsapp_assignment_messages_enabled',
            'whatsapp_spare_reminder_messages_enabled',
            'whatsapp_replacement_messages_enabled',
        ]:
            if field in request.data:
                setattr(support_settings_obj, field, _is_truthy(request.data.get(field)))
        if 'whatsapp_reminder_lead_days' in request.data:
            try:
                days = int(request.data.get('whatsapp_reminder_lead_days'))
                support_settings_obj.whatsapp_reminder_lead_days = max(0, min(365, days))
            except (TypeError, ValueError):
                pass
        support_settings_obj.save()
        return Response({'message': 'WhatsApp settings saved.'})

    return Response({'detail': 'Unsupported WhatsApp action.'}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
def admin_whatsapp_chats_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied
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
    return Response({
        'conversations': sorted(chats.values(), key=lambda chat: chat.get('lastTimestamp') or '', reverse=True),
    })


@api_view(['GET', 'POST'])
def admin_whatsapp_chat_messages_api(request, chat_id):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied
    if request.method == 'POST':
        message_text = str(request.data.get('message') or '').strip()
        if not message_text:
            return Response({'message': ['Message cannot be empty.']}, status=status.HTTP_400_BAD_REQUEST)
        try:
            res = whatsapp_bridge_client.send_text_message(to=chat_id, message=message_text)
            return Response({'ok': True, 'result': res})
        except whatsapp_bridge_client.WhatsAppBridgeError as exc:
            return Response({'detail': format_whatsapp_error_reason(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    try:
        conversation = whatsapp_bridge_client.get_conversation_messages(chat_id)
    except whatsapp_bridge_client.WhatsAppBridgeError:
        conversation = {}
    phone = conversation.get('phone') or ''
    outbox = WhatsAppOutboundMessage.objects.filter(recipient_id=chat_id)
    if phone:
        outbox = WhatsAppOutboundMessage.objects.filter(Q(recipient_id=chat_id) | Q(recipient_phone=phone))
    live = {msg['id']: msg for msg in conversation.get('messages', [])}
    for item in outbox[:300]:
        message_id = item.bridge_message_id or f'outbox-{item.pk}'
        live.setdefault(message_id, {
            'id': message_id,
            'body': item.body,
            'fromMe': True,
            'timestamp': item.sent_at.isoformat(),
            'status': 'sent',
        })
    return Response({
        'phone': phone,
        'messages': sorted(live.values(), key=lambda msg: msg.get('timestamp') or ''),
    })


@api_view(['GET', 'PUT', 'PATCH'])
def admin_support_settings_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    settings_obj, _ = SupportSettings.objects.get_or_create(id=1)
    fields = ['company_name', 'support_phone', 'support_phone_optional', 'support_email', 'support_address']
    if request.method == 'GET':
        return Response({field: getattr(settings_obj, field, '') for field in fields})

    for field in fields:
        if field in request.data:
            setattr(settings_obj, field, str(request.data.get(field) or '').strip())
    settings_obj.save()
    return Response({
        'message': 'Support settings updated.',
        **{field: getattr(settings_obj, field, '') for field in fields},
    })


@api_view(['POST', 'DELETE'])
@permission_classes([permissions.IsAuthenticated])
def delete_my_account_api(request):
    user = request.user
    if getattr(user, 'role', None) == 'admin' or user.is_superuser:
        return Response(
            {'detail': 'Administrator accounts cannot be deleted from the mobile app.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if user.logo:
        try:
            user.logo.delete(save=False)
        except Exception:
            pass
    Token.objects.filter(user=user).delete()
    user.delete()
    return Response(
        {'message': 'Your account and associated personal data have been permanently deleted.'},
        status=status.HTTP_200_OK,
    )
