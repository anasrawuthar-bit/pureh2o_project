from django.utils import timezone

from products.models import ClientProduct
from products.spare_utils import resolve_spare_schedule, status_for_days_left

from .models import Notification
from .redirects import build_admin_edit_client_url, build_client_product_detail_url

SPARE_DUE_SOON_DAYS = 30
SPARE_DASHBOARD_LOOKAHEAD_DAYS = 30


def collect_spare_alerts_for_user(
    user,
    lookahead_days=SPARE_DASHBOARD_LOOKAHEAD_DAYS,
    due_soon_days=None,
):
    if not getattr(user, 'is_authenticated', False):
        return []
    if due_soon_days is None:
        due_soon_days = getattr(user, 'spare_alert_lead_days', SPARE_DUE_SOON_DAYS)

    assignments = (
        ClientProduct.objects.filter(is_active=True)
        .select_related('client', 'product')
        .prefetch_related('product__spares', 'spare_schedules')
        .order_by('assigned_date')
    )
    if getattr(user, 'role', None) != 'admin':
        assignments = assignments.filter(client=user)

    today = timezone.now().date()
    alerts = []

    for assignment in assignments:
        schedule_map = {item.spare_id: item for item in assignment.spare_schedules.all()}
        for spare in assignment.product.spares.all():
            schedule_state = resolve_spare_schedule(
                assignment,
                spare,
                schedule=schedule_map.get(spare.id),
                today=today,
            )
            due_date = schedule_state['due_date']
            days_left = (due_date - today).days
            if days_left > lookahead_days:
                continue

            status = status_for_days_left(days_left, due_soon_days)
            alerts.append(
                {
                    'client': assignment.client,
                    'client_username': assignment.client.username,
                    'product_name': assignment.product.name,
                    'spare_id': spare.id,
                    'spare_name': spare.name,
                    'duration': schedule_state['duration_label'],
                    'duration_days': schedule_state['cycle_days'],
                    'client_product_id': assignment.id,
                    'due_date': due_date,
                    'days_left': days_left,
                    'days_overdue': abs(days_left) if days_left < 0 else 0,
                    'status': status,
                    'client_response': schedule_state['client_response'],
                    'response_note': schedule_state['response_note'],
                    'responded_at': schedule_state['responded_at'],
                }
            )

    alerts.sort(
        key=lambda item: (
            item['days_left'],
            item['client_username'],
            item['product_name'],
            item['spare_name'],
        )
    )
    return alerts


def _build_notification_content(alert, is_admin):
    client_name = alert['client_username']
    product_name = alert['product_name']
    spare_name = alert['spare_name']
    due_date_text = alert['due_date'].strftime('%b %d, %Y')
    days_left = alert['days_left']
    status = alert['status']

    if status == 'overdue':
        overdue_days = abs(days_left)
        if is_admin:
            return (
                'Client Spare Overdue',
                f'{client_name}: {spare_name} for {product_name} is overdue by {overdue_days} day(s).',
            )
        return (
            'Spare Replacement Overdue',
            f'{spare_name} for {product_name} is overdue by {overdue_days} day(s).',
        )

    if status == 'due_today':
        if is_admin:
            return (
                'Client Spare Due Today',
                f'{client_name}: {spare_name} for {product_name} is due today ({due_date_text}).',
            )
        return (
            'Spare Replacement Due Today',
            f'{spare_name} for {product_name} is due today ({due_date_text}).',
        )

    if is_admin:
        return (
            'Client Spare Due Soon',
            f'{client_name}: {spare_name} for {product_name} is due in {days_left} day(s) ({due_date_text}).',
        )
    return (
        'Spare Replacement Due Soon',
        f'{spare_name} for {product_name} is due in {days_left} day(s) ({due_date_text}).',
    )


def sync_spare_notifications_for_user(user, due_soon_days=None):
    if not getattr(user, 'is_authenticated', False):
        return

    if due_soon_days is None:
        due_soon_days = getattr(user, 'spare_alert_lead_days', SPARE_DUE_SOON_DAYS)

    recipient = user
    is_admin = getattr(user, 'role', None) == 'admin'
    alerts = collect_spare_alerts_for_user(
        user=user,
        lookahead_days=due_soon_days,
        due_soon_days=due_soon_days,
    )
    existing_keys = set(
        Notification.objects.filter(user=recipient, dedupe_key__startswith='spare:')
        .values_list('dedupe_key', flat=True)
    )
    new_notifications = []

    for alert in alerts:
        if alert['status'] == 'upcoming':
            continue

        title, message = _build_notification_content(alert, is_admin=is_admin)
        redirect_url = (
            build_admin_edit_client_url(
                client_id=alert['client'].id,
                assignment_id=alert['client_product_id'],
            )
            if is_admin
            else build_client_product_detail_url(alert['client_product_id'])
        )
        dedupe_key = (
            f"spare:{alert['client_product_id']}:{alert['spare_id']}:"
            f"{alert['due_date'].isoformat()}:{alert['status']}:{alert['client_response']}"
        )
        if dedupe_key in existing_keys:
            Notification.objects.filter(
                user=recipient,
                dedupe_key=dedupe_key,
                redirect_url='',
            ).update(redirect_url=redirect_url)
            continue
        existing_keys.add(dedupe_key)
        new_notifications.append(
            Notification(
                user=recipient,
                dedupe_key=dedupe_key,
                title=title,
                message=message,
                notification_type='spare_change',
                redirect_url=redirect_url,
            )
        )

    if new_notifications:
        Notification.objects.bulk_create(new_notifications)
        if not is_admin:
            from .push import deliver_pending_push_notifications, prepare_push_deliveries
            from .whatsapp import (
                deliver_pending_spare_whatsapp_notifications,
                prepare_spare_whatsapp_deliveries,
            )

            created_notifications = list(
                Notification.objects.select_related('user').filter(
                    user=recipient,
                    dedupe_key__in=[item.dedupe_key for item in new_notifications],
                )
            )
            created_push_count = prepare_push_deliveries(created_notifications)
            if created_push_count:
                deliver_pending_push_notifications()
            created_count = prepare_spare_whatsapp_deliveries(created_notifications)
            if created_count:
                deliver_pending_spare_whatsapp_notifications()
