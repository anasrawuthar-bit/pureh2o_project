from django.core.management.base import BaseCommand

from notifications.push import deliver_pending_push_notifications, firebase_status


class Command(BaseCommand):
    help = 'Send pending Firebase Cloud Messaging push notifications.'

    def handle(self, *args, **options):
        status = firebase_status()
        if not status['ready']:
            self.stdout.write(
                self.style.WARNING(
                    f"Firebase push is not ready: {status.get('error') or 'not configured'}"
                )
            )
            return

        summary = deliver_pending_push_notifications()
        self.stdout.write(
            self.style.SUCCESS(
                'Push notifications: '
                f"{summary['sent']} sent, "
                f"{summary['failed']} failed, "
                f"{summary['skipped']} skipped."
            )
        )
