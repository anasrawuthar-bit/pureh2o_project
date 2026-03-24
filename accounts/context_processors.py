from django.db.utils import OperationalError, ProgrammingError
from django.urls import reverse
from .support_utils import get_support_contact_data


def support_contact(request):
    try:
        support_data = get_support_contact_data()
    except (OperationalError, ProgrammingError):
        support_data = {
            'support_phone': '0000000000',
            'support_phone_optional': '',
            'support_email': 'support@pureh2o.com',
            'support_address': 'Address not available.',
            'company_logo': 'https://image.gihostings.com/i/9f90630640536383.png',
            'company_name': 'Pure H2O',
            'support_admin_username': 'Admin Support',
            'support_admin_phone': '0000000000',
        }

    header_notifications = []
    unread_notification_count = 0
    pending_approval_count = 0
    if getattr(request, 'user', None) and request.user.is_authenticated:
        try:
            from notifications.models import Notification
            from notifications.redirects import enrich_notification
            from notifications.services import sync_spare_notifications_for_user
            from .models import User

            sync_spare_notifications_for_user(request.user)
            notification_qs = Notification.objects.filter(user=request.user).order_by('-created_at')
            unread_notification_count = notification_qs.filter(is_read=False).count()
            header_notifications = list(notification_qs[:5])
            notifications_list_url = reverse('notifications_list')
            notifications_to_update = []
            company_name = support_data.get('company_name', 'Pure H2O')
            for notification in header_notifications:
                enrich_notification(notification, company_name=company_name)
                resolved_redirect_url = (
                    getattr(notification, 'resolved_redirect_url', '') or ''
                ).strip()
                if (
                    not notification.redirect_url
                    and resolved_redirect_url
                    and resolved_redirect_url != notifications_list_url
                ):
                    notification.redirect_url = resolved_redirect_url
                    notifications_to_update.append(notification)
            if notifications_to_update:
                Notification.objects.bulk_update(notifications_to_update, ['redirect_url'])
            if getattr(request.user, 'role', None) == 'admin':
                pending_approval_count = User.objects.filter(
                    role='client',
                    is_approved=False,
                ).count()
        except (OperationalError, ProgrammingError):
            header_notifications = []
            unread_notification_count = 0
            pending_approval_count = 0

    return {
        **support_data,
        'header_notifications': header_notifications,
        'unread_notification_count': unread_notification_count,
        'pending_approval_count': pending_approval_count,
    }
