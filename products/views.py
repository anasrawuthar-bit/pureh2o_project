import json
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone

from accounts.models import User
from notifications.models import Notification
from notifications.redirects import (
    build_admin_edit_client_url,
    build_client_dashboard_url,
    build_client_product_detail_url,
)

from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .models import ClientProduct, ClientSpareSchedule, Product, Spare, SpareHistory
from .serializers import (
    ClientProductSerializer,
    ClientSpareScheduleSerializer,
    ProductSerializer,
    SpareHistorySerializer,
)
from .spare_utils import resolve_spare_schedule


def _parse_spares_from_post(request):
    spare_names = request.POST.getlist('spare_name')
    spare_durations = request.POST.getlist('spare_duration')
    spare_days = request.POST.getlist('spare_days')
    parsed_spares = []

    for idx, spare_name in enumerate(spare_names):
        name = (spare_name or '').strip()
        if not name:
            continue

        duration_label = (
            spare_durations[idx].strip()
            if idx < len(spare_durations) and spare_durations[idx]
            else 'Custom'
        )
        duration_days_raw = spare_days[idx] if idx < len(spare_days) else ''
        try:
            duration_days = int(duration_days_raw)
        except (TypeError, ValueError):
            duration_days = 0

        if duration_days <= 0:
            raise ValidationError({'spare_days': ['Duration days must be greater than 0.']})

        parsed_spares.append(
            {
                'name': name,
                'duration': duration_label,
                'duration_days': duration_days,
            }
        )

    return parsed_spares


def _add_validation_messages(request, exc):
    detail = getattr(exc, 'detail', exc)
    if isinstance(detail, dict):
        for value in detail.values():
            if isinstance(value, (list, tuple)):
                for item in value:
                    messages.error(request, str(item))
            else:
                messages.error(request, str(value))
    elif isinstance(detail, (list, tuple)):
        for item in detail:
            messages.error(request, str(item))
    else:
        messages.error(request, str(detail))


def _client_profile_requires_setup(user):
    if getattr(user, 'role', None) != 'client':
        return False
    return not bool((user.phone or '').strip() and (user.address or '').strip())


def _get_web_client_product_or_404(user, client_product_id):
    queryset = (
        ClientProduct.objects.select_related('client', 'product')
        .prefetch_related('product__spares', 'spare_schedules')
    )
    if getattr(user, 'role', None) == 'admin':
        return get_object_or_404(queryset, id=client_product_id)
    return get_object_or_404(queryset, id=client_product_id, client=user)


def _redirect_after_web_spare_action(request, client_product):
    next_url = request.POST.get('next', '').strip()
    if next_url:
        return redirect(next_url)
    if getattr(request.user, 'role', None) == 'admin':
        return redirect('edit_client', client_id=client_product.client_id)
    return redirect('product_detail', product_id=client_product.id)


# --- API ViewSets for Flutter ---
class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all().prefetch_related('spares').order_by('-created_at')
    serializer_class = ProductSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def _is_admin(self, request):
        return request.user.is_authenticated and getattr(request.user, 'role', None) == 'admin'

    def _build_payload(self, request, partial=False):
        payload = {}

        for field in ['name', 'description']:
            if field in request.data:
                payload[field] = request.data.get(field)

        if 'image' in request.FILES:
            payload['image'] = request.FILES['image']

        spares = request.data.get('spares')
        if isinstance(spares, list):
            payload['spares'] = spares
        else:
            raw = request.data.get('spares_json')
            if raw not in [None, '']:
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise ValidationError({'spares_json': ['Invalid JSON format.']}) from exc

                if not isinstance(parsed, list):
                    raise ValidationError({'spares_json': ['Expected a JSON array of spares.']})
                payload['spares'] = parsed

        if not partial and 'spares' not in payload:
            payload['spares'] = []

        return payload

    def create(self, request, *args, **kwargs):
        if not self._is_admin(request):
            return Response(
                {'detail': 'Only admin users can create products.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        payload = self._build_payload(request, partial=False)
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def update(self, request, *args, **kwargs):
        if not self._is_admin(request):
            return Response(
                {'detail': 'Only admin users can update products.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        payload = self._build_payload(request, partial=partial)
        serializer = self.get_serializer(instance, data=payload, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)

    def partial_update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if not self._is_admin(request):
            return Response(
                {'detail': 'Only admin users can delete products.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        return super().destroy(request, *args, **kwargs)

class ClientProductViewSet(viewsets.ModelViewSet):
    serializer_class = ClientProductSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = (
            ClientProduct.objects.select_related('client', 'product')
            .prefetch_related('product__spares', 'spare_schedules')
            .order_by('-assigned_date')
        )
        if self.request.user.role == 'admin':
            return queryset
        return queryset.filter(client=self.request.user, is_active=True)

    def _can_access(self, request, client_product):
        if getattr(request.user, 'role', None) == 'admin':
            return True
        return client_product.client_id == request.user.id

    def _deny_if_not_admin(self, request):
        if getattr(request.user, 'role', None) == 'admin':
            return None
        return Response(
            {'detail': 'Only admin users can perform this action.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    def create(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        return super().destroy(request, *args, **kwargs)

    def _spare_payload(self, client_product, spare, schedule=None):
        due_soon_days = getattr(self.request.user, 'spare_alert_lead_days', 30)
        state = resolve_spare_schedule(client_product, spare, schedule=schedule)
        days_left = state['days_left']
        history = SpareHistory.objects.filter(
            client_product=client_product,
            spare=spare,
        )[:10]
        return {
            'spare_id': spare.id,
            'spare_name': spare.name,
            'duration': state['duration_label'],
            'duration_days': state['cycle_days'],
            'next_change': state['due_date'],
            'days_left': max(0, days_left),
            'actual_days_left': days_left,
            'needs_change': days_left <= 0,
            'due_soon': days_left <= due_soon_days and days_left > 0,
            'progress_percent': state['progress_percent'],
            'client_response': state['client_response'],
            'response_note': state['response_note'],
            'responded_at': state['responded_at'],
            'history': SpareHistorySerializer(history, many=True).data,
        }

    @action(detail=True, methods=['get'])
    def maintenance_info(self, request, pk=None):
        client_product = self.get_object()
        if not self._can_access(request, client_product):
            return Response(
                {'detail': 'You do not have access to this assignment.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        product = client_product.product
        schedule_map = {item.spare_id: item for item in client_product.spare_schedules.all()}
        spare_info = []

        for spare in product.spares.all():
            spare_info.append(
                self._spare_payload(
                    client_product,
                    spare,
                    schedule=schedule_map.get(spare.id),
                )
            )

        return Response(
            {
                'product': ProductSerializer(product).data,
                'assigned_date': client_product.assigned_date,
                'spare_info': spare_info,
            }
        )

    @action(
        detail=True,
        methods=['patch'],
        url_path=r'spares/(?P<spare_id>[^/.]+)/schedule',
    )
    def update_spare_schedule(self, request, pk=None, spare_id=None):
        if getattr(request.user, 'role', None) != 'admin':
            return Response(
                {'detail': 'Only admin users can customize spare schedules.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        client_product = self.get_object()
        if not self._can_access(request, client_product):
            return Response(
                {'detail': 'You do not have access to this assignment.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        spare = get_object_or_404(client_product.product.spares.all(), id=spare_id)
        schedule, _ = ClientSpareSchedule.objects.get_or_create(
            client_product=client_product,
            spare=spare,
        )

        previous_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
        duration_days_raw = request.data.get('duration_days', None)
        duration_label = request.data.get('duration_label', None)
        next_due_date_raw = request.data.get('next_due_date', None)
        note = (request.data.get('note') or '').strip()

        changed = False
        if duration_days_raw is not None:
            changed = True
            if duration_days_raw in ['', None]:
                schedule.custom_duration_days = None
            else:
                try:
                    parsed_duration_days = int(duration_days_raw)
                except (TypeError, ValueError):
                    return Response(
                        {'duration_days': ['Enter a valid positive integer.']},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if parsed_duration_days <= 0:
                    return Response(
                        {'duration_days': ['Duration days must be greater than 0.']},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                schedule.custom_duration_days = parsed_duration_days

        if duration_label is not None:
            changed = True
            schedule.custom_duration_label = duration_label.strip()

        if next_due_date_raw is not None:
            changed = True
            if next_due_date_raw in ['', None]:
                schedule.next_due_date = None
            else:
                try:
                    schedule.next_due_date = datetime.strptime(
                        str(next_due_date_raw),
                        '%Y-%m-%d',
                    ).date()
                except ValueError:
                    return Response(
                        {'next_due_date': ['Expected format YYYY-MM-DD.']},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        if not changed:
            return Response(
                {'detail': 'Provide at least one field to update.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        schedule.client_response = 'pending'
        schedule.response_note = ''
        schedule.responded_at = None
        schedule.save()

        new_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
        SpareHistory.objects.create(
            client_product=client_product,
            spare=spare,
            actor=request.user,
            action='schedule_updated',
            previous_due_date=previous_state['due_date'],
            new_due_date=new_state['due_date'],
            previous_duration_days=previous_state['cycle_days'],
            new_duration_days=new_state['cycle_days'],
            note=note,
        )

        return Response(
            {
                'message': 'Spare schedule updated.',
                'schedule': ClientSpareScheduleSerializer(schedule).data,
                'spare': self._spare_payload(client_product, spare, schedule=schedule),
            }
        )

    @action(
        detail=True,
        methods=['post'],
        url_path=r'spares/(?P<spare_id>[^/.]+)/respond',
    )
    def respond_spare(self, request, pk=None, spare_id=None):
        client_product = self.get_object()
        if not self._can_access(request, client_product):
            return Response(
                {'detail': 'You do not have access to this assignment.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        spare = get_object_or_404(client_product.product.spares.all(), id=spare_id)
        response_action = (request.data.get('action') or '').strip().lower()
        note = (request.data.get('note') or '').strip()
        is_admin_actor = getattr(request.user, 'role', None) == 'admin'
        if response_action not in {'accept', 'deny', 'pending'}:
            return Response(
                {'action': ['Use one of: accept, deny, pending.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if response_action == 'deny' and not is_admin_actor:
            return Response(
                {'action': ['Deny is disabled for clients.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if response_action == 'accept' and not note:
            return Response(
                {'note': ['Technician or company name is required when marking replaced.']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        schedule, _ = ClientSpareSchedule.objects.get_or_create(
            client_product=client_product,
            spare=spare,
        )
        current_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
        previous_due_date = current_state['due_date']
        previous_duration_days = current_state['cycle_days']
        message = ''

        with transaction.atomic():
            if response_action == 'accept':
                if is_admin_actor:
                    cycle_days = current_state['cycle_days']
                    schedule.next_due_date = timezone.now().date() + timedelta(days=cycle_days)
                    schedule.client_response = 'pending'
                    schedule.response_note = ''
                    schedule.responded_at = None
                    history_action = 'accepted'
                    message = 'Replacement approved. Next due date moved forward.'
                else:
                    schedule.client_response = 'accepted'
                    schedule.response_note = note
                    schedule.responded_at = timezone.now()
                    history_action = 'pending'
                    message = 'Replacement request submitted. Awaiting admin approval.'
            elif response_action == 'deny':
                schedule.client_response = 'denied'
                schedule.response_note = note
                schedule.responded_at = timezone.now()
                history_action = 'denied'
                message = 'Replacement denied. This stays visible until resolved.'
            else:
                schedule.client_response = 'pending'
                schedule.response_note = ''
                schedule.responded_at = None
                history_action = 'pending'
                message = 'Response reset to pending.'

            schedule.save()

            updated_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
            SpareHistory.objects.create(
                client_product=client_product,
                spare=spare,
                actor=request.user,
                action=history_action,
                previous_due_date=previous_due_date,
                new_due_date=updated_state['due_date'],
                previous_duration_days=previous_duration_days,
                new_duration_days=updated_state['cycle_days'],
                note=note,
            )

        if response_action in {'accept', 'deny'}:
            if is_admin_actor:
                if response_action == 'accept':
                    title = 'Spare Replacement Approved'
                    body = (
                        f'Admin approved replacement for {spare.name} '
                        f'({client_product.product.name}).'
                        + (f' {note}' if note else '')
                    )
                else:
                    title = 'Spare Replacement Denied'
                    body = (
                        f'Admin denied replacement for {spare.name} '
                        f'({client_product.product.name}).'
                        + (f' {note}' if note else '')
                    )
                Notification.objects.create(
                    user=client_product.client,
                    title=title,
                    message=body,
                    notification_type='spare_change',
                    redirect_url=build_client_product_detail_url(client_product.id),
                )
            else:
                admin_users = User.objects.filter(role='admin', is_active=True)
                if response_action == 'accept':
                    title = 'Spare Replacement Approval Needed'
                    body = (
                        f'{client_product.client.username} requested approval for '
                        f'{spare.name} ({client_product.product.name}).'
                        + (f' {note}' if note else '')
                    )
                else:
                    title = 'Spare Replacement Denied'
                    body = (
                        f'{client_product.client.username} denied replacement for '
                        f'{spare.name} ({client_product.product.name}).'
                        + (f' {note}' if note else '')
                    )
                Notification.objects.bulk_create(
                    [
                        Notification(
                            user=admin,
                            title=title,
                            message=body,
                            notification_type='spare_change',
                            redirect_url=build_admin_edit_client_url(
                                client_id=client_product.client_id,
                                assignment_id=client_product.id,
                                maintenance_filter=(
                                    'approval_pending'
                                    if response_action == 'accept'
                                    else 'denied'
                                ),
                            ),
                        )
                        for admin in admin_users
                    ]
                )

        return Response(
            {
                'message': message,
                'spare': self._spare_payload(client_product, spare, schedule=schedule),
            }
        )

    @action(
        detail=True,
        methods=['get'],
        url_path=r'spares/(?P<spare_id>[^/.]+)/history',
    )
    def spare_history(self, request, pk=None, spare_id=None):
        client_product = self.get_object()
        if not self._can_access(request, client_product):
            return Response(
                {'detail': 'You do not have access to this assignment.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        spare = get_object_or_404(client_product.product.spares.all(), id=spare_id)
        history_entries = SpareHistory.objects.filter(
            client_product=client_product,
            spare=spare,
        )[:50]
        return Response(SpareHistorySerializer(history_entries, many=True).data)

# --- Existing Web Views ---

@login_required
def add_product(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    if request.method == 'POST':
        name = request.POST['name']
        description = request.POST['description']
        image = request.FILES['image']

        try:
            parsed_spares = _parse_spares_from_post(request)
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(request, 'admin/add_product.html')

        product = Product.objects.create(name=name, description=description, image=image)
        for spare_data in parsed_spares:
            Spare.objects.create(product=product, **spare_data)
        
        messages.success(request, 'Product added successfully!')
        return redirect('all_products')
    
    return render(request, 'admin/add_product.html')

@login_required
def edit_product(request, product_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    product = get_object_or_404(Product, id=product_id)
    
    if request.method == 'POST':
        product.name = request.POST['name']
        product.description = request.POST['description']
        if 'image' in request.FILES:
            product.image = request.FILES['image']
        product.save()

        try:
            parsed_spares = _parse_spares_from_post(request)
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(request, 'admin/edit_product.html', {'product': product})

        # Update spares
        product.spares.all().delete()
        for spare_data in parsed_spares:
            Spare.objects.create(product=product, **spare_data)
        
        messages.success(request, 'Product updated successfully!')
        return redirect('all_products')
    
    return render(request, 'admin/edit_product.html', {'product': product})

@login_required
def delete_product(request, product_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    product = get_object_or_404(Product, id=product_id)
    product.delete()
    messages.success(request, 'Product deleted successfully!')
    return redirect('all_products')

@login_required
def assign_product(request, client_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    client = get_object_or_404(User, id=client_id)
    products = Product.objects.all()
    next_url = (
        request.POST.get('next')
        if request.method == 'POST'
        else request.GET.get('next')
    )
    next_url = (next_url or '').strip()
    
    if request.method == 'POST':
        product_id = request.POST['product_id']
        product = get_object_or_404(Product, id=product_id)

        if ClientProduct.objects.filter(
            client=client,
            product=product,
            is_active=True,
        ).exists():
            messages.info(
                request,
                f'{product.name} is already assigned and active for {client.username}.',
            )
        else:
            new_assignment = ClientProduct.objects.create(
                client=client,
                product=product,
                is_active=True,
            )
            if not client.is_approved:
                client.is_approved = True
                client.save(update_fields=['is_approved'])

            Notification.objects.create(
                user=client,
                title='Product Assigned',
                message=f'{product.name} has been assigned to your account.',
                notification_type='maintenance',
                redirect_url=build_client_product_detail_url(new_assignment.id),
            )
        
            messages.success(request, f'Product assigned to {client.username}!')
        if next_url and url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={request.get_host()},
        ):
            return redirect(next_url)
        return redirect('assigned_clients')
    
    return render(request, 'admin/assign_product.html', {
        'client': client,
        'products': products,
        'next_url': next_url,
    })

@login_required
def change_client_product(request, client_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    client = get_object_or_404(User, id=client_id)
    products = Product.objects.all()
    current_assignment = ClientProduct.objects.filter(client=client, is_active=True).first()
    
    if request.method == 'POST':
        product_id = request.POST['product_id']
        product = get_object_or_404(Product, id=product_id)
        
        # Deactivate current assignment
        if current_assignment:
            current_assignment.is_active = False
            current_assignment.save()
        
        # Create new assignment
        new_assignment = ClientProduct.objects.create(client=client, product=product)

        Notification.objects.create(
            user=client,
            title='Product Assignment Updated',
            message=f'Your product has been changed to {product.name}.',
            notification_type='maintenance',
            redirect_url=build_client_product_detail_url(new_assignment.id),
        )
        
        messages.success(request, f'Product changed for {client.username}!')
        return redirect('assigned_clients')
    
    return render(request, 'admin/change_product.html', {
        'client': client,
        'products': products,
        'current_assignment': current_assignment
    })

@login_required
def remove_client_assignment(request, client_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    client = get_object_or_404(User, id=client_id)
    assignment = ClientProduct.objects.filter(client=client, is_active=True).first()
    
    if assignment:
        assignment.is_active = False
        assignment.save()
        Notification.objects.create(
            user=client,
            title='Product Assignment Removed',
            message='Your current product assignment has been removed.',
            notification_type='maintenance',
            redirect_url=build_client_dashboard_url(),
        )
        messages.success(request, f'Product assignment removed for {client.username}!')
    
    return redirect('assigned_clients')

@login_required
def product_detail(request, product_id):
    if _client_profile_requires_setup(request.user):
        messages.info(
            request,
            'Complete your profile (phone and address) before viewing product details.',
        )
        return redirect('profile')

    client_product = (
        ClientProduct.objects.filter(id=product_id, client=request.user)
        .prefetch_related('product__spares', 'spare_schedules')
        .first()
    )
    if client_product is None:
        return redirect('client_dashboard')

    product = client_product.product

    due_soon_days = getattr(request.user, 'spare_alert_lead_days', 30)
    schedule_map = {item.spare_id: item for item in client_product.spare_schedules.all()}
    spare_info = []

    for spare in product.spares.all():
        state = resolve_spare_schedule(
            client_product,
            spare,
            schedule=schedule_map.get(spare.id),
        )
        days_left = state['days_left']
        needs_change = days_left <= 0
        due_soon = days_left <= due_soon_days and days_left > 0
        spare_info.append(
            {
                'spare': spare,
                'duration_label': state['duration_label'],
                'duration_days': state['cycle_days'],
                'next_change': state['due_date'],
                'days_left': max(0, days_left),
                'days_elapsed': state['days_elapsed'],
                'needs_change': needs_change,
                'due_soon': due_soon,
                'progress_percent': state['progress_percent'],
                'client_response': state['client_response'],
                'response_note': state['response_note'],
                'responded_at': state['responded_at'],
                'history': SpareHistory.objects.filter(
                    client_product=client_product,
                    spare=spare,
                )
                .select_related('actor')
                .order_by('-created_at')[:20],
            }
        )

    return render(
        request,
        'products/product_detail.html',
        {
            'client_product': client_product,
            'spare_info': spare_info,
        },
    )


@login_required
def web_update_spare_schedule(request, client_product_id, spare_id):
    if request.method != 'POST':
        return redirect('client_dashboard')
    if getattr(request.user, 'role', None) != 'admin':
        messages.error(request, 'Only admin users can customize spare schedules.')
        return redirect('client_dashboard')

    client_product = _get_web_client_product_or_404(request.user, client_product_id)
    spare = get_object_or_404(client_product.product.spares.all(), id=spare_id)
    schedule, _ = ClientSpareSchedule.objects.get_or_create(
        client_product=client_product,
        spare=spare,
    )
    previous_state = resolve_spare_schedule(client_product, spare, schedule=schedule)

    duration_label = (request.POST.get('duration_label') or '').strip()
    duration_days_raw = (request.POST.get('duration_days') or '').strip()
    next_due_date_raw = (request.POST.get('next_due_date') or '').strip()
    note = (request.POST.get('note') or '').strip()

    if duration_days_raw:
        try:
            duration_days = int(duration_days_raw)
        except ValueError:
            messages.error(request, 'Duration days must be a valid number.')
            return _redirect_after_web_spare_action(request, client_product)
        if duration_days <= 0:
            messages.error(request, 'Duration days must be greater than 0.')
            return _redirect_after_web_spare_action(request, client_product)
        schedule.custom_duration_days = duration_days

    if duration_label:
        schedule.custom_duration_label = duration_label

    if next_due_date_raw:
        try:
            schedule.next_due_date = datetime.strptime(next_due_date_raw, '%Y-%m-%d').date()
        except ValueError:
            messages.error(request, 'Due date must use YYYY-MM-DD format.')
            return _redirect_after_web_spare_action(request, client_product)

    schedule.client_response = 'pending'
    schedule.response_note = ''
    schedule.responded_at = None
    schedule.save()

    new_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
    SpareHistory.objects.create(
        client_product=client_product,
        spare=spare,
        actor=request.user,
        action='schedule_updated',
        previous_due_date=previous_state['due_date'],
        new_due_date=new_state['due_date'],
        previous_duration_days=previous_state['cycle_days'],
        new_duration_days=new_state['cycle_days'],
        note=note,
    )

    messages.success(request, f'{spare.name} schedule updated.')
    return _redirect_after_web_spare_action(request, client_product)


@login_required
def web_respond_spare(request, client_product_id, spare_id):
    if request.method != 'POST':
        return redirect('client_dashboard')
    if _client_profile_requires_setup(request.user):
        messages.info(
            request,
            'Complete your profile (phone and address) before submitting spare responses.',
        )
        return redirect('profile')

    client_product = _get_web_client_product_or_404(request.user, client_product_id)
    spare = get_object_or_404(client_product.product.spares.all(), id=spare_id)
    action = (request.POST.get('action') or '').strip().lower()
    note = (request.POST.get('note') or '').strip()
    is_admin_actor = getattr(request.user, 'role', None) == 'admin'
    if action not in {'accept', 'deny', 'pending'}:
        messages.error(request, 'Invalid spare action.')
        return _redirect_after_web_spare_action(request, client_product)
    if action == 'deny' and not is_admin_actor:
        messages.error(request, 'Deny is disabled for clients.')
        return _redirect_after_web_spare_action(request, client_product)
    if action == 'accept' and not note:
        messages.error(request, 'Technician or company name is required before marking replaced.')
        return _redirect_after_web_spare_action(request, client_product)

    schedule, _ = ClientSpareSchedule.objects.get_or_create(
        client_product=client_product,
        spare=spare,
    )
    current_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
    previous_due_date = current_state['due_date']
    previous_duration_days = current_state['cycle_days']

    with transaction.atomic():
        if action == 'accept':
            if is_admin_actor:
                schedule.next_due_date = timezone.now().date() + timedelta(
                    days=current_state['cycle_days']
                )
                schedule.client_response = 'pending'
                schedule.response_note = ''
                schedule.responded_at = None
                history_action = 'accepted'
                success_message = f'{spare.name} approved and marked as replaced.'
            else:
                schedule.client_response = 'accepted'
                schedule.response_note = note
                schedule.responded_at = timezone.now()
                history_action = 'pending'
                success_message = (
                    f'{spare.name} replacement request sent for admin approval.'
                )
        elif action == 'deny':
            schedule.client_response = 'denied'
            schedule.response_note = note
            schedule.responded_at = timezone.now()
            history_action = 'denied'
            success_message = f'{spare.name} marked as denied.'
        else:
            schedule.client_response = 'pending'
            schedule.response_note = ''
            schedule.responded_at = None
            history_action = 'pending'
            success_message = f'{spare.name} response reset to pending.'
        schedule.save()

        updated_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
        SpareHistory.objects.create(
            client_product=client_product,
            spare=spare,
            actor=request.user,
            action=history_action,
            previous_due_date=previous_due_date,
            new_due_date=updated_state['due_date'],
            previous_duration_days=previous_duration_days,
            new_duration_days=updated_state['cycle_days'],
            note=note,
        )

    if action in {'accept', 'deny'}:
        if is_admin_actor:
            Notification.objects.create(
                user=client_product.client,
                title='Spare Replacement Approved' if action == 'accept' else 'Spare Replacement Denied',
                message=(
                    (
                        f'Admin approved replacement for {spare.name} '
                        f'({client_product.product.name}).'
                    )
                    if action == 'accept'
                    else (
                        f'Admin denied replacement for {spare.name} '
                        f'({client_product.product.name}).'
                    )
                ) + (f' {note}' if note else ''),
                notification_type='spare_change',
                redirect_url=build_client_product_detail_url(client_product.id),
            )
        else:
            admin_users = User.objects.filter(role='admin', is_active=True)
            title = (
                'Spare Replacement Approval Needed'
                if action == 'accept'
                else 'Spare Replacement Denied'
            )
            body = (
                f'{client_product.client.username} '
                + (
                    f'requested approval for {spare.name} ({client_product.product.name}).'
                    if action == 'accept'
                    else f'denied replacement for {spare.name} ({client_product.product.name}).'
                )
            ) + (f' {note}' if note else '')
            Notification.objects.bulk_create(
                [
                    Notification(
                        user=admin,
                        title=title,
                        message=body,
                        notification_type='spare_change',
                        redirect_url=build_admin_edit_client_url(
                            client_id=client_product.client_id,
                            assignment_id=client_product.id,
                            maintenance_filter=(
                                'approval_pending'
                                if action == 'accept'
                                else 'denied'
                            ),
                        ),
                    )
                    for admin in admin_users
                ]
            )

    messages.success(request, success_message)
    return _redirect_after_web_spare_action(request, client_product)

@login_required
def all_products(request):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    search_query = (request.GET.get('q') or '').strip()
    products = Product.objects.all().prefetch_related('spares').order_by('-created_at')
    if search_query:
        products = products.filter(
            Q(name__icontains=search_query)
            | Q(description__icontains=search_query)
            | Q(spares__name__icontains=search_query)
        ).distinct()

    return render(
        request,
        'admin/all_products.html',
        {
            'products': products,
            'search_query': search_query,
        },
    )
