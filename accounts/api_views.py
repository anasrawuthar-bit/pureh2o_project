from datetime import timedelta
from rest_framework import status, permissions
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.authtoken.models import Token
from django.db.models import Count
from django.shortcuts import get_object_or_404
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
from notifications.models import Notification
from notifications.redirects import (
    build_client_dashboard_url,
    build_client_product_detail_url,
    build_pending_approvals_url,
)
from notifications.services import collect_spare_alerts_for_user, sync_spare_notifications_for_user
from notifications.whatsapp import create_assignment_whatsapp_notification
from products.assignment_utils import parse_assignment_datetime, parse_warranty_payload
from products.models import ClientProduct, Product, SpareHistory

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
        total_clients = User.objects.filter(role='client').count()
        pending_clients = User.objects.filter(role='client', is_approved=False).count()
        assigned_clients = User.objects.filter(role='client', is_approved=True).count()
        total_products = Product.objects.count()
        spare_alerts = collect_spare_alerts_for_user(user)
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
        })
    else:
        client_products = ClientProduct.objects.filter(client=user, is_active=True)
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


@api_view(['GET'])
def admin_clients_api(request):
    denied = _deny_if_not_admin(request)
    if denied:
        return denied

    clients = User.objects.filter(role='client').order_by('-created_at')
    serializer = AdminClientSerializer(clients, many=True)
    return Response(serializer.data)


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
    product = get_object_or_404(Product, id=product_id)

    assignment = ClientProduct.objects.filter(
        client=client,
        product=product,
        is_active=True,
    ).first()
    created_new_assignment = False
    if assignment is None:
        assignment = ClientProduct.objects.create(
            client=client,
            product=product,
            assigned_date=assignment_datetime,
            **warranty_payload,
        )
        created_new_assignment = True

    if not client.is_approved:
        client.is_approved = True
        client.save(update_fields=['is_approved'])

    if created_new_assignment:
        create_assignment_whatsapp_notification(
            assignment,
            redirect_url=build_client_product_detail_url(assignment.id),
        )

    return Response(
        {
            'message': (
                f'{product.name} assigned to {client.username}.'
                if created_new_assignment
                else f'{product.name} is already assigned to {client.username}.'
            ),
            'assignment': {
                'client_product_id': assignment.id,
                'product_id': product.id,
                'product_name': product.name,
                'assigned_date': assignment.assigned_date,
                'has_warranty': assignment.has_warranty,
                'warranty_start_date': assignment.warranty_start_date,
                'warranty_period_value': assignment.warranty_period_value,
                'warranty_period_unit': assignment.warranty_period_unit,
                'warranty_end_date': assignment.warranty_end_date,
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
    removed_count = ClientProduct.objects.filter(client=client, is_active=True).update(
        is_active=False
    )

    if removed_count:
        Notification.objects.create(
            user=client,
            title='Assignment Updated',
            message='Your current product assignment has been removed.',
            notification_type='maintenance',
            redirect_url=build_client_dashboard_url(),
        )

    return Response(
        {
            'message': 'Assignment removed.' if removed_count else 'No active assignment found.',
            'removed': removed_count > 0,
        }
    )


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
