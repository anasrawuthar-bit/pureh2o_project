import json
import re
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.utils.dateparse import parse_date

from accounts.models import User
from notifications.models import Notification
from notifications.redirects import (
    build_admin_edit_client_url,
    build_client_dashboard_url,
    build_client_product_detail_url,
)
from notifications.whatsapp import (
    create_assignment_whatsapp_notification,
    create_replacement_whatsapp_notification,
)

from .assignment_utils import parse_assignment_datetime, parse_warranty_payload
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .models import (
    ClientProduct,
    ClientSpareSchedule,
    Product,
    Spare,
    SpareHistory,
    SpareTemplate,
)
from .serializers import (
    ClientProductSerializer,
    ClientSpareScheduleSerializer,
    ProductSerializer,
    SpareHistorySerializer,
)
from .spare_utils import resolve_spare_schedule


SPARE_DURATION_PRESETS = (
    {
        'key': 'month',
        'label': 'Month',
        'duration': 'Month',
        'days': 30,
    },
    {
        'key': 'three_months',
        'label': '3 Months',
        'duration': '3 Months',
        'days': 90,
    },
    {
        'key': 'six_months',
        'label': '6 Months',
        'duration': '6 Months',
        'days': 180,
    },
    {
        'key': 'year',
        'label': 'Year',
        'duration': 'Year',
        'days': 365,
    },
)
SPARE_DURATION_PRESET_MAP = {
    item['key']: item for item in SPARE_DURATION_PRESETS
}
SPARE_DURATION_UNITS = {'days', 'months'}


def _spare_signature(name, duration, duration_days):
    return (
        (name or '').strip().casefold(),
        (duration or '').strip().casefold(),
        int(duration_days or 0),
    )


def _coerce_template_ids(raw_ids):
    template_ids = []
    seen_ids = set()

    for raw_id in raw_ids:
        raw_value = str(raw_id or '').strip()
        if not raw_value:
            continue
        if not raw_value.isdigit():
            raise ValidationError(
                {'spare_template_ids': ['Invalid spare selection received.']}
            )
        template_id = int(raw_value)
        if template_id in seen_ids:
            continue
        seen_ids.add(template_id)
        template_ids.append(template_id)

    return template_ids


def _duration_label(value, unit):
    unit_label = 'Day' if unit == 'days' else 'Month'
    suffix = '' if value == 1 else 's'
    return f'{value} {unit_label}{suffix}'


def _build_duration_payload_from_value(raw_value, raw_unit):
    try:
        value = int(str(raw_value or '').strip())
    except (TypeError, ValueError):
        value = 0
    unit = (raw_unit or '').strip().lower()

    if value < 1 or value > 3650:
        raise ValidationError(
            {'new_spare_duration_key': ['Duration value must be between 1 and 3650.']}
        )
    if unit not in SPARE_DURATION_UNITS:
        raise ValidationError(
            {'new_spare_duration_key': ['Choose Days or Months for the spare duration.']}
        )

    days = value if unit == 'days' else value * 30
    if days > 3650:
        raise ValidationError(
            {'new_spare_duration_key': ['Calculated duration must be between 1 and 3650 days.']}
        )

    return {
        'duration': _duration_label(value, unit),
        'duration_days': days,
    }


def _duration_form_parts(duration, duration_days):
    label = (duration or '').strip()
    match = re.match(r'^(\d+)\s+(day|days|month|months)$', label, re.IGNORECASE)
    if match:
        value = match.group(1)
        unit_word = match.group(2).lower()
        return value, 'months' if unit_word.startswith('month') else 'days'
    if label.lower() == 'month':
        return '1', 'months'
    if label.lower() == 'year':
        return str(duration_days or 365), 'days'
    if duration_days:
        return str(duration_days), 'days'
    return '', 'months'


def _extract_draft_spares_from_post(request):
    names = request.POST.getlist('new_spare_name')
    duration_keys = request.POST.getlist('new_spare_duration_key')
    custom_days_list = request.POST.getlist('new_spare_custom_days')
    duration_values = request.POST.getlist('new_spare_duration_value')
    duration_units = request.POST.getlist('new_spare_duration_unit')
    total_rows = max(len(names), len(duration_keys), len(duration_values), len(duration_units))
    draft_rows = []

    for index in range(total_rows):
        row = {
            'name': names[index].strip() if index < len(names) and names[index] else '',
            'duration_key': (
                duration_keys[index].strip()
                if index < len(duration_keys) and duration_keys[index]
                else ''
            ),
            'custom_days': (
                custom_days_list[index].strip()
                if index < len(custom_days_list) and custom_days_list[index]
                else ''
            ),
            'duration_value': (
                duration_values[index].strip()
                if index < len(duration_values) and duration_values[index]
                else ''
            ),
            'duration_unit': (
                duration_units[index].strip()
                if index < len(duration_units) and duration_units[index]
                else ''
            ),
        }
        if row['name'] or row['duration_key'] or row['duration_value']:
            draft_rows.append(row)

    return draft_rows


def _build_spare_template_payload(
    name,
    duration_key=None,
    custom_days=None,
    duration_value=None,
    duration_unit=None,
):
    cleaned_name = (name or '').strip()
    if not cleaned_name:
        raise ValidationError({'new_spare_name': ['Spare name is required.']})

    if str(duration_value or '').strip() or str(duration_unit or '').strip():
        duration_payload = _build_duration_payload_from_value(
            duration_value,
            duration_unit,
        )
        return {
            'name': cleaned_name,
            **duration_payload,
        }

    duration_key = (duration_key or '').strip()

    if duration_key == 'custom':
        try:
            days = int(str(custom_days or '').strip())
        except (TypeError, ValueError):
            days = 0
        if days < 1 or days > 3650:
            raise ValidationError(
                {'new_spare_duration_key': ['Custom duration must be between 1 and 3650 days.']}
            )
        return {
            'name': cleaned_name,
            'duration': f'{days} Days',
            'duration_days': days,
        }

    preset = SPARE_DURATION_PRESET_MAP.get(duration_key)
    if preset is None:
        raise ValidationError(
            {
                'new_spare_duration_key': [
                    'Select Month, 6 Months, Year, or Custom for the spare duration.'
                ]
            }
        )

    return {
        'name': cleaned_name,
        'duration': preset['duration'],
        'duration_days': preset['days'],
    }


def _format_name_preview(names, limit=3):
    unique_names = list(dict.fromkeys(name for name in names if name))
    preview = ', '.join(unique_names[:limit])
    if len(unique_names) > limit:
        preview = f'{preview}, ...'
    return preview


def _redirect_to_all_products_spare_library():
    return redirect(f"{reverse('all_products')}#spare-library")


def _get_spare_duration_key(duration, duration_days):
    for preset in SPARE_DURATION_PRESETS:
        if preset['duration'] == duration and preset['days'] == duration_days:
            return preset['key']
    return ''


def _update_spare_template_and_linked_spares(template, template_payload):
    duplicate_exists = (
        SpareTemplate.objects.filter(
            name=template_payload['name'],
            duration=template_payload['duration'],
            duration_days=template_payload['duration_days'],
        )
        .exclude(id=template.id)
        .exists()
    )
    if duplicate_exists:
        raise ValidationError(
            {
                'spare_name': [
                    'A spare with the same name and duration already exists in the library.'
                ]
            }
        )

    updated_fields = []
    for field in ('name', 'duration', 'duration_days'):
        if getattr(template, field) != template_payload[field]:
            setattr(template, field, template_payload[field])
            updated_fields.append(field)

    if not updated_fields:
        return False

    with transaction.atomic():
        template.save(update_fields=updated_fields)
        Spare.objects.filter(template=template).update(
            name=template.name,
            duration=template.duration,
            duration_days=template.duration_days,
        )

    return True


def _parse_new_spare_templates_from_post(request):
    parsed_templates = []
    for row in _extract_draft_spares_from_post(request):
        parsed_templates.append(
            _build_spare_template_payload(
                row['name'],
                row['duration_key'],
                custom_days=row.get('custom_days'),
                duration_value=row.get('duration_value'),
                duration_unit=row.get('duration_unit'),
            )
        )
    return parsed_templates


def _resolve_spare_templates(selected_template_ids, draft_templates):
    selected_templates = []
    selected_by_id = SpareTemplate.objects.in_bulk(selected_template_ids)
    missing_ids = [
        template_id
        for template_id in selected_template_ids
        if template_id not in selected_by_id
    ]
    if missing_ids:
        raise ValidationError(
            {'spare_template_ids': ['Choose valid spare items from the library.']}
        )

    seen_ids = set()
    for template_id in selected_template_ids:
        template = selected_by_id[template_id]
        selected_templates.append(template)
        seen_ids.add(template.id)

    for template_data in draft_templates:
        template, _ = SpareTemplate.objects.get_or_create(**template_data)
        if template.id in seen_ids:
            continue
        selected_templates.append(template)
        seen_ids.add(template.id)

    return selected_templates


def _ensure_product_spare_templates(product):
    selected_template_ids = []
    for spare in product.spares.all().select_related('template'):
        template = spare.template
        if template is None:
            template, _ = SpareTemplate.objects.get_or_create(
                name=spare.name,
                duration=spare.duration,
                duration_days=spare.duration_days,
            )
            spare.template = template
            spare.save(update_fields=['template'])
        if template.id not in selected_template_ids:
            selected_template_ids.append(template.id)
    return selected_template_ids


def _sync_product_spares_from_templates(product, templates):
    existing_spares = list(
        product.spares.all()
        .select_related('template')
        .prefetch_related('client_schedules', 'history_entries')
    )
    existing_by_template_id = {}
    legacy_by_signature = {}

    for spare in existing_spares:
        if spare.template_id and spare.template_id not in existing_by_template_id:
            existing_by_template_id[spare.template_id] = spare
        legacy_by_signature.setdefault(
            _spare_signature(spare.name, spare.duration, spare.duration_days),
            [],
        ).append(spare)

    kept_spare_ids = set()
    for template in templates:
        spare = existing_by_template_id.get(template.id)
        if spare is None:
            signature = _spare_signature(
                template.name,
                template.duration,
                template.duration_days,
            )
            matching_legacy_spares = legacy_by_signature.get(signature, [])
            while matching_legacy_spares and matching_legacy_spares[0].id in kept_spare_ids:
                matching_legacy_spares.pop(0)
            if matching_legacy_spares:
                spare = matching_legacy_spares.pop(0)

        if spare is None:
            spare = Spare(product=product)

        if spare.pk is None:
            spare.product = product
            spare.template = template
            spare.name = template.name
            spare.duration = template.duration
            spare.duration_days = template.duration_days
            spare.save()
        else:
            updated_fields = []
            if spare.template_id != template.id:
                spare.template = template
                updated_fields.append('template')
            if spare.name != template.name:
                spare.name = template.name
                updated_fields.append('name')
            if spare.duration != template.duration:
                spare.duration = template.duration
                updated_fields.append('duration')
            if spare.duration_days != template.duration_days:
                spare.duration_days = template.duration_days
                updated_fields.append('duration_days')
            if updated_fields:
                spare.save(update_fields=updated_fields)

        kept_spare_ids.add(spare.id)

    blocked_removals = []
    for spare in existing_spares:
        if spare.id in kept_spare_ids:
            continue
        if spare.client_schedules.exists() or spare.history_entries.exists():
            blocked_removals.append(spare.name)
            continue
        spare.delete()

    return blocked_removals


def _build_product_form_state(request, product=None):
    return {
        'name': (request.POST.get('name') or '').strip()
        if request.method == 'POST'
        else (product.name if product else ''),
        'description': (request.POST.get('description') or '').strip()
        if request.method == 'POST'
        else (product.description if product else ''),
        'selected_template_ids': (
            _coerce_template_ids(request.POST.getlist('spare_template_ids'))
            if request.method == 'POST'
            else (_ensure_product_spare_templates(product) if product else [])
        ),
        'draft_spares': (
            _extract_draft_spares_from_post(request)
            if request.method == 'POST'
            else []
        ),
    }


def _build_product_form_context(request, product=None):
    form_state = _build_product_form_state(request, product=product)
    selected_count = len(form_state['selected_template_ids']) + len(form_state['draft_spares'])
    attached_spares = (
        product.spares.all().select_related('template').order_by('name', 'duration_days')
        if product
        else []
    )

    return {
        'product': product,
        'form_name': form_state['name'],
        'form_description': form_state['description'],
        'selected_template_ids': form_state['selected_template_ids'],
        'draft_spares': form_state['draft_spares'],
        'selected_spare_count': selected_count,
        'attached_spares': attached_spares,
        'spare_templates': SpareTemplate.objects.all(),
        'spare_duration_presets': SPARE_DURATION_PRESETS,
    }


def _validate_unique_product_name(name, product=None):
    if not name:
        return

    duplicates = Product.objects.filter(name__iexact=name)
    if product is not None:
        duplicates = duplicates.exclude(id=product.id)

    if duplicates.exists():
        raise ValidationError(
            {'product': [f'A purifier machine named "{name}" already exists.']}
        )


def _get_all_products_editing_spare(request):
    raw_template_id = (
        request.POST.get('spare_template_id')
        if request.method == 'POST'
        else request.GET.get('edit_spare')
    )
    raw_template_id = str(raw_template_id or '').strip()
    if not raw_template_id.isdigit():
        return None
    return SpareTemplate.objects.filter(id=int(raw_template_id)).first()


def _build_all_products_context(request, editing_spare=None):
    if editing_spare is None:
        editing_spare = _get_all_products_editing_spare(request)

    search_query = (request.GET.get('q') or '').strip()
    products = (
        Product.objects.all()
        .prefetch_related('spares__template')
        .annotate(
            active_assignment_count=Count(
                'clientproduct',
                filter=Q(clientproduct__is_active=True),
                distinct=True,
            )
        )
        .order_by('-created_at')
    )
    if search_query:
        products = products.filter(
            Q(name__icontains=search_query)
            | Q(description__icontains=search_query)
            | Q(spares__name__icontains=search_query)
        ).distinct()

    product_list = list(products)
    product_ids = [product.id for product in product_list]
    active_assignments_by_product_id = {}
    if product_ids:
        active_assignments = (
            ClientProduct.objects.filter(product_id__in=product_ids, is_active=True)
            .select_related('client')
            .order_by('product_id', 'client__username', 'id')
        )
        for assignment in active_assignments:
            active_assignments_by_product_id.setdefault(assignment.product_id, []).append(
                assignment.client.username
            )

    for product in product_list:
        assigned_client_names = active_assignments_by_product_id.get(product.id, [])
        product.active_assignment_preview = _format_name_preview(assigned_client_names)
        product.delete_warning = (
            (
                f'Cannot delete {product.name} because it is still assigned to '
                f'{product.active_assignment_count} '
                f'{"client profile" if product.active_assignment_count == 1 else "client profiles"}'
                f': {product.active_assignment_preview}. Remove it from those profiles first.'
            )
            if product.active_assignment_count
            else ''
        )

    spare_templates = list(
        SpareTemplate.objects.all().prefetch_related('spares__product').order_by('name', 'duration_days', 'id')
    )
    for template in spare_templates:
        linked_product_names = list(
            dict.fromkeys(
                spare.product.name
                for spare in template.spares.all()
                if getattr(spare, 'product', None) is not None
            )
        )
        template.linked_product_count = len(linked_product_names)
        template.linked_product_preview = _format_name_preview(linked_product_names)
        template.delete_warning = (
            (
                f'Cannot delete {template.name} because it is still used in '
                f'{template.linked_product_count} '
                f'{"purifier machine" if template.linked_product_count == 1 else "purifier machines"}'
                f': {template.linked_product_preview}. Remove it from those purifier machines first.'
            )
            if template.linked_product_count
            else ''
        )

    return {
        'products': products,
        'search_query': search_query,
        'spare_templates': spare_templates,
        'spare_duration_presets': SPARE_DURATION_PRESETS,
        'product_count': Product.objects.count(),
        'spare_library_count': len(spare_templates),
        'configured_product_count': Product.objects.filter(spares__isnull=False).distinct().count(),
        'editing_spare': editing_spare,
        'spare_form_name': (
            (request.POST.get('spare_name') or '').strip()
            if request.method == 'POST'
            else (editing_spare.name if editing_spare else '')
        ),
        'spare_form_duration_key': (
            (request.POST.get('spare_duration_key') or '').strip()
            if request.method == 'POST'
            else (
                _get_spare_duration_key(editing_spare.duration, editing_spare.duration_days)
                if editing_spare
                else ''
            )
        ),
        'spare_form_duration_value': (
            (request.POST.get('spare_duration_value') or '').strip()
            if request.method == 'POST'
            else (
                _duration_form_parts(editing_spare.duration, editing_spare.duration_days)[0]
                if editing_spare
                else ''
            )
        ),
        'spare_form_duration_unit': (
            (request.POST.get('spare_duration_unit') or '').strip()
            if request.method == 'POST'
            else (
                _duration_form_parts(editing_spare.duration, editing_spare.duration_days)[1]
                if editing_spare
                else 'months'
            )
        ),
    }


def _parse_product_submission(request, require_image, product=None):
    name = (request.POST.get('name') or '').strip()
    description = (request.POST.get('description') or '').strip()
    image = request.FILES.get('image')
    validation_errors = []

    if not name:
        validation_errors.append('Product name is required.')
    if not description:
        validation_errors.append('Product description is required.')
    if require_image and image is None:
        validation_errors.append('Product image is required.')

    if validation_errors:
        raise ValidationError({'product': validation_errors})

    _validate_unique_product_name(name, product=product)

    selected_template_ids = _coerce_template_ids(request.POST.getlist('spare_template_ids'))
    draft_templates = _parse_new_spare_templates_from_post(request)
    selected_templates = _resolve_spare_templates(selected_template_ids, draft_templates)

    return {
        'name': name,
        'description': description,
        'image': image,
        'selected_templates': selected_templates,
    }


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
        replacement_date_raw = (request.data.get('replacement_date') or '').strip()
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
        replacement_date = timezone.now().date()
        if is_admin_actor and response_action == 'accept' and replacement_date_raw:
            replacement_date = parse_date(replacement_date_raw)
            if replacement_date is None:
                return Response(
                    {'replacement_date': ['Expected format YYYY-MM-DD.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        schedule, _ = ClientSpareSchedule.objects.get_or_create(
            client_product=client_product,
            spare=spare,
        )
        current_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
        previous_due_date = current_state['due_date']
        previous_duration_days = current_state['cycle_days']
        was_waiting_for_approval = (
            schedule.client_response == 'accepted'
            and (
                (not is_admin_actor and response_action == 'accept')
                or (is_admin_actor and response_action in {'accept', 'deny'})
            )
        )
        message = ''

        with transaction.atomic():
            if response_action == 'accept':
                if is_admin_actor:
                    cycle_days = current_state['cycle_days']
                    schedule.next_due_date = replacement_date + timedelta(days=cycle_days)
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
            existing_pending_history = None
            if was_waiting_for_approval:
                existing_pending_history = (
                    SpareHistory.objects.filter(
                        client_product=client_product,
                        spare=spare,
                        action='pending',
                    )
                    .order_by('-created_at')
                    .first()
                )
            if existing_pending_history is not None:
                existing_pending_history.actor = request.user
                existing_pending_history.action = history_action
                existing_pending_history.previous_due_date = previous_due_date
                existing_pending_history.new_due_date = updated_state['due_date']
                existing_pending_history.previous_duration_days = previous_duration_days
                existing_pending_history.new_duration_days = updated_state['cycle_days']
                existing_pending_history.note = note
                existing_pending_history.save(
                    update_fields=[
                        'actor',
                        'action',
                        'previous_due_date',
                        'new_due_date',
                        'previous_duration_days',
                        'new_duration_days',
                        'note',
                    ]
                )
                if is_admin_actor and response_action == 'accept':
                    message = 'Replacement approved. Next due date moved forward.'
                elif is_admin_actor and response_action == 'deny':
                    message = 'Replacement denied. This stays visible until resolved.'
                else:
                    message = 'Replacement request updated. Awaiting admin approval.'
            else:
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
                if response_action == 'accept':
                    create_replacement_whatsapp_notification(
                        client_product=client_product,
                        spare=spare,
                        next_due_date=updated_state['due_date'],
                        note=note,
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
                redirect_url = build_admin_edit_client_url(
                    client_id=client_product.client_id,
                    assignment_id=client_product.id,
                    maintenance_filter=(
                        'approval_pending'
                        if response_action == 'accept'
                        else 'denied'
                    ),
                )
                if response_action == 'accept':
                    dedupe_key = f'spare-approval:{client_product.id}:{spare.id}'
                    for admin in admin_users:
                        notification = (
                            Notification.objects.filter(user=admin, dedupe_key=dedupe_key)
                            .first()
                            or Notification.objects.filter(
                                user=admin,
                                title=title,
                                notification_type='spare_change',
                                redirect_url=redirect_url,
                            )
                            .order_by('-created_at')
                            .first()
                        )
                        if notification is None:
                            Notification.objects.create(
                                user=admin,
                                title=title,
                                message=body,
                                notification_type='spare_change',
                                redirect_url=redirect_url,
                                dedupe_key=dedupe_key,
                            )
                        else:
                            notification.title = title
                            notification.message = body
                            notification.notification_type = 'spare_change'
                            notification.redirect_url = redirect_url
                            notification.dedupe_key = dedupe_key
                            notification.is_read = False
                            notification.save(
                                update_fields=[
                                    'title',
                                    'message',
                                    'notification_type',
                                    'redirect_url',
                                    'dedupe_key',
                                    'is_read',
                                ]
                            )
                else:
                    Notification.objects.bulk_create(
                        [
                            Notification(
                                user=admin,
                                title=title,
                                message=body,
                                notification_type='spare_change',
                                redirect_url=redirect_url,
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
        try:
            payload = _parse_product_submission(request, require_image=True)
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(
                request,
                'admin/product_form.html',
                _build_product_form_context(request),
            )

        product = Product.objects.create(
            name=payload['name'],
            description=payload['description'],
            image=payload['image'],
        )
        _sync_product_spares_from_templates(product, payload['selected_templates'])
        messages.success(request, 'Product added successfully!')
        return redirect('all_products')

    return render(
        request,
        'admin/product_form.html',
        _build_product_form_context(request),
    )

@login_required
def edit_product(request, product_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    product = get_object_or_404(Product.objects.prefetch_related('spares'), id=product_id)

    if request.method == 'POST':
        try:
            payload = _parse_product_submission(
                request,
                require_image=False,
                product=product,
            )
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(
                request,
                'admin/product_form.html',
                _build_product_form_context(request, product=product),
            )

        product.name = payload['name']
        product.description = payload['description']
        if payload['image'] is not None:
            product.image = payload['image']
        product.save()

        blocked_removals = _sync_product_spares_from_templates(
            product,
            payload['selected_templates'],
        )
        messages.success(request, 'Product updated successfully!')
        if blocked_removals:
            blocked_spares = ', '.join(dict.fromkeys(blocked_removals))
            messages.warning(
                request,
                (
                    'These spare items still have client maintenance history and were kept: '
                    f'{blocked_spares}.'
                ),
            )
        return redirect('all_products')

    return render(
        request,
        'admin/product_form.html',
        _build_product_form_context(request, product=product),
    )

@login_required
def delete_product(request, product_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    if request.method != 'POST':
        return redirect('all_products')

    product = get_object_or_404(Product, id=product_id)
    active_assignments = (
        ClientProduct.objects.filter(product=product, is_active=True)
        .select_related('client')
        .order_by('client__username', 'id')
    )
    if active_assignments.exists():
        client_names = [assignment.client.username for assignment in active_assignments]
        client_count = len(dict.fromkeys(client_names))
        client_label = 'client profile' if client_count == 1 else 'client profiles'
        messages.error(
            request,
            (
                f'Cannot delete {product.name} because it is still assigned to '
                f'{client_count} {client_label}: {_format_name_preview(client_names)}. '
                'Remove it from those profiles first.'
            ),
        )
        return redirect('all_products')

    product.delete()
    messages.success(request, 'Product deleted successfully!')
    return redirect('all_products')


@login_required
def delete_spare_template(request, template_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')

    if request.method != 'POST':
        return _redirect_to_all_products_spare_library()

    template = get_object_or_404(SpareTemplate, id=template_id)
    linked_products = list(
        Product.objects.filter(spares__template=template)
        .values_list('name', flat=True)
        .distinct()
    )
    if linked_products:
        machine_count = len(linked_products)
        machine_label = 'purifier machine' if machine_count == 1 else 'purifier machines'
        messages.error(
            request,
            (
                f'Cannot delete {template.name} because it is still used in '
                f'{machine_count} {machine_label}: {_format_name_preview(linked_products)}. '
                'Remove it from those purifier machines first.'
            ),
        )
        return _redirect_to_all_products_spare_library()

    template.delete()
    messages.success(request, f'{template.name} deleted from the spare library.')
    return _redirect_to_all_products_spare_library()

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
        product_id = (request.POST.get('product_id') or '').strip()
        assignment_datetime = parse_assignment_datetime(request.POST.get('assigned_date'))
        warranty_payload, warranty_errors = parse_warranty_payload(request.POST)
        if assignment_datetime is None:
            messages.error(request, 'Choose a valid assigned date.')
            return render(request, 'admin/assign_product.html', {
                'client': client,
                'products': products,
                'next_url': next_url,
                'assignment_date_value': request.POST.get('assigned_date'),
                'selected_product_id': product_id,
            })
        if warranty_errors:
            for error_list in warranty_errors.values():
                for error in error_list:
                    messages.error(request, error)
            return render(request, 'admin/assign_product.html', {
                'client': client,
                'products': products,
                'next_url': next_url,
                'assignment_date_value': request.POST.get('assigned_date'),
                'selected_product_id': product_id,
                'warranty_enabled': request.POST.get('warranty_enabled'),
                'warranty_start_date': request.POST.get('warranty_start_date'),
                'warranty_period_value': request.POST.get('warranty_period_value'),
                'warranty_period_unit': request.POST.get('warranty_period_unit'),
            })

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
        'assignment_date_value': timezone.now().date().isoformat(),
        'warranty_start_date': timezone.now().date().isoformat(),
        'warranty_period_value': '1',
        'warranty_period_unit': 'years',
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
        assignment_datetime = parse_assignment_datetime(request.POST.get('assigned_date'))
        warranty_payload, warranty_errors = parse_warranty_payload(request.POST)
        if assignment_datetime is None:
            messages.error(request, 'Choose a valid assigned date.')
            return render(request, 'admin/change_product.html', {
                'client': client,
                'products': products,
                'current_assignment': current_assignment,
                'assignment_date_value': request.POST.get('assigned_date'),
                'selected_product_id': product_id,
            })
        if warranty_errors:
            for error_list in warranty_errors.values():
                for error in error_list:
                    messages.error(request, error)
            return render(request, 'admin/change_product.html', {
                'client': client,
                'products': products,
                'current_assignment': current_assignment,
                'assignment_date_value': request.POST.get('assigned_date'),
                'selected_product_id': product_id,
                'warranty_enabled': request.POST.get('warranty_enabled'),
                'warranty_start_date': request.POST.get('warranty_start_date'),
                'warranty_period_value': request.POST.get('warranty_period_value'),
                'warranty_period_unit': request.POST.get('warranty_period_unit'),
            })
        product = get_object_or_404(Product, id=product_id)
        
        # Deactivate current assignment
        if current_assignment:
            current_assignment.is_active = False
            current_assignment.save()
        
        # Create new assignment
        new_assignment = ClientProduct.objects.create(
            client=client,
            product=product,
            assigned_date=assignment_datetime,
            **warranty_payload,
        )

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
        'current_assignment': current_assignment,
        'assignment_date_value': timezone.now().date().isoformat(),
        'warranty_start_date': timezone.now().date().isoformat(),
        'warranty_period_value': '1',
        'warranty_period_unit': 'years',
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
    replacement_date_raw = (request.POST.get('replacement_date') or '').strip()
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
    replacement_date = timezone.now().date()
    if is_admin_actor and action == 'accept' and replacement_date_raw:
        replacement_date = parse_date(replacement_date_raw)
        if replacement_date is None:
            messages.error(request, 'Replacement date must use YYYY-MM-DD format.')
            return _redirect_after_web_spare_action(request, client_product)

    schedule, _ = ClientSpareSchedule.objects.get_or_create(
        client_product=client_product,
        spare=spare,
    )
    current_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
    previous_due_date = current_state['due_date']
    previous_duration_days = current_state['cycle_days']
    was_waiting_for_approval = (
        schedule.client_response == 'accepted'
        and (
            (not is_admin_actor and action == 'accept')
            or (is_admin_actor and action in {'accept', 'deny'})
        )
    )

    with transaction.atomic():
        if action == 'accept':
            if is_admin_actor:
                schedule.next_due_date = replacement_date + timedelta(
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
        existing_pending_history = None
        if was_waiting_for_approval:
            existing_pending_history = (
                SpareHistory.objects.filter(
                    client_product=client_product,
                    spare=spare,
                    action='pending',
                )
                .order_by('-created_at')
                .first()
            )
        if existing_pending_history is not None:
            existing_pending_history.actor = request.user
            existing_pending_history.action = history_action
            existing_pending_history.previous_due_date = previous_due_date
            existing_pending_history.new_due_date = updated_state['due_date']
            existing_pending_history.previous_duration_days = previous_duration_days
            existing_pending_history.new_duration_days = updated_state['cycle_days']
            existing_pending_history.note = note
            existing_pending_history.save(
                update_fields=[
                    'actor',
                    'action',
                    'previous_due_date',
                    'new_due_date',
                    'previous_duration_days',
                    'new_duration_days',
                    'note',
                ]
            )
            if is_admin_actor and action == 'accept':
                success_message = f'{spare.name} approved and marked as replaced.'
            elif is_admin_actor and action == 'deny':
                success_message = f'{spare.name} marked as denied.'
            else:
                success_message = f'{spare.name} replacement request updated for admin approval.'
        else:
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
            redirect_url = build_client_product_detail_url(client_product.id)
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
                redirect_url=redirect_url,
            )
            if action == 'accept':
                create_replacement_whatsapp_notification(
                    client_product=client_product,
                    spare=spare,
                    next_due_date=updated_state['due_date'],
                    note=note,
                    redirect_url=redirect_url,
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
            redirect_url = build_admin_edit_client_url(
                client_id=client_product.client_id,
                assignment_id=client_product.id,
                maintenance_filter=(
                    'approval_pending'
                    if action == 'accept'
                    else 'denied'
                ),
            )
            if action == 'accept':
                dedupe_key = f'spare-approval:{client_product.id}:{spare.id}'
                for admin in admin_users:
                    notification = (
                        Notification.objects.filter(user=admin, dedupe_key=dedupe_key)
                        .first()
                        or Notification.objects.filter(
                            user=admin,
                            title=title,
                            notification_type='spare_change',
                            redirect_url=redirect_url,
                        )
                        .order_by('-created_at')
                        .first()
                    )
                    if notification is None:
                        Notification.objects.create(
                            user=admin,
                            title=title,
                            message=body,
                            notification_type='spare_change',
                            redirect_url=redirect_url,
                            dedupe_key=dedupe_key,
                        )
                    else:
                        notification.title = title
                        notification.message = body
                        notification.notification_type = 'spare_change'
                        notification.redirect_url = redirect_url
                        notification.dedupe_key = dedupe_key
                        notification.is_read = False
                        notification.save(
                            update_fields=[
                                'title',
                                'message',
                                'notification_type',
                                'redirect_url',
                                'dedupe_key',
                                'is_read',
                            ]
                        )
            else:
                Notification.objects.bulk_create(
                    [
                        Notification(
                            user=admin,
                            title=title,
                            message=body,
                            notification_type='spare_change',
                            redirect_url=redirect_url,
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

    if request.method == 'POST':
        editing_spare = None
        try:
            template_payload = _build_spare_template_payload(
                request.POST.get('spare_name'),
                request.POST.get('spare_duration_key'),
                custom_days=request.POST.get('spare_custom_days'),
                duration_value=request.POST.get('spare_duration_value'),
                duration_unit=request.POST.get('spare_duration_unit'),
            )
            raw_template_id = str(request.POST.get('spare_template_id') or '').strip()
            if raw_template_id:
                if not raw_template_id.isdigit():
                    raise ValidationError(
                        {'spare_name': ['Invalid spare item selected for editing.']}
                    )
                editing_spare = SpareTemplate.objects.filter(id=int(raw_template_id)).first()
                if editing_spare is None:
                    raise ValidationError(
                        {
                            'spare_name': [
                                'The spare item you are trying to edit no longer exists.'
                            ]
                        }
                    )
                updated = _update_spare_template_and_linked_spares(
                    editing_spare,
                    template_payload,
                )
            else:
                template, created = SpareTemplate.objects.get_or_create(**template_payload)
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(
                request,
                'admin/all_products.html',
                _build_all_products_context(request, editing_spare=editing_spare),
            )
        else:
            if raw_template_id:
                if updated:
                    messages.success(
                        request,
                        f'{editing_spare.name} updated in the spare library.',
                    )
                else:
                    messages.info(
                        request,
                        f'No changes were needed for {editing_spare.name}.',
                    )
            else:
                if created:
                    messages.success(
                        request,
                        f'{template.name} added to the spare library.',
                    )
                else:
                    messages.info(
                        request,
                        f'{template.name} is already available in the spare library.',
                    )
        return redirect('all_products')

    return render(
        request,
        'admin/all_products.html',
        _build_all_products_context(request),
    )
