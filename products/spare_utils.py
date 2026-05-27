from datetime import timedelta

from django.utils import timezone

from .models import ClientSpareSchedule


REPLACEMENT_WINDOW_DAYS = 30


def status_for_days_left(days_left, due_soon_days):
    if days_left < 0:
        return 'overdue'
    if days_left == 0:
        return 'due_today'
    if days_left <= due_soon_days:
        return 'due_soon'
    return 'upcoming'


def get_schedule_map(client_product):
    return {item.spare_id: item for item in client_product.spare_schedules.all()}


def resolve_spare_schedule(client_product, spare, schedule=None, today=None):
    if today is None:
        today = timezone.now().date()
    if schedule is None:
        schedule = ClientSpareSchedule.objects.filter(
            client_product=client_product,
            spare=spare,
        ).first()

    cycle_days = (
        schedule.custom_duration_days
        if schedule and schedule.custom_duration_days
        else spare.duration_days
    )
    cycle_days = max(1, cycle_days)
    duration_label = (
        schedule.custom_duration_label
        if schedule and schedule.custom_duration_label
        else spare.duration
    )

    if schedule and schedule.next_due_date:
        due_date = schedule.next_due_date
    else:
        due_date = client_product.assigned_date.date() + timedelta(days=cycle_days)

    days_left = (due_date - today).days
    cycle_start = due_date - timedelta(days=cycle_days)
    days_elapsed = max(0, (today - cycle_start).days)
    progress_percent = int(min(100, max(0, (days_elapsed / cycle_days) * 100)))

    return {
        'schedule': schedule,
        'cycle_days': cycle_days,
        'duration_label': duration_label,
        'due_date': due_date,
        'days_left': days_left,
        'days_elapsed': days_elapsed,
        'progress_percent': progress_percent,
        'client_response': schedule.client_response if schedule else 'pending',
        'response_note': schedule.response_note if schedule else '',
        'responded_at': schedule.responded_at if schedule else None,
    }
