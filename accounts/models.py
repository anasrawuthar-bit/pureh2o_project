from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q

class User(AbstractUser):
    ROLE_CHOICES = [
        ('admin', 'Admin'),
        ('client', 'Client'),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='client')
    phone = models.CharField(max_length=15, blank=True)
    address = models.TextField(blank=True)
    logo = models.ImageField(upload_to='user_logos/', blank=True, null=True)
    is_approved = models.BooleanField(default=False)
    spare_alert_lead_days = models.PositiveIntegerField(default=30)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=['phone'],
                condition=Q(phone__isnull=False) & ~Q(phone=''),
                name='uniq_user_phone_nonblank',
            ),
        ]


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
    company_logo_file = models.ImageField(
        upload_to='company_logos/',
        blank=True,
        null=True,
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
