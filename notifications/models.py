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


class WhatsAppDelivery(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_SENT = 'sent'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_SENT, 'Sent'),
        (STATUS_FAILED, 'Failed'),
    ]

    notification = models.OneToOneField(
        Notification,
        on_delete=models.CASCADE,
        related_name='whatsapp_delivery',
    )
    recipient_phone = models.CharField(max_length=30, blank=True)
    provider = models.CharField(max_length=32, default='meta_cloud_api')
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )
    template_name = models.CharField(max_length=120, blank=True)
    template_language = models.CharField(max_length=20, blank=True)
    external_message_id = models.CharField(max_length=120, blank=True)
    last_error = models.TextField(blank=True)
    attempted_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.notification_id}:{self.status}'


class WhatsAppTemplate(models.Model):
    name = models.CharField(max_length=120)
    language = models.CharField(max_length=32)
    category = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=64, blank=True)
    external_template_id = models.CharField(max_length=64, blank=True)
    quality_score = models.CharField(max_length=32, blank=True)
    raw_payload = models.JSONField(blank=True, default=dict)
    synced_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'language']
        constraints = [
            models.UniqueConstraint(
                fields=['name', 'language'],
                name='uniq_whatsapp_template_name_language',
            ),
        ]

    def __str__(self):
        return f'{self.name} [{self.language}]'


class SpareReminderSendLog(models.Model):
    STATUS_SENT = 'sent'
    STATUS_FAILED = 'failed'
    STATUS_SKIPPED = 'skipped'
    STATUS_CHOICES = [
        (STATUS_SENT, 'Sent'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_SKIPPED, 'Skipped'),
    ]

    batch_id = models.CharField(max_length=64, db_index=True)
    admin = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sent_spare_reminders',
    )
    client = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='received_spare_reminder_logs',
    )
    client_product = models.ForeignKey(
        'products.ClientProduct',
        on_delete=models.CASCADE,
        related_name='spare_reminder_logs',
    )
    spare = models.ForeignKey(
        'products.Spare',
        on_delete=models.CASCADE,
        related_name='reminder_send_logs',
    )
    due_date = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_SKIPPED,
        db_index=True,
    )
    error = models.TextField(blank=True)
    client_notification = models.ForeignKey(
        Notification,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='spare_reminder_logs',
    )
    whatsapp_delivery = models.ForeignKey(
        WhatsAppDelivery,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='spare_reminder_logs',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(
                fields=['client_product', 'spare', 'due_date', 'status'],
                name='spare_reminder_row_idx',
            ),
        ]

    def __str__(self):
        return f'{self.client_id}:{self.client_product_id}:{self.spare_id}:{self.status}'
