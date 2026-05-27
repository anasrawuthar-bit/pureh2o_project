from datetime import timedelta
from rest_framework import status, permissions
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.authtoken.models import Token
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from .models import SupportCallLog, User
from .serializers import (
    UserSerializer,
    LoginSerializer,
    RegisterSerializer,
    AdminClientSerializer,
)
from .profile_history import TRACKED_PROFILE_FIELDS, record_profile_history
from .support_utils import get_support_contact_data
from .whatsapp_messages import (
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
from products.models import ClientProduct, ClientProductWarrantyItem, Product, SpareHistory

ADMIN_SPARE_DAYS_OPTIONS = [5, 10, 15, 20, 30, 45, 60, 90]
ADMIN_SPARE_ALERT_LIMIT = 10


def _create_default_warranty_items(assignment, warranty_payload):
    if not warranty_payload or not warranty_payload.get('warranty_start_date'):
        return []
    components = list(assignment.product.warranty_components.all())
    if components:
        return [
            ClientProductWarrantyItem.objects.create(
                client_product=assignment,
                source_component=component,
                name=component.name,
                warranty_start_date=warranty_payload['warranty_start_date'],
                warranty_period_value=component.warranty_period_value,
                warranty_period_unit=component.warranty_period_unit,
                coverage_source='included',
            )
            for component in components
            if component.include_by_default
        ]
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
        _create_default_warranty_items(assignment, warranty_payload)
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
        _create_default_warranty_items(assignment, warranty_payload)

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
            'assignment': {
                'client_product_id': assignment.id,
                'product_id': product.id,
                'product_name': product.name,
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
        }
    )
