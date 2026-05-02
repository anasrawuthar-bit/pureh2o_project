from datetime import datetime, time

from django.utils import timezone
from django.utils.dateparse import parse_date

WARRANTY_PERIOD_UNITS = {'months', 'years'}


def parse_assignment_datetime(raw_value):
    cleaned_value = (raw_value or '').strip()
    if not cleaned_value:
        return timezone.now()

    selected_date = parse_date(cleaned_value)
    if selected_date is None:
        return None

    return timezone.make_aware(
        datetime.combine(selected_date, time.min),
        timezone.get_current_timezone(),
    )


def parse_warranty_payload(data):
    warranty_enabled = str(data.get('warranty_enabled') or '').lower() in {
        '1',
        'true',
        'yes',
        'on',
    }
    if not warranty_enabled:
        return {
            'warranty_start_date': None,
            'warranty_period_value': None,
            'warranty_period_unit': '',
        }, {}

    errors = {}
    warranty_start_date = parse_date((data.get('warranty_start_date') or '').strip())
    if warranty_start_date is None:
        errors['warranty_start_date'] = ['Choose a valid warranty start date.']

    try:
        warranty_period_value = int(str(data.get('warranty_period_value') or '').strip())
    except (TypeError, ValueError):
        warranty_period_value = 0
    if warranty_period_value < 1 or warranty_period_value > 120:
        errors['warranty_period_value'] = ['Warranty period must be between 1 and 120.']

    warranty_period_unit = (data.get('warranty_period_unit') or '').strip().lower()
    if warranty_period_unit not in WARRANTY_PERIOD_UNITS:
        errors['warranty_period_unit'] = ['Choose months or years for warranty period.']

    if errors:
        return None, errors

    return {
        'warranty_start_date': warranty_start_date,
        'warranty_period_value': warranty_period_value,
        'warranty_period_unit': warranty_period_unit,
    }, {}
