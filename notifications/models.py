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


class DeviceToken(models.Model):
    PLATFORM_ANDROID = 'android'
    PLATFORM_IOS = 'ios'
    PLATFORM_WEB = 'web'
    PLATFORM_CHOICES = [
        (PLATFORM_ANDROID, 'Android'),
        (PLATFORM_IOS, 'iOS'),
        (PLATFORM_WEB, 'Web'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='device_tokens',
    )
    token = models.CharField(max_length=512, unique=True)
    platform = models.CharField(
        max_length=20,
        choices=PLATFORM_CHOICES,
        default=PLATFORM_ANDROID,
    )
    device_name = models.CharField(max_length=120, blank=True)
    app_version = models.CharField(max_length=40, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-last_seen_at']
        indexes = [
            models.Index(fields=['user', 'is_active'], name='device_user_active_idx'),
        ]

    def __str__(self):
        return f'{self.user.username}:{self.platform}:{self.id}'


class PushDelivery(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_SENT = 'sent'
    STATUS_FAILED = 'failed'
    STATUS_SKIPPED = 'skipped'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_SENT, 'Sent'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_SKIPPED, 'Skipped'),
    ]

    notification = models.ForeignKey(
        Notification,
        on_delete=models.CASCADE,
        related_name='push_deliveries',
    )
    device = models.ForeignKey(
        DeviceToken,
        on_delete=models.CASCADE,
        related_name='push_deliveries',
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )
    provider = models.CharField(max_length=32, default='firebase_fcm')
    external_message_id = models.CharField(max_length=255, blank=True)
    last_error = models.TextField(blank=True)
    attempted_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['notification', 'device'],
                name='uniq_push_delivery_notification_device',
            ),
        ]

    def __str__(self):
        return f'{self.notification_id}:{self.device_id}:{self.status}'


class WhatsAppMessageDelivery(models.Model):
    TYPE_ASSIGNMENT = 'assignment'
    TYPE_REMINDER = 'reminder'
    TYPE_REPLACEMENT = 'replacement'
    TYPE_CHOICES = [
        (TYPE_ASSIGNMENT, 'Product Assignment'),
        (TYPE_REMINDER, 'Spare Reminder'),
        (TYPE_REPLACEMENT, 'Spare Replacement'),
    ]
    STATUS_SENT = 'sent'
    STATUS_FAILED = 'failed'
    STATUS_SKIPPED = 'skipped'
    STATUS_CHOICES = [
        (STATUS_SENT, 'Sent'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_SKIPPED, 'Skipped'),
    ]

    dedupe_key = models.CharField(max_length=255, unique=True)
    message_type = models.CharField(max_length=20, choices=TYPE_CHOICES, db_index=True)
    client = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='whatsapp_message_deliveries',
    )
    client_product = models.ForeignKey(
        'products.ClientProduct',
        on_delete=models.CASCADE,
        related_name='whatsapp_message_deliveries',
    )
    spare = models.ForeignKey(
        'products.Spare',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='whatsapp_message_deliveries',
    )
    notification = models.ForeignKey(
        Notification,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='whatsapp_message_deliveries',
    )
    due_date = models.DateField(null=True, blank=True)
    recipient_phone = models.CharField(max_length=32, blank=True)
    message_text = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, db_index=True)
    bridge_message_id = models.CharField(max_length=255, blank=True)
    error = models.TextField(blank=True)
    attempted_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(
                fields=['message_type', 'status', 'attempted_at'],
                name='wa_delivery_status_idx',
            ),
            models.Index(
                fields=['client_product', 'spare', 'due_date'],
                name='wa_delivery_spare_idx',
            ),
        ]

    def __str__(self):
        return f'{self.message_type}:{self.client_id}:{self.status}'
