from calendar import monthrange

from django.db import models
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone
import os

User = get_user_model()

ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024


def validate_product_image(value):
    ext = os.path.splitext(value.name)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError('Unsupported image format. Use JPG, PNG, WEBP, or GIF.')
    if hasattr(value, 'size') and value.size > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError('Image file too large. Maximum size is 5 MB.')


class Product(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField()
    image = models.ImageField(upload_to='products/', validators=[validate_product_image])
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class SpareTemplate(models.Model):
    name = models.CharField(max_length=100)
    duration = models.CharField(max_length=50)
    duration_days = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['name', 'duration', 'duration_days'],
                name='unique_spare_template_signature',
            )
        ]
        ordering = ['name', 'duration_days', 'id']

    def __str__(self):
        return f'{self.name} ({self.duration})'


class Spare(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='spares')
    template = models.ForeignKey(
        SpareTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='spares',
    )
    name = models.CharField(max_length=100)
    duration = models.CharField(max_length=50, default='Monthly')
    duration_days = models.PositiveIntegerField()

    def __str__(self):
        return self.name

class ClientProduct(models.Model):
    WARRANTY_PERIOD_UNIT_CHOICES = [
        ('months', 'Months'),
        ('years', 'Years'),
    ]

    client = models.ForeignKey(User, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    assigned_date = models.DateTimeField(default=timezone.now)
    warranty_start_date = models.DateField(blank=True, null=True)
    warranty_period_value = models.PositiveIntegerField(blank=True, null=True)
    warranty_period_unit = models.CharField(
        max_length=10,
        choices=WARRANTY_PERIOD_UNIT_CHOICES,
        blank=True,
        default='',
    )
    is_active = models.BooleanField(default=True)

    @property
    def has_warranty(self):
        return bool(
            self.warranty_start_date
            and self.warranty_period_value
            and self.warranty_period_unit
        )

    @property
    def warranty_end_date(self):
        if not self.has_warranty:
            return None

        months_to_add = self.warranty_period_value
        if self.warranty_period_unit == 'years':
            months_to_add *= 12

        year = self.warranty_start_date.year + (
            self.warranty_start_date.month - 1 + months_to_add
        ) // 12
        month = (self.warranty_start_date.month - 1 + months_to_add) % 12 + 1
        day = min(self.warranty_start_date.day, monthrange(year, month)[1])
        return self.warranty_start_date.replace(year=year, month=month, day=day)

    @property
    def warranty_period_label(self):
        if not self.has_warranty:
            return ''
        unit = 'year' if self.warranty_period_unit == 'years' else 'month'
        suffix = '' if self.warranty_period_value == 1 else 's'
        return f'{self.warranty_period_value} {unit}{suffix}'

    def __str__(self):
        return f'{self.client.username} → {self.product.name}'


class ClientSpareSchedule(models.Model):
    RESPONSE_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('denied', 'Denied'),
    ]

    client_product = models.ForeignKey(
        ClientProduct,
        on_delete=models.CASCADE,
        related_name='spare_schedules',
    )
    spare = models.ForeignKey(
        Spare,
        on_delete=models.CASCADE,
        related_name='client_schedules',
    )
    custom_duration_label = models.CharField(max_length=50, blank=True)
    custom_duration_days = models.PositiveIntegerField(blank=True, null=True)
    next_due_date = models.DateField(blank=True, null=True)
    client_response = models.CharField(
        max_length=10,
        choices=RESPONSE_CHOICES,
        default='pending',
    )
    response_note = models.TextField(blank=True)
    responded_at = models.DateTimeField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('client_product', 'spare')

    def __str__(self):
        return f'{self.client_product_id}:{self.spare_id}'


class SpareHistory(models.Model):
    ACTION_CHOICES = [
        ('schedule_updated', 'Schedule Updated'),
        ('accepted', 'Accepted'),
        ('denied', 'Denied'),
        ('pending', 'Pending'),
    ]

    client_product = models.ForeignKey(
        ClientProduct,
        on_delete=models.CASCADE,
        related_name='spare_history',
    )
    spare = models.ForeignKey(
        Spare,
        on_delete=models.CASCADE,
        related_name='history_entries',
    )
    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='spare_history_actions',
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    previous_due_date = models.DateField(blank=True, null=True)
    new_due_date = models.DateField(blank=True, null=True)
    previous_duration_days = models.PositiveIntegerField(blank=True, null=True)
    new_duration_days = models.PositiveIntegerField(blank=True, null=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.action} {self.client_product_id}:{self.spare_id}'
