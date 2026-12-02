import json
import re
from decimal import Decimal, InvalidOperation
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
from accounts.support_utils import get_support_contact_data
from accounts.whatsapp_messages import (
    add_admin_whatsapp_warning,
    render_whatsapp_assignment_message,
    render_whatsapp_replacement_message,
    send_whatsapp_message_if_enabled,
)
from notifications.models import Notification
from notifications.redirects import (
    build_admin_edit_client_url,
    build_client_dashboard_url,
    build_client_product_detail_url,
)

from .assignment_utils import parse_assignment_datetime, parse_warranty_payload
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .models import (
    ClientProduct,
    ClientProductWarrantyItem,
    ClientProductWarrantyReplacement,
    ClientSpareSchedule,
    Product,
    ProductVariant,
    ProductWarrantyComponent,
    Spare,
    SpareHistory,
    SpareTemplate,
    Technician,
    ServiceRecord,
    ServiceType,
    add_warranty_period,
)
from .serializers import (
    ClientProductSerializer,
    ClientProductWarrantyItemSerializer,
    ClientSpareScheduleSerializer,
    ProductSerializer,
    ProductVariantSerializer,
    ProductWarrantyComponentSerializer,
    SpareHistorySerializer,
    SpareTemplateSerializer,
    TechnicianSerializer,
    ServiceRecordSerializer,
    ServiceTypeSerializer,
)
from .spare_utils import REPLACEMENT_WINDOW_DAYS, resolve_spare_schedule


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


def _absolute_route_url(request, route_name):
    return request.build_absolute_uri(reverse(route_name))


def _send_product_assignment_whatsapp(request, client_product):
    support_data = get_support_contact_data()
    message = render_whatsapp_assignment_message(
        client_name=client_product.client.username,
        company_name=support_data.get('company_name', 'Pure H2O'),
        product_name=client_product.product.name,
        web_login_url=_absolute_route_url(request, 'login'),
        android_app_url=_absolute_route_url(request, 'android_app_download'),
        client_dashboard_url=_absolute_route_url(request, 'client_dashboard'),
        support_phone=support_data.get('support_phone', ''),
    )
    return send_whatsapp_message_if_enabled(
        phone=client_product.client.phone,
        message_type='assignment',
        message=message,
    )


def _send_spare_replacement_whatsapp(
    *,
    client_product,
    spare,
    replacement_date,
    next_due_date,
):
    support_data = get_support_contact_data()
    message = render_whatsapp_replacement_message(
        client_name=client_product.client.username,
        company_name=support_data.get('company_name', 'Pure H2O'),
        spare_name=spare.name,
        product_name=client_product.product.name,
        replacement_date=replacement_date.strftime('%b %d, %Y') if replacement_date else '',
        next_due_date=next_due_date.strftime('%b %d, %Y') if next_due_date else '',
        support_phone=support_data.get('support_phone', ''),
    )
    return send_whatsapp_message_if_enabled(
        phone=client_product.client.phone,
        message_type='replacement',
        message=message,
    )


def _replacement_date_validation_error(*, replacement_date, due_date, today):
    earliest_replacement_date = due_date - timedelta(days=REPLACEMENT_WINDOW_DAYS)
    if due_date > today + timedelta(days=REPLACEMENT_WINDOW_DAYS):
        return f'Replacement can be marked only within {REPLACEMENT_WINDOW_DAYS} days before the due date.'
    if replacement_date > today:
        return 'Replacement date cannot be in the future.'
    if replacement_date < earliest_replacement_date:
        return f'Replacement date cannot be earlier than {REPLACEMENT_WINDOW_DAYS} days before the due date.'
    return ''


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
    return redirect(f"{reverse('all_products')}?tab=spares")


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


def _warranty_period_form_label(value, unit):
    unit_label = 'Year' if unit == 'years' else 'Month'
    suffix = '' if int(value or 0) == 1 else 's'
    return f'{value} {unit_label}{suffix}'


def _raw_warranty_component_rows_from_post(request):
    keys = request.POST.getlist('warranty_component_key')
    ids = request.POST.getlist('warranty_component_id')
    names = request.POST.getlist('warranty_component_name')
    period_values = request.POST.getlist('warranty_component_period_value')
    period_units = request.POST.getlist('warranty_component_period_unit')
    included_keys = set(request.POST.getlist('warranty_component_include_by_default'))
    total_rows = max(
        len(keys),
        len(ids),
        len(names),
        len(period_values),
        len(period_units),
    )
    rows = []

    for index in range(total_rows):
        key = (
            keys[index].strip()
            if index < len(keys) and keys[index]
            else f'row-{index}'
        )
        row = {
            'key': key,
            'id': ids[index].strip() if index < len(ids) and ids[index] else '',
            'name': names[index].strip() if index < len(names) and names[index] else '',
            'warranty_period_value': (
                period_values[index].strip()
                if index < len(period_values) and period_values[index]
                else ''
            ),
            'warranty_period_unit': (
                period_units[index].strip()
                if index < len(period_units) and period_units[index]
                else 'months'
            ),
            'include_by_default': key in included_keys,
        }
        if row['id'] or row['name'] or row['warranty_period_value']:
            rows.append(row)

    return rows


def _product_warranty_component_rows(product):
    if not product:
        return []
    return [
        {
            'key': f'existing-{component.id}',
            'id': str(component.id),
            'name': component.name,
            'warranty_period_value': str(component.warranty_period_value),
            'warranty_period_unit': component.warranty_period_unit,
            'include_by_default': component.include_by_default,
        }
        for component in product.warranty_components.all()
    ]


def _parse_warranty_component_rows_from_post(request):
    rows = []
    seen_names = set()
    errors = []

    for index, row in enumerate(_raw_warranty_component_rows_from_post(request), start=1):
        component_id = None
        if row['id']:
            if not row['id'].isdigit():
                errors.append(f'Warranty component row {index} has an invalid id.')
            else:
                component_id = int(row['id'])

        name = row['name'].strip()
        if not name:
            errors.append(f'Warranty component row {index} needs a component name.')

        name_key = name.casefold()
        if name_key and name_key in seen_names:
            errors.append(f'Warranty component "{name}" is duplicated.')
        seen_names.add(name_key)

        try:
            period_value = int(str(row['warranty_period_value'] or '').strip())
        except (TypeError, ValueError):
            period_value = 0
        if period_value < 1 or period_value > 120:
            errors.append(
                f'Warranty period for "{name or "component"}" must be between 1 and 120.'
            )

        period_unit = row['warranty_period_unit'].strip().lower()
        if period_unit not in {'months', 'years'}:
            errors.append(f'Choose months or years for "{name or "component"}".')

        rows.append(
            {
                'id': component_id,
                'name': name,
                'warranty_period_value': period_value,
                'warranty_period_unit': period_unit,
                'include_by_default': row['include_by_default'],
            }
        )

    if errors:
        raise ValidationError({'warranty_components': errors})
    return rows


def _sync_product_warranty_components(product, rows):
    existing_components = list(
        product.warranty_components.all().prefetch_related('client_items')
    )
    existing_by_id = {component.id: component for component in existing_components}
    kept_component_ids = set()
    blocked_removals = []

    for row in rows:
        component = existing_by_id.get(row['id']) if row.get('id') else None
        if component is None:
            component = ProductWarrantyComponent(product=product)

        component.name = row['name']
        component.warranty_period_value = row['warranty_period_value']
        component.warranty_period_unit = row['warranty_period_unit']
        component.include_by_default = row['include_by_default']
        component.save()
        kept_component_ids.add(component.id)

    for component in existing_components:
        if component.id in kept_component_ids:
            continue
        if component.client_items.exists():
            component.include_by_default = False
            component.save(update_fields=['include_by_default'])
            blocked_removals.append(component.name)
        else:
            component.delete()

    return blocked_removals


def _normalize_variant_color_code(raw_color):
    color = (raw_color or '#FFFFFF').strip()
    if color and not color.startswith('#'):
        color = f'#{color}'
    color = color.upper()
    if not re.fullmatch(r'#[0-9A-F]{6}', color):
        raise ValidationError({'variants': ['Use hex color codes like #0EA5E9.']})
    return color


def _raw_product_variant_rows_from_post(request, product=None):
    keys = request.POST.getlist('variant_key')
    ids = request.POST.getlist('variant_id')
    names = request.POST.getlist('variant_name')
    active_keys = set(request.POST.getlist('variant_is_active'))
    total_rows = max(len(keys), len(ids), len(names))
    rows = []
    existing_by_id = {}
    if product is not None:
        existing_by_id = {str(variant.id): variant for variant in product.variants.all()}

    for index in range(total_rows):
        key = (
            keys[index].strip()
            if index < len(keys) and keys[index]
            else f'variant-row-{index}'
        )
        variant_id = ids[index].strip() if index < len(ids) and ids[index] else ''
        existing_variant = existing_by_id.get(variant_id)
        row = {
            'key': key,
            'id': variant_id,
            'name': names[index].strip() if index < len(names) and names[index] else '',
            'color_code': '#FFFFFF',
            'sku': existing_variant.sku if existing_variant else '',
            'is_active': key in active_keys,
            'image': request.FILES.get(f'variant_image_{key}'),
            'image_url': (
                existing_variant.image.url
                if existing_variant and existing_variant.image
                else ''
            ),
        }
        if row['id'] or row['name'] or row['image']:
            rows.append(row)

    return rows


def _blank_product_variant_row(key='new-1'):
    return {
        'key': key,
        'id': '',
        'name': '',
        'color_code': '#FFFFFF',
        'sku': '',
        'is_active': True,
        'image_url': '',
    }


def _product_variant_rows_with_blank(rows):
    rows = list(rows)
    rows.append(_blank_product_variant_row(f'new-{len(rows) + 1}'))
    return rows


def _product_variant_rows(product):
    if not product:
        return []
    return [
        {
            'key': f'existing-{variant.id}',
            'id': str(variant.id),
            'name': variant.name,
            'color_code': variant.color_code,
            'sku': variant.sku,
            'is_active': variant.is_active,
            'image_url': variant.image.url if variant.image else '',
        }
        for variant in product.variants.all()
    ]


def _parse_product_variant_rows_from_post(request, product=None, require_variant=False):
    rows = []
    seen_names = set()
    errors = []
    existing_by_id = {}
    if product is not None:
        existing_by_id = {variant.id: variant for variant in product.variants.all()}

    raw_rows = _raw_product_variant_rows_from_post(request, product=product)
    if require_variant and not raw_rows:
        errors.append('Add at least one color name and photo.')

    for index, row in enumerate(raw_rows, start=1):
        variant_id = None
        if row['id']:
            if not row['id'].isdigit():
                errors.append(f'Variant row {index} has an invalid id.')
            else:
                variant_id = int(row['id'])

        name = row['name'].strip()
        if not name:
            errors.append(f'Variant row {index} needs a color name.')

        name_key = name.casefold()
        if name_key and name_key in seen_names:
            errors.append(f'Variant "{name}" is duplicated.')
        seen_names.add(name_key)

        existing_variant = existing_by_id.get(variant_id)
        if (
            require_variant
            and not row.get('image')
            and not (existing_variant and existing_variant.image)
        ):
            errors.append(f'Add a photo for "{name or "this color"}".')

        rows.append(
            {
                'id': variant_id,
                'name': name,
                'color_code': '#FFFFFF',
                'sku': '',
                'is_active': row['is_active'],
                'image': row['image'],
            }
        )

    if errors:
        raise ValidationError({'variants': errors})
    if require_variant and not any(row['is_active'] for row in rows):
        raise ValidationError({'variants': ['Keep at least one color/photo available for assignment.']})
    return rows


def _sync_product_variants(product, rows):
    existing_variants = list(product.variants.all().prefetch_related('client_assignments'))
    existing_by_id = {variant.id: variant for variant in existing_variants}
    kept_variant_ids = set()
    blocked_removals = []

    for row in rows:
        variant = existing_by_id.get(row['id']) if row.get('id') else None
        if variant is None:
            variant = ProductVariant(product=product)

        variant.name = row['name']
        variant.color_code = row['color_code']
        variant.sku = row['sku']
        variant.is_active = row['is_active']
        if row.get('image'):
            variant.image = row['image']
        variant.save()
        kept_variant_ids.add(variant.id)

    for variant in existing_variants:
        if variant.id in kept_variant_ids:
            continue
        if variant.client_assignments.exists():
            variant.is_active = False
            variant.save(update_fields=['is_active'])
            blocked_removals.append(variant.name)
        else:
            variant.delete()

    return blocked_removals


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
            (
                item
                for item in active_variants
                if item.id == int(raw_variant_id)
            ),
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


def _create_warranty_items_for_assignment(client_product, data, warranty_payload):
    if str(data.get('warranty_enabled') or '').lower() not in {'1', 'true', 'yes', 'on'}:
        return []

    product = client_product.product
    start_date = (
        warranty_payload.get('warranty_start_date')
        if warranty_payload
        else None
    ) or client_product.assigned_date.date()
    selected_component_ids = _coerce_template_ids(data.getlist('warranty_component_ids'))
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


def _replacement_coverage_source(replacement_type):
    return {
        'under_warranty': 'under_warranty_replacement',
        'out_of_warranty': 'out_of_warranty_replacement',
        'goodwill': 'goodwill_replacement',
    }.get(replacement_type, 'out_of_warranty_replacement')


def _parse_money_amount(raw_amount):
    cleaned = str(raw_amount or '').strip()
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        raise ValidationError({'amount': ['Enter a valid replacement amount.']})
    if amount < 0:
        raise ValidationError({'amount': ['Replacement amount cannot be negative.']})
    return amount


def _replace_warranty_item(*, item, actor, data):
    replacement_date = parse_date((data.get('replacement_date') or '').strip())
    if replacement_date is None:
        raise ValidationError({'replacement_date': ['Choose a valid replacement date.']})
    today = timezone.localdate()
    if replacement_date > today:
        raise ValidationError({'replacement_date': ['Replacement date cannot be in the future.']})
    if replacement_date < item.warranty_start_date:
        raise ValidationError(
            {'replacement_date': ['Replacement date cannot be before warranty start date.']}
        )

    replacement_type = (data.get('replacement_type') or '').strip()
    if replacement_type not in {'under_warranty', 'out_of_warranty', 'goodwill'}:
        raise ValidationError({'replacement_type': ['Choose a valid replacement type.']})
    if replacement_type == 'under_warranty' and not item.is_warranty_active:
        raise ValidationError(
            {
                'replacement_type': [
                    'This component warranty is expired. Use out-of-warranty or goodwill replacement.'
                ]
            }
        )

    warranty_policy = (data.get('warranty_policy') or '').strip()
    if warranty_policy not in {'remaining', 'full', 'custom', 'none'}:
        raise ValidationError({'warranty_policy': ['Choose a valid warranty policy.']})

    note = (data.get('note') or '').strip()
    amount = _parse_money_amount(data.get('amount'))
    new_start_date = replacement_date
    new_period_value = None
    new_period_unit = ''
    end_override = None

    if warranty_policy == 'remaining':
        if item.warranty_end_date and item.warranty_end_date >= replacement_date:
            end_override = item.warranty_end_date
        else:
            warranty_policy = 'none'
    elif warranty_policy == 'full':
        new_period_value = (
            item.warranty_period_value
            or getattr(item.source_component, 'warranty_period_value', None)
        )
        new_period_unit = (
            item.warranty_period_unit
            or getattr(item.source_component, 'warranty_period_unit', '')
        )
    elif warranty_policy == 'custom':
        try:
            new_period_value = int(str(data.get('new_warranty_period_value') or '').strip())
        except (TypeError, ValueError):
            new_period_value = 0
        new_period_unit = (data.get('new_warranty_period_unit') or '').strip().lower()
        if new_period_value < 1 or new_period_value > 120:
            raise ValidationError(
                {'new_warranty_period_value': ['Warranty period must be between 1 and 120.']}
            )
        if new_period_unit not in {'months', 'years'}:
            raise ValidationError(
                {'new_warranty_period_unit': ['Choose months or years for new warranty.']}
            )

    with transaction.atomic():
        item.replaced_at = timezone.now()
        item.replaced_on = replacement_date
        item.replacement_note = note
        item.save(update_fields=['replaced_at', 'replaced_on', 'replacement_note'])

        new_item = ClientProductWarrantyItem.objects.create(
            client_product=item.client_product,
            source_component=item.source_component,
            replacement_of=item,
            name=item.name,
            warranty_start_date=new_start_date,
            warranty_period_value=new_period_value,
            warranty_period_unit=new_period_unit,
            warranty_end_date_override=end_override,
            coverage_source=_replacement_coverage_source(replacement_type),
            replacement_note=note,
        )
        replacement = ClientProductWarrantyReplacement.objects.create(
            client_product=item.client_product,
            old_item=item,
            new_item=new_item,
            actor=actor,
            replacement_type=replacement_type,
            warranty_policy=warranty_policy,
            replacement_date=replacement_date,
            new_warranty_start_date=new_start_date,
            new_warranty_period_value=new_period_value,
            new_warranty_period_unit=new_period_unit,
            amount=amount,
            note=note,
        )

    return replacement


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


def _build_spare_template_payload_from_api_spare(spare_data):
    if not isinstance(spare_data, dict):
        raise ValidationError({'spares': ['Each spare must be an object.']})

    name = (spare_data.get('name') or spare_data.get('spare_name') or '').strip()
    duration = (spare_data.get('duration') or '').strip()
    raw_duration_days = spare_data.get('duration_days')
    try:
        duration_days = int(raw_duration_days)
    except (TypeError, ValueError):
        duration_days = 0

    if not name:
        raise ValidationError({'spares': ['Spare name is required.']})
    if not duration:
        duration = f'{duration_days} day(s)' if duration_days > 0 else ''
    if duration_days <= 0:
        raise ValidationError({'spares': ['Spare duration days must be greater than 0.']})

    return {
        'name': name,
        'duration': duration,
        'duration_days': duration_days,
    }


def _get_or_create_spare_template_from_payload(template_payload):
    existing = SpareTemplate.objects.filter(
        name__iexact=template_payload['name'],
        duration__iexact=template_payload['duration'],
        duration_days=template_payload['duration_days'],
    ).first()
    if existing is not None:
        return existing
    return SpareTemplate.objects.create(**template_payload)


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
        'warranty_component_rows': (
            _raw_warranty_component_rows_from_post(request)
            if request.method == 'POST'
            else _product_warranty_component_rows(product)
        ),
        'variant_rows': (
            _product_variant_rows_with_blank(
                _raw_product_variant_rows_from_post(request, product=product)
            )
            if request.method == 'POST'
            else (
                _product_variant_rows_with_blank(_product_variant_rows(product))
                if product
                else [_blank_product_variant_row()]
            )
        ),
    }


def _reusable_warranty_component_presets():
    presets = []
    seen_names = set()
    for component in ProductWarrantyComponent.objects.order_by('-id'):
        name = component.name.strip()
        key = name.casefold()
        if not key or key in seen_names:
            continue
        seen_names.add(key)
        presets.append(
            {
                'name': name,
                'warranty_period_value': str(component.warranty_period_value),
                'warranty_period_unit': component.warranty_period_unit,
                'include_by_default': component.include_by_default,
            }
        )
    presets.sort(key=lambda item: item['name'].casefold())
    return presets


def _build_product_form_context(request, product=None, initial_step=0):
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
        'warranty_component_rows': form_state['warranty_component_rows'],
        'reusable_warranty_components': _reusable_warranty_component_presets(),
        'variant_rows': form_state['variant_rows'],
        'spare_templates': SpareTemplate.objects.all(),
        'spare_duration_presets': SPARE_DURATION_PRESETS,
        'initial_step': initial_step,
    }


def _step_index_for_product_validation_error(exc):
    detail = getattr(exc, 'detail', None)
    if isinstance(detail, dict):
        if 'product' in detail:
            return 0
        if 'spares' in detail or 'spare' in detail:
            return 1
        if 'variants' in detail:
            return 2
        if 'warranty_components' in detail:
            return 3
    return 0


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
        .prefetch_related('spares__template', 'variants')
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
        'spare_tab': request.method == 'POST' or bool(editing_spare) or request.GET.get('tab') == 'spares',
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
    warranty_components = _parse_warranty_component_rows_from_post(request)
    variants = _parse_product_variant_rows_from_post(
        request,
        product=product,
        require_variant=product is None,
    )

    return {
        'name': name,
        'description': description,
        'image': image,
        'selected_templates': selected_templates,
        'warranty_components': warranty_components,
        'variants': variants,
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
        ClientProduct.objects.select_related('client', 'product', 'variant')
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
class SpareTemplateViewSet(viewsets.ModelViewSet):
    queryset = SpareTemplate.objects.all().order_by('name', 'duration_days', 'id')
    serializer_class = SpareTemplateSerializer
    permission_classes = [permissions.IsAuthenticated]

    def _deny_if_not_admin(self, request):
        if getattr(request.user, 'role', None) == 'admin':
            return None
        return Response(
            {'detail': 'Only admin users can manage spare library items.'},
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

        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        template_payload = {
            'name': serializer.validated_data.get('name', instance.name),
            'duration': serializer.validated_data.get('duration', instance.duration),
            'duration_days': serializer.validated_data.get(
                'duration_days',
                instance.duration_days,
            ),
        }
        _update_spare_template_and_linked_spares(instance, template_payload)
        instance.refresh_from_db()
        return Response(self.get_serializer(instance).data)

    def partial_update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied

        instance = self.get_object()
        if Product.objects.filter(spares__template=instance).exists():
            return Response(
                {
                    'detail': (
                        'This spare is used by one or more products. '
                        'Remove it from those products before deleting it.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class TechnicianViewSet(viewsets.ModelViewSet):
    serializer_class = TechnicianSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = Technician.objects.all().order_by('name')
        if getattr(self.request.user, 'role', None) != 'admin':
            queryset = queryset.filter(is_active=True)
        return queryset

    def create(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) != 'admin':
            return Response({'detail': 'Only admin can add technicians.'}, status=status.HTTP_403_FORBIDDEN)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) != 'admin':
            return Response({'detail': 'Only admin can edit technicians.'}, status=status.HTTP_403_FORBIDDEN)
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) != 'admin':
            return Response({'detail': 'Only admin can delete technicians.'}, status=status.HTTP_403_FORBIDDEN)
        return super().destroy(request, *args, **kwargs)


class ServiceRecordViewSet(viewsets.ModelViewSet):
    serializer_class = ServiceRecordSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = ServiceRecord.objects.select_related('client', 'client_product__product', 'technician').order_by('-scheduled_date', '-created_at')
        if getattr(self.request.user, 'role', None) == 'admin':
            client_id = self.request.query_params.get('client_id')
            if client_id:
                queryset = queryset.filter(client_id=client_id)
            technician_id = self.request.query_params.get('technician_id')
            if technician_id:
                queryset = queryset.filter(technician_id=technician_id)
            status_param = self.request.query_params.get('status')
            if status_param:
                queryset = queryset.filter(status=status_param)
            return queryset
        return queryset.filter(client=self.request.user)

    def perform_create(self, serializer):
        if getattr(self.request.user, 'role', None) != 'admin':
            serializer.save(client=self.request.user, status='pending', payment_status='pending')
        else:
            serializer.save()

    def update(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) != 'admin':
            return Response({'detail': 'Only admin can update service records.'}, status=status.HTTP_403_FORBIDDEN)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) != 'admin':
            return Response({'detail': 'Only admin can update service records.'}, status=status.HTTP_403_FORBIDDEN)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if getattr(request.user, 'role', None) != 'admin':
            return Response({'detail': 'Only admin can delete service records.'}, status=status.HTTP_403_FORBIDDEN)
        return super().destroy(request, *args, **kwargs)


class ServiceTypeViewSet(viewsets.ModelViewSet):
    queryset = ServiceType.objects.all().order_by('name')
    serializer_class = ServiceTypeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def _deny_if_not_admin(self, request):
        if getattr(request.user, 'role', None) == 'admin':
            return None
        return Response({'detail': 'Only admin users can manage service types.'}, status=status.HTTP_403_FORBIDDEN)

    def create(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        name = str(request.data.get('name') or '').strip()
        if not name:
            return Response({'name': ['Service type name is required.']}, status=status.HTTP_400_BAD_REQUEST)
        obj, created = ServiceType.objects.get_or_create(name__iexact=name, defaults={'name': name})
        return Response(
            {**self.get_serializer(obj).data, 'created': created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def update(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        return super().destroy(request, *args, **kwargs)


class ProductViewSet(viewsets.ModelViewSet):
    queryset = (
        Product.objects.all()
        .prefetch_related('spares', 'variants', 'warranty_components')
        .order_by('-created_at')
    )
    serializer_class = ProductSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def _is_admin(self, request):
        return request.user.is_authenticated and getattr(request.user, 'role', None) == 'admin'

    def _list_field_values(self, request, field):
        if hasattr(request.data, 'getlist'):
            values = [
                item
                for item in request.data.getlist(field)
                if str(item or '').strip()
            ]
            if values:
                return values

        raw_value = request.data.get(field)
        if raw_value in [None, '']:
            return []
        if isinstance(raw_value, list):
            return raw_value
        return [raw_value]

    def _json_array_field(self, request, field):
        raw_value = request.data.get(field)
        if raw_value in [None, '']:
            return None
        if isinstance(raw_value, list):
            return raw_value
        try:
            parsed = json.loads(raw_value)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValidationError({field: ['Invalid JSON format.']}) from exc
        if not isinstance(parsed, list):
            raise ValidationError({field: ['Expected a JSON array.']})
        return parsed

    def _selected_templates_from_request(self, request, partial=False):
        selected_template_ids = []
        has_template_input = False

        template_ids_json = self._json_array_field(request, 'spare_template_ids_json')
        if template_ids_json is not None:
            selected_template_ids.extend(_coerce_template_ids(template_ids_json))
            has_template_input = True

        template_id_values = self._list_field_values(request, 'spare_template_ids')
        if template_id_values:
            selected_template_ids.extend(_coerce_template_ids(template_id_values))
            has_template_input = True

        raw_spares = None
        if isinstance(request.data.get('spares'), list):
            raw_spares = request.data.get('spares')
        else:
            raw_spares = self._json_array_field(request, 'spares_json')

        has_spare_input = raw_spares is not None
        if raw_spares is None:
            raw_spares = []

        if partial and not has_template_input and not has_spare_input:
            return None

        selected_templates = _resolve_spare_templates(selected_template_ids, [])
        seen_template_ids = {template.id for template in selected_templates}

        for spare_data in raw_spares:
            template_payload = _build_spare_template_payload_from_api_spare(spare_data)
            template = _get_or_create_spare_template_from_payload(template_payload)
            if template.id in seen_template_ids:
                continue
            selected_templates.append(template)
            seen_template_ids.add(template.id)

        return selected_templates

    def _normalize_warranty_component_api_rows(self, raw_rows):
        rows = []
        seen_names = set()
        for entry in raw_rows:
            if not isinstance(entry, dict):
                raise ValidationError({'warranty_components': ['Invalid component item format.']})
            name = str(entry.get('name') or '').strip()
            if not name:
                continue
            key = name.lower()
            if key in seen_names:
                raise ValidationError({'warranty_components': [f'Duplicate covered part: {name}.']})
            seen_names.add(key)
            try:
                period_value = int(entry.get('warranty_period_value') or 0)
            except (TypeError, ValueError):
                period_value = 0
            if period_value < 1 or period_value > 120:
                raise ValidationError({'warranty_components': [f'Period for {name} must be between 1 and 120.']})
            period_unit = str(entry.get('warranty_period_unit') or 'years').strip().lower()
            if period_unit not in {'months', 'years'}:
                raise ValidationError({'warranty_components': [f'Unit for {name} must be months or years.']})
            raw_id = entry.get('id')
            parsed_id = int(raw_id) if str(raw_id or '').isdigit() else None
            rows.append({
                'id': parsed_id,
                'name': name,
                'warranty_period_value': period_value,
                'warranty_period_unit': period_unit,
                'include_by_default': bool(entry.get('include_by_default', True)),
            })
        return rows

    def _warranty_components_from_request(self, request, partial=False):
        raw_components = None
        if isinstance(request.data.get('warranty_components'), list):
            raw_components = request.data.get('warranty_components')
        else:
            raw_components = self._json_array_field(request, 'warranty_components_json')
        if raw_components is None:
            return None if partial else []
        return self._normalize_warranty_component_api_rows(raw_components)

    def _build_payload(self, request, partial=False):
        payload = {}

        for field in ['name', 'description']:
            if field in request.data:
                payload[field] = request.data.get(field)

        if 'image' in request.FILES:
            payload['image'] = request.FILES['image']

        return (
            payload,
            self._selected_templates_from_request(request, partial=partial),
            self._warranty_components_from_request(request, partial=partial),
        )

    def create(self, request, *args, **kwargs):
        if not self._is_admin(request):
            return Response(
                {'detail': 'Only admin users can create products.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        payload, selected_templates, component_rows = self._build_payload(request, partial=False)
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        if selected_templates is not None:
            _sync_product_spares_from_templates(serializer.instance, selected_templates)
        if component_rows is not None:
            _sync_product_warranty_components(serializer.instance, component_rows)
        response_data = self.get_serializer(serializer.instance).data
        headers = self.get_success_headers(response_data)
        return Response(response_data, status=status.HTTP_201_CREATED, headers=headers)

    def update(self, request, *args, **kwargs):
        if not self._is_admin(request):
            return Response(
                {'detail': 'Only admin users can update products.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        payload, selected_templates, component_rows = self._build_payload(request, partial=partial)
        serializer = self.get_serializer(instance, data=payload, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        blocked_removals = []
        blocked_component_removals = []
        if selected_templates is not None:
            blocked_removals = _sync_product_spares_from_templates(
                serializer.instance,
                selected_templates,
            )
        if component_rows is not None:
            blocked_component_removals = _sync_product_warranty_components(
                serializer.instance,
                component_rows,
            )
        response_data = self.get_serializer(serializer.instance).data
        if blocked_removals:
            response_data['spare_removal_warning'] = (
                'These spare items still have client maintenance history and were kept: '
                + ', '.join(dict.fromkeys(blocked_removals))
            )
        if blocked_component_removals:
            response_data['warranty_removal_warning'] = (
                'These covered warranty parts are used in active client records and were kept: '
                + ', '.join(dict.fromkeys(blocked_component_removals))
            )
        return Response(response_data)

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

    @action(detail=False, methods=['get'], url_path='warranty-presets')
    def warranty_presets(self, request):
        if not self._is_admin(request):
            return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)
        return Response(_reusable_warranty_component_presets())

    @action(detail=True, methods=['get', 'post'], url_path='variants')
    def variants(self, request, pk=None):
        product = self.get_object()
        if request.method == 'GET':
            return Response(ProductVariantSerializer(product.variants.all(), many=True).data)
        if not self._is_admin(request):
            return Response({'detail': 'Only admin users can manage variants.'}, status=status.HTTP_403_FORBIDDEN)

        name = str(request.data.get('name') or '').strip()
        if not name:
            return Response({'name': ['Color / variant name is required.']}, status=status.HTTP_400_BAD_REQUEST)
        if product.variants.filter(name__iexact=name).exists():
            return Response({'name': [f'Variant "{name}" already exists for this product.']}, status=status.HTTP_400_BAD_REQUEST)

        raw_active = str(request.data.get('is_active', 'true')).strip().lower()
        is_active = raw_active not in {'false', '0', 'no'}
        color_code = _normalize_variant_color_code(request.data.get('color_code'))
        variant = ProductVariant.objects.create(
            product=product,
            name=name,
            color_code=color_code,
            sku=str(request.data.get('sku') or '').strip(),
            image=request.FILES.get('image'),
            is_active=is_active,
        )
        return Response(ProductVariantSerializer(variant).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'put', 'delete'], url_path=r'variants/(?P<variant_id>\d+)')
    def variant_detail(self, request, pk=None, variant_id=None):
        product = self.get_object()
        if not self._is_admin(request):
            return Response({'detail': 'Only admin users can manage variants.'}, status=status.HTTP_403_FORBIDDEN)
        variant = get_object_or_404(ProductVariant, id=variant_id, product=product)

        if request.method == 'DELETE':
            if ClientProduct.objects.filter(variant=variant).exists():
                return Response(
                    {'detail': 'This color variant is linked to existing client installations and cannot be deleted.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            variant.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)

        if 'name' in request.data:
            new_name = str(request.data.get('name') or '').strip()
            if not new_name:
                return Response({'name': ['Color / variant name is required.']}, status=status.HTTP_400_BAD_REQUEST)
            if product.variants.filter(name__iexact=new_name).exclude(id=variant.id).exists():
                return Response({'name': [f'Variant "{new_name}" already exists for this product.']}, status=status.HTTP_400_BAD_REQUEST)
            variant.name = new_name
        if 'color_code' in request.data:
            variant.color_code = _normalize_variant_color_code(request.data.get('color_code'))
        if 'sku' in request.data:
            variant.sku = str(request.data.get('sku') or '').strip()
        if 'is_active' in request.data:
            raw_active = str(request.data.get('is_active')).strip().lower()
            variant.is_active = raw_active not in {'false', '0', 'no'}
        if 'image' in request.FILES:
            variant.image = request.FILES['image']
        variant.save()
        return Response(ProductVariantSerializer(variant).data)

    @action(detail=True, methods=['get', 'post', 'put'], url_path='warranty-components')
    def warranty_components(self, request, pk=None):
        product = self.get_object()
        if request.method == 'GET':
            return Response(ProductWarrantyComponentSerializer(product.warranty_components.all(), many=True).data)
        if not self._is_admin(request):
            return Response({'detail': 'Only admin users can manage covered warranty parts.'}, status=status.HTTP_403_FORBIDDEN)
        rows = self._warranty_components_from_request(request, partial=False) or []
        blocked = _sync_product_warranty_components(product, rows)
        return Response({
            'warranty_components': ProductWarrantyComponentSerializer(product.warranty_components.all(), many=True).data,
            'blocked_removals': blocked,
        })

class ClientProductViewSet(viewsets.ModelViewSet):
    serializer_class = ClientProductSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = (
            ClientProduct.objects.select_related('client', 'product', 'variant')
            .prefetch_related('product__spares', 'spare_schedules', 'warranty_items')
            .order_by('-assigned_date')
        )
        if self.request.user.role == 'admin':
            client_id = self.request.query_params.get('client_id')
            if client_id and str(client_id).isdigit():
                queryset = queryset.filter(client_id=int(client_id))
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
            'can_replace': days_left <= REPLACEMENT_WINDOW_DAYS,
            'replacement_window_start': state['due_date'] - timedelta(days=REPLACEMENT_WINDOW_DAYS),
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
                'warranty_items': ClientProductWarrantyItemSerializer(
                    client_product.warranty_items.filter(replaced_at__isnull=True),
                    many=True,
                ).data,
            }
        )

    @action(
        detail=True,
        methods=['post'],
        url_path=r'warranty/(?P<item_id>\d+)/replace',
    )
    def replace_warranty_item(self, request, pk=None, item_id=None):
        denied = self._deny_if_not_admin(request)
        if denied:
            return denied
        client_product = self.get_object()
        item = get_object_or_404(
            ClientProductWarrantyItem,
            id=item_id,
            client_product=client_product,
            replaced_at__isnull=True,
        )
        try:
            replacement = _replace_warranty_item(
                item=item,
                actor=request.user,
                data=request.data,
            )
        except DjangoValidationError as exc:
            error_payload = exc.message_dict if hasattr(exc, 'message_dict') else {'detail': exc.messages}
            return Response(error_payload, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'message': f'{item.name} warranty replacement recorded. New status: {replacement.new_item.warranty_status_label}.',
            'new_item': ClientProductWarrantyItemSerializer(replacement.new_item).data,
        })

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
                {'action': ['Only administrators can decline a spare replacement.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if response_action == 'accept' and not note:
            return Response(
                {'note': ['Technician or company name is required when marking replaced.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        replacement_date = timezone.now().date()
        if response_action == 'accept' and replacement_date_raw:
            replacement_date = parse_date(replacement_date_raw)
            if replacement_date is None:
                return Response(
                    {'replacement_date': ['Expected format YYYY-MM-DD.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        schedule = ClientSpareSchedule.objects.filter(
            client_product=client_product,
            spare=spare,
        ).first()
        current_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
        previous_due_date = current_state['due_date']
        previous_duration_days = current_state['cycle_days']
        if response_action == 'accept':
            validation_error = _replacement_date_validation_error(
                replacement_date=replacement_date,
                due_date=previous_due_date,
                today=timezone.now().date(),
            )
            if validation_error:
                return Response(
                    {'replacement_date': [validation_error]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        if schedule is None:
            schedule = ClientSpareSchedule.objects.create(
                client_product=client_product,
                spare=spare,
            )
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
                cycle_days = current_state['cycle_days']
                schedule.next_due_date = replacement_date + timedelta(days=cycle_days)
                schedule.client_response = 'pending'
                schedule.response_note = ''
                schedule.responded_at = None
                history_action = 'accepted'
                message = 'Spare marked as replaced. Next due date moved forward.'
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
                    message = 'Spare marked as replaced. Next due date moved forward.'
                elif is_admin_actor and response_action == 'deny':
                    message = 'Replacement denied. This stays visible until resolved.'
                else:
                    message = 'Spare marked as replaced. Next due date moved forward.'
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
                    title = 'Spare Replaced'
                    body = (
                        f'{spare.name} ({client_product.product.name}) was marked as replaced.'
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
                    admin_title = 'Spare Replaced by Customer'
                    admin_body = (
                        f'{client_product.client.username} replaced '
                        f'{spare.name} ({client_product.product.name}).'
                        + (f' {note}' if note else '')
                    )
                    admin_redirect = build_admin_edit_client_url(
                        client_id=client_product.client_id,
                        assignment_id=client_product.id,
                    )
                    for admin in admin_users:
                        Notification.objects.create(
                            user=admin,
                            title=admin_title,
                            message=admin_body,
                            notification_type='spare_change',
                            redirect_url=admin_redirect,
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
                        maintenance_filter='denied',
                    )
                    for admin in admin_users:
                        Notification.objects.create(
                            user=admin,
                            title=title,
                            message=body,
                            notification_type='spare_change',
                            redirect_url=redirect_url,
                        )

        if response_action == 'accept':
            _send_spare_replacement_whatsapp(
                client_product=client_product,
                spare=spare,
                replacement_date=replacement_date,
                next_due_date=updated_state['due_date'],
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
            payload = _parse_product_submission(request, require_image=False)
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(
                request,
                'admin/product_form.html',
                _build_product_form_context(
                    request,
                    initial_step=_step_index_for_product_validation_error(exc),
                ),
            )

        product = Product.objects.create(
            name=payload['name'],
            description=payload['description'],
        )
        if payload['image'] is not None:
            product.image = payload['image']
            product.save(update_fields=['image'])
        _sync_product_spares_from_templates(product, payload['selected_templates'])
        _sync_product_warranty_components(product, payload['warranty_components'])
        _sync_product_variants(product, payload['variants'])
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

    product = get_object_or_404(
        Product.objects.prefetch_related('spares', 'variants'),
        id=product_id,
    )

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
                _build_product_form_context(
                    request,
                    product=product,
                    initial_step=_step_index_for_product_validation_error(exc),
                ),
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
        blocked_variant_removals = _sync_product_variants(
            product,
            payload['variants'],
        )
        blocked_warranty_removals = _sync_product_warranty_components(
            product,
            payload['warranty_components'],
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
        if blocked_warranty_removals:
            blocked_components = ', '.join(dict.fromkeys(blocked_warranty_removals))
            messages.warning(
                request,
                (
                    'These warranty components already exist on client assignments and '
                    f'were kept as inactive defaults: {blocked_components}.'
                ),
            )
        if blocked_variant_removals:
            blocked_variants = ', '.join(dict.fromkeys(blocked_variant_removals))
            messages.warning(
                request,
                (
                    'These color variants already exist on client assignments and '
                    f'were kept inactive: {blocked_variants}.'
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
    products = _available_products_for_client(client)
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
        if not product_id:
            messages.error(request, 'Select a product to assign.')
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
                'warranty_component_data_json': json.dumps(_product_warranty_component_payload(products)),
                'variant_data_json': json.dumps(_product_variant_payload(products, client=client)),
                'selected_variant_id': request.POST.get('variant_id'),
                'installation_label': request.POST.get('installation_label'),
                'installation_address': request.POST.get('installation_address'),
                'serial_number': request.POST.get('serial_number'),
            })
        if assignment_datetime is None:
            messages.error(request, 'Choose a valid assigned date.')
            return render(request, 'admin/assign_product.html', {
                'client': client,
                'products': products,
                'next_url': next_url,
                'assignment_date_value': request.POST.get('assigned_date'),
                'selected_product_id': product_id,
                'warranty_component_data_json': json.dumps(_product_warranty_component_payload(products)),
                'variant_data_json': json.dumps(_product_variant_payload(products, client=client)),
                'selected_variant_id': request.POST.get('variant_id'),
                'installation_label': request.POST.get('installation_label'),
                'installation_address': request.POST.get('installation_address'),
                'serial_number': request.POST.get('serial_number'),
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
                'warranty_component_data_json': json.dumps(_product_warranty_component_payload(products)),
                'variant_data_json': json.dumps(_product_variant_payload(products, client=client)),
                'selected_variant_id': request.POST.get('variant_id'),
                'installation_label': request.POST.get('installation_label'),
                'installation_address': request.POST.get('installation_address'),
                'serial_number': request.POST.get('serial_number'),
            })

        product = get_object_or_404(
            Product.objects.prefetch_related('variants', 'warranty_components'),
            id=product_id,
        )
        try:
            variant = _resolve_assignment_variant(product, client, request.POST)
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(request, 'admin/assign_product.html', {
                'client': client,
                'products': products,
                'next_url': next_url,
                'assignment_date_value': request.POST.get('assigned_date'),
                'selected_product_id': product_id,
                'selected_variant_id': request.POST.get('variant_id'),
                'warranty_enabled': request.POST.get('warranty_enabled'),
                'warranty_start_date': request.POST.get('warranty_start_date'),
                'warranty_period_value': request.POST.get('warranty_period_value'),
                'warranty_period_unit': request.POST.get('warranty_period_unit'),
                'warranty_component_data_json': json.dumps(_product_warranty_component_payload(products)),
                'variant_data_json': json.dumps(_product_variant_payload(products, client=client)),
                'installation_label': request.POST.get('installation_label'),
                'installation_address': request.POST.get('installation_address'),
                'serial_number': request.POST.get('serial_number'),
            })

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
                    f'for {client.username} at {installation_payload["installation_label"]}.'
                ),
            )
        else:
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

            whatsapp_result = _send_product_assignment_whatsapp(request, new_assignment)
            add_admin_whatsapp_warning(
                request,
                whatsapp_result,
                f'{new_assignment.assignment_display_name} assignment',
            )
            messages.success(request, f'{new_assignment.assignment_display_name} assigned to {client.username}!')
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
        'warranty_component_data_json': json.dumps(_product_warranty_component_payload(products)),
        'variant_data_json': json.dumps(_product_variant_payload(products, client=client)),
        'installation_label': 'Home',
    })

@login_required
def change_client_product(request, client_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    
    client = get_object_or_404(User, id=client_id)
    products = Product.objects.all().prefetch_related('variants', 'warranty_components')
    current_assignment = (
        ClientProduct.objects.filter(client=client, is_active=True)
        .select_related('product', 'variant')
        .first()
    )
    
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
                'selected_variant_id': request.POST.get('variant_id'),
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
                'selected_variant_id': request.POST.get('variant_id'),
                'warranty_enabled': request.POST.get('warranty_enabled'),
                'warranty_start_date': request.POST.get('warranty_start_date'),
                'warranty_period_value': request.POST.get('warranty_period_value'),
                'warranty_period_unit': request.POST.get('warranty_period_unit'),
            })
        product = get_object_or_404(
            Product.objects.prefetch_related('variants', 'warranty_components'),
            id=product_id,
        )
        try:
            variant = _resolve_assignment_variant(product, client, request.POST)
        except ValidationError as exc:
            _add_validation_messages(request, exc)
            return render(request, 'admin/change_product.html', {
                'client': client,
                'products': products,
                'current_assignment': current_assignment,
                'assignment_date_value': request.POST.get('assigned_date'),
                'selected_product_id': product_id,
                'selected_variant_id': request.POST.get('variant_id'),
                'warranty_enabled': request.POST.get('warranty_enabled'),
                'warranty_start_date': request.POST.get('warranty_start_date'),
                'warranty_period_value': request.POST.get('warranty_period_value'),
                'warranty_period_unit': request.POST.get('warranty_period_unit'),
            })
        
        # Deactivate current assignment
        if current_assignment:
            current_assignment.is_active = False
            current_assignment.save()
        
        # Create new assignment
        assignment_warranty_payload = _assignment_warranty_payload_for_product(
            product,
            request.POST,
            warranty_payload,
        )
        new_assignment = ClientProduct.objects.create(
            client=client,
            product=product,
            variant=variant,
            **_assignment_installation_payload(request.POST),
            assigned_date=assignment_datetime,
            **assignment_warranty_payload,
        )
        _create_warranty_items_for_assignment(
            new_assignment,
            request.POST,
            warranty_payload,
        )

        Notification.objects.create(
            user=client,
            title='Product Assignment Updated',
            message=f'Your product has been changed to {new_assignment.assignment_display_name}.',
            notification_type='maintenance',
            redirect_url=build_client_product_detail_url(new_assignment.id),
        )
        whatsapp_result = _send_product_assignment_whatsapp(request, new_assignment)
        add_admin_whatsapp_warning(
            request,
            whatsapp_result,
            f'{new_assignment.assignment_display_name} assignment',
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
        .select_related('product', 'variant')
        .prefetch_related('product__spares', 'spare_schedules', 'warranty_items')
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
                'can_replace': days_left <= REPLACEMENT_WINDOW_DAYS,
                'replacement_window_start': state['due_date'] - timedelta(days=REPLACEMENT_WINDOW_DAYS),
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
        messages.error(request, 'Only administrators can decline a spare replacement.')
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

    schedule = ClientSpareSchedule.objects.filter(
        client_product=client_product,
        spare=spare,
    ).first()
    current_state = resolve_spare_schedule(client_product, spare, schedule=schedule)
    previous_due_date = current_state['due_date']
    previous_duration_days = current_state['cycle_days']
    if action == 'accept':
        validation_error = _replacement_date_validation_error(
            replacement_date=replacement_date,
            due_date=previous_due_date,
            today=timezone.now().date(),
        )
        if validation_error:
            messages.error(request, validation_error)
            return _redirect_after_web_spare_action(request, client_product)
    if schedule is None:
        schedule = ClientSpareSchedule.objects.create(
            client_product=client_product,
            spare=spare,
        )
    was_waiting_for_approval = (
        schedule.client_response == 'accepted'
        and (
            (not is_admin_actor and action == 'accept')
            or (is_admin_actor and action in {'accept', 'deny'})
        )
    )

    with transaction.atomic():
        if action == 'accept':
            schedule.next_due_date = replacement_date + timedelta(
                days=current_state['cycle_days']
            )
            schedule.client_response = 'pending'
            schedule.response_note = ''
            schedule.responded_at = None
            history_action = 'accepted'
            success_message = f'{spare.name} marked as replaced.'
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
            if action == 'accept':
                success_message = f'{spare.name} marked as replaced.'
            elif is_admin_actor and action == 'deny':
                success_message = f'{spare.name} marked as denied.'
            else:
                success_message = f'{spare.name} marked as replaced.'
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
                title='Spare Replaced' if action == 'accept' else 'Spare Replacement Denied',
                message=(
                    (
                        f'{spare.name} ({client_product.product.name}) was marked as replaced.'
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
        else:
            admin_users = User.objects.filter(role='admin', is_active=True)
            title = (
                'Spare Replaced by Customer'
                if action == 'accept'
                else 'Spare Replacement Denied'
            )
            body = (
                f'{client_product.client.username} '
                + (
                    f'replaced {spare.name} ({client_product.product.name}).'
                    if action == 'accept'
                    else f'denied replacement for {spare.name} ({client_product.product.name}).'
                )
            ) + (f' {note}' if note else '')
            redirect_url = build_admin_edit_client_url(
                client_id=client_product.client_id,
                assignment_id=client_product.id,
                maintenance_filter=('' if action == 'accept' else 'denied'),
            )
            for admin in admin_users:
                Notification.objects.create(
                    user=admin,
                    title=title,
                    message=body,
                    notification_type='spare_change',
                    redirect_url=redirect_url,
                )

    if action == 'accept':
        whatsapp_result = _send_spare_replacement_whatsapp(
            client_product=client_product,
            spare=spare,
            replacement_date=replacement_date,
            next_due_date=updated_state['due_date'],
        )
        add_admin_whatsapp_warning(
            request,
            whatsapp_result,
            f'{spare.name} replacement',
        )

    messages.success(request, success_message)
    return _redirect_after_web_spare_action(request, client_product)


@login_required
def web_replace_warranty_item(request, client_product_id, item_id):
    if request.user.role != 'admin':
        return redirect('client_dashboard')
    if request.method != 'POST':
        return redirect('admin_dashboard')

    client_product = get_object_or_404(
        ClientProduct.objects.select_related('client', 'product'),
        id=client_product_id,
        is_active=True,
    )
    item = get_object_or_404(
        ClientProductWarrantyItem,
        id=item_id,
        client_product=client_product,
        replaced_at__isnull=True,
    )

    try:
        replacement = _replace_warranty_item(
            item=item,
            actor=request.user,
            data=request.POST,
        )
    except ValidationError as exc:
        _add_validation_messages(request, exc)
    else:
        messages.success(
            request,
            (
                f'{item.name} warranty replacement recorded. '
                f'New status: {replacement.new_item.warranty_status_label}.'
            ),
        )

    next_url = (request.POST.get('next') or '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
    ):
        return redirect(next_url)
    return redirect(
        build_admin_edit_client_url(
            client_product.client_id,
            assignment_id=client_product.id,
        )
    )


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
        return redirect(f"{reverse('all_products')}?tab=spares")

    return render(
        request,
        'admin/all_products.html',
        _build_all_products_context(request),
    )
