from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from notifications.services import sync_spare_notifications_for_user

class Command(BaseCommand):
    help = 'Check for maintenance due and send notifications'

    def handle(self, *args, **options):
        user_model = get_user_model()
        users = user_model.objects.filter(is_active=True)
        for user in users:
            sync_spare_notifications_for_user(user)

        self.stdout.write(self.style.SUCCESS('Spare maintenance notifications checked successfully.'))
