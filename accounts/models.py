from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError
from urllib.parse import quote_plus


ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


def validate_image_file(value):
    import os
    ext = os.path.splitext(value.name)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError('Unsupported image format. Use JPG, PNG, WEBP, or GIF.')
    if hasattr(value, 'size') and value.size > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError('Image file too large. Maximum size is 5 MB.')


class UserManager(DjangoUserManager):
    def _normalize_admin_flags(self, extra_fields):
        role = extra_fields.get('role')
        is_superuser = bool(extra_fields.get('is_superuser'))

        if role == 'admin' or is_superuser:
            extra_fields.setdefault('role', 'admin')
            extra_fields.setdefault('is_staff', True)
            extra_fields.setdefault('is_superuser', True)

        return extra_fields

    def create_user(self, username, email=None, password=None, **extra_fields):
        extra_fields = self._normalize_admin_flags(extra_fields)
        return super().create_user(username, email=email, password=password, **extra_fields)

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault('role', 'admin')
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        return super().create_superuser(username, email=email, password=password, **extra_fields)


class User(AbstractUser):
    ROLE_CHOICES = [
        ('admin', 'Admin'),
        ('client', 'Client'),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='client')
    phone = models.CharField(max_length=15, blank=True)
    address = models.TextField(blank=True)
    location = models.CharField(
        max_length=500,
        blank=True,
        help_text='Google Maps link, coordinates, plus code, or place name.',
    )
    logo = models.ImageField(upload_to='user_logos/', blank=True, null=True, validators=[validate_image_file])
    is_approved = models.BooleanField(default=False)
    spare_alert_lead_days = models.PositiveIntegerField(default=30)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['phone'],
                condition=Q(phone__isnull=False) & ~Q(phone=''),
                name='uniq_user_phone_nonblank',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.role == 'admin' or self.is_superuser:
            self.role = 'admin'
            self.is_staff = True
            self.is_superuser = True
        super().save(*args, **kwargs)

    @property
    def maps_destination(self):
        return (self.location or self.address or '').strip()

    @property
    def google_maps_directions_url(self):
        destination = self.maps_destination
        if not destination:
            return ''
        return (
            'https://www.google.com/maps/dir/?api=1&destination='
            + quote_plus(destination)
        )


class ProfileChangeHistory(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='profile_change_history',
    )
    changed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='profile_changes_made',
    )
    field_name = models.CharField(max_length=64)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username}:{self.field_name}'


class SupportSettings(models.Model):
    id = models.BigAutoField(primary_key=True)
    company_name = models.CharField(max_length=120, blank=True, default='Pure H2O')
    support_phone = models.CharField(max_length=30, blank=True)
    support_phone_optional = models.CharField(max_length=30, blank=True)
    support_email = models.EmailField(blank=True)
    support_address = models.TextField(blank=True)
    company_logo_url = models.URLField(blank=True)
    whatsapp_business_account_id = models.CharField(max_length=64, blank=True)
    whatsapp_phone_number_id = models.CharField(max_length=64, blank=True)
    whatsapp_access_token = models.TextField(blank=True)
    spare_whatsapp_notifications_enabled = models.BooleanField(default=False)
    spare_whatsapp_assignment_enabled = models.BooleanField(default=True)
    spare_whatsapp_assignment_template_name = models.CharField(max_length=120, blank=True)
    spare_whatsapp_assignment_template_language = models.CharField(
        max_length=20,
        blank=True,
        default='en_US',
    )
    spare_whatsapp_replacement_enabled = models.BooleanField(default=True)
    spare_whatsapp_replacement_template_name = models.CharField(max_length=120, blank=True)
    spare_whatsapp_replacement_template_language = models.CharField(
        max_length=20,
        blank=True,
        default='en_US',
    )
    spare_whatsapp_reminder_lead_days = models.PositiveIntegerField(default=30)
    spare_whatsapp_template_name = models.CharField(max_length=120, blank=True)
    spare_whatsapp_template_language = models.CharField(
        max_length=20,
        blank=True,
        default='en_US',
    )
    spare_whatsapp_combined_template_name = models.CharField(max_length=120, blank=True)
    spare_whatsapp_combined_template_language = models.CharField(
        max_length=20,
        blank=True,
        default='en_US',
    )
    company_logo_file = models.ImageField(
        upload_to='company_logos/',
        blank=True,
        null=True,
        validators=[validate_image_file],
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Support settings'
        verbose_name_plural = 'Support settings'

    def __str__(self):
        return 'Support Settings'


class SupportCallLog(models.Model):
    ACTION_CHOICES = [
        ('call_now', 'Call Now'),
    ]
    STATUS_CHOICES = [
        ('new', 'New'),
        ('in_progress', 'In Progress'),
        ('closed', 'Closed'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='support_call_logs',
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    phone_number = models.CharField(max_length=30)
    source_screen = models.CharField(max_length=120, blank=True)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')
    handled_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='handled_support_call_logs',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username} {self.action} {self.phone_number}'
