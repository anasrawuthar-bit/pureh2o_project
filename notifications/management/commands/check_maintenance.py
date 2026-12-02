from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from notifications.push import deliver_pending_push_notifications
from notifications.services import sync_spare_notifications_for_user

class Command(BaseCommand):
    help = 'Check for maintenance due and send notifications'

    def handle(self, *args, **options):
        user_model = get_user_model()
        users = user_model.objects.filter(is_active=True)
        for user in users.iterator():
            sync_spare_notifications_for_user(user, dispatch_push=False)

        summary = deliver_pending_push_notifications()
        if summary['ready']:
            self.stdout.write(
                f"Firebase accepted {summary['sent']} push notification(s). "
                f"{summary['failed']} failed, {summary['skipped']} skipped."
            )
        else:
            self.stdout.write(self.style.WARNING('Firebase is unavailable. Queued pushes will be retried on the next run.'))
        self.stdout.write(self.style.SUCCESS('Spare maintenance notifications checked successfully.'))
