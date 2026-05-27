from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Notification
from .push import send_push_for_notification


@receiver(post_save, sender=Notification)
def send_client_push_notification(sender, instance, created, **kwargs):
    if not created:
        return
    if getattr(instance.user, 'role', None) not in {'client', 'admin'}:
        return
    send_push_for_notification(instance)
