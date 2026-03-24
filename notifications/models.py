from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()

class Notification(models.Model):
    TYPE_CHOICES = [
        ('registration', 'New Registration'),
        ('maintenance', 'Maintenance Due'),
        ('spare_change', 'Spare Change Due'),
        ('support', 'Support'),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    message = models.TextField()
    notification_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    redirect_url = models.CharField(max_length=500, blank=True)
    dedupe_key = models.CharField(max_length=255, blank=True, db_index=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.title} -> {self.user.username}'
