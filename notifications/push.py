import json
import logging

from django.conf import settings
from django.db import IntegrityError, OperationalError, ProgrammingError
from django.utils import timezone

from .models import DeviceToken, Notification, PushDelivery

logger = logging.getLogger(__name__)

_firebase_app = None
_firebase_init_error = ''


def _firebase_enabled():
    return bool(
        getattr(settings, 'FCM_ENABLED', False)
        and (
            getattr(settings, 'FIREBASE_SERVICE_ACCOUNT_FILE', '')
            or getattr(settings, 'FIREBASE_SERVICE_ACCOUNT_JSON', '')
        )
    )


def _get_firebase_messaging():
    global _firebase_app, _firebase_init_error

    if not _firebase_enabled():
        _firebase_init_error = 'Firebase service account is not configured.'
        return None

    try:
        import firebase_admin
        from firebase_admin import credentials, messaging
    except ImportError:
        _firebase_init_error = 'firebase-admin package is not installed.'
        return None

    if _firebase_app is not None:
        return messaging

    try:
        if getattr(settings, 'FIREBASE_SERVICE_ACCOUNT_JSON', ''):
            service_account = json.loads(settings.FIREBASE_SERVICE_ACCOUNT_JSON)
            cred = credentials.Certificate(service_account)
        else:
            cred = credentials.Certificate(settings.FIREBASE_SERVICE_ACCOUNT_FILE)
        _firebase_app = firebase_admin.initialize_app(cred)
        _firebase_init_error = ''
    except ValueError:
        # Firebase raises ValueError if the default app already exists.
        _firebase_app = firebase_admin.get_app()
        _firebase_init_error = ''
    except Exception as exc:
        _firebase_init_error = str(exc)
        logger.warning('Firebase initialization failed: %s', exc)
        return None

    return messaging


def firebase_status():
    messaging = _get_firebase_messaging()
    return {
        'enabled': bool(getattr(settings, 'FCM_ENABLED', False)),
        'configured': _firebase_enabled(),
        'ready': messaging is not None,
        'error': _firebase_init_error,
    }


def _notification_data(notification):
    unread_count = Notification.objects.filter(
        user=notification.user,
        is_read=False,
    ).count()
    data = {
        'notification_id': str(notification.id),
        'title': notification.title,
        'body': notification.message[:240],
        'type': notification.notification_type,
        'user_role': getattr(notification.user, 'role', ''),
        'redirect_url': notification.redirect_url or '',
        'unread_count': str(unread_count),
    }
    if notification.dedupe_key:
        data['dedupe_key'] = notification.dedupe_key
    return data


def _build_android_notification(messaging, notification):
    tag = (notification.dedupe_key or f'pureh2o-notif-{notification.id}')[:120]
    kwargs = {
        'channel_id': 'pureh2o_updates',
        'sound': 'default',
        'tag': tag,
        'notification_count': Notification.objects.filter(
            user=notification.user,
            is_read=False,
        ).count(),
    }
    try:
        return messaging.AndroidNotification(**kwargs)
    except TypeError:
        kwargs.pop('notification_count', None)
        return messaging.AndroidNotification(**kwargs)


def _build_fcm_message(messaging, delivery):
    notification = delivery.notification
    return messaging.Message(
        token=delivery.device.token,
        notification=messaging.Notification(
            title=notification.title,
            body=notification.message[:240],
        ),
        data=_notification_data(notification),
        android=messaging.AndroidConfig(
            priority='high',
            notification=_build_android_notification(messaging, notification),
        ),
    )


def prepare_push_deliveries(notifications):
    notification_list = [
        notification
        for notification in notifications
        if notification.id and getattr(notification.user, 'role', None) in {'client', 'admin'}
    ]
    if not notification_list:
        return 0

    created_count = 0
    for notification in notification_list:
        devices = DeviceToken.objects.filter(
            user=notification.user,
            is_active=True,
        )
        for device in devices:
            if notification.dedupe_key and PushDelivery.objects.filter(
                device=device,
                notification__dedupe_key=notification.dedupe_key,
                status=PushDelivery.STATUS_SENT,
            ).exists():
                continue
            try:
                _, created = PushDelivery.objects.get_or_create(
                    notification=notification,
                    device=device,
                )
            except IntegrityError:
                created = False
            if created:
                created_count += 1
    return created_count


def prepare_notification_push_delivery(notification):
    return prepare_push_deliveries([notification])


def deliver_pending_push_notifications(limit=None, include_failed=True):
    messaging = _get_firebase_messaging()
    statuses = (
        [PushDelivery.STATUS_PENDING, PushDelivery.STATUS_FAILED]
        if include_failed
        else [PushDelivery.STATUS_PENDING]
    )
    queryset = (
        PushDelivery.objects.select_related('notification', 'notification__user', 'device')
        .filter(status__in=statuses)
        .filter(device__is_active=True)
        .order_by('created_at')
    )
    if limit is not None:
        queryset = queryset[:limit]

    summary = {
        'ready': messaging is not None,
        'attempted': 0,
        'sent': 0,
        'failed': 0,
        'skipped': 0,
    }

    if messaging is None:
        return summary

    for delivery in queryset:
        if getattr(delivery.notification.user, 'role', None) not in {'client', 'admin'}:
            delivery.status = PushDelivery.STATUS_SKIPPED
            delivery.last_error = 'Push notifications are only sent to client/admin users.'
            delivery.attempted_at = timezone.now()
            delivery.save(
                update_fields=['status', 'last_error', 'attempted_at', 'updated_at']
            )
            summary['skipped'] += 1
            continue

        summary['attempted'] += 1
        try:
            message_id = messaging.send(_build_fcm_message(messaging, delivery))
        except Exception as exc:
            err_text = str(exc)[:2000]
            delivery.status = PushDelivery.STATUS_FAILED
            delivery.last_error = err_text
            delivery.attempted_at = timezone.now()
            delivery.save(
                update_fields=['status', 'last_error', 'attempted_at', 'updated_at']
            )
            lowered = err_text.lower()
            if 'not found' in lowered or 'unregistered' in lowered or 'invalid registration' in lowered:
                delivery.device.is_active = False
                delivery.device.save(update_fields=['is_active'])
            summary['failed'] += 1
            continue

        delivery.status = PushDelivery.STATUS_SENT
        delivery.external_message_id = message_id or ''
        delivery.last_error = ''
        delivery.attempted_at = timezone.now()
        delivery.sent_at = delivery.attempted_at
        delivery.save(
            update_fields=[
                'status',
                'external_message_id',
                'last_error',
                'attempted_at',
                'sent_at',
                'updated_at',
            ]
        )
        summary['sent'] += 1

    return summary


def send_push_for_notification(notification):
    try:
        created = prepare_notification_push_delivery(notification)
        if created:
            return deliver_pending_push_notifications(include_failed=False)
    except (OperationalError, ProgrammingError):
        return {'ready': False, 'attempted': 0, 'sent': 0, 'failed': 0, 'skipped': 0}
    return {'ready': firebase_status()['ready'], 'attempted': 0, 'sent': 0, 'failed': 0, 'skipped': 0}
