from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from notifications.services import sync_spare_notifications_for_user
from notifications.whatsapp import (
    backfill_recent_spare_whatsapp_deliveries,
    deliver_pending_spare_whatsapp_notifications,
    get_spare_whatsapp_reminder_lead_days,
)

class Command(BaseCommand):
    help = 'Check for maintenance due and send notifications'

    def handle(self, *args, **options):
        user_model = get_user_model()
        users = user_model.objects.filter(is_active=True)
        reminder_lead_days = get_spare_whatsapp_reminder_lead_days()
        for user in users:
            sync_spare_notifications_for_user(user, due_soon_days=reminder_lead_days)

        created_delivery_records = backfill_recent_spare_whatsapp_deliveries()
        whatsapp_summary = deliver_pending_spare_whatsapp_notifications()

        if whatsapp_summary['ready']:
            self.stdout.write(
                self.style.SUCCESS(
                    'WhatsApp spare notifications: '
                    f"sent={whatsapp_summary['sent']}, "
                    f"failed={whatsapp_summary['failed']}, "
                    f"attempted={whatsapp_summary['attempted']}, "
                    f'prepared={created_delivery_records}.'
                )
            )
        else:
            self.stdout.write(
                self.style.WARNING(
                    'WhatsApp spare notifications are not ready. '
                    f'Prepared {created_delivery_records} pending delivery record(s).'
                )
            )

        self.stdout.write(self.style.SUCCESS('Spare maintenance notifications checked successfully.'))
