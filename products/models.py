from calendar import monthrange
import re

from django.db import models
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone
import os

User = get_user_model()

ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024
WARRANTY_PERIOD_UNIT_CHOICES = [
    ('months', 'Months'),
    ('years', 'Years'),
]


def validate_product_image(value):
    ext = os.path.splitext(value.name)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError('Unsupported image format. Use JPG, PNG, WEBP, or GIF.')
    if hasattr(value, 'size') and value.size > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError('Image file too large. Maximum size is 5 MB.')


def validate_color_code(value):
    if not value:
        return
    if not re.fullmatch(r'#[0-9A-Fa-f]{6}', value):
        raise ValidationError('Use a hex color code like #0EA5E9.')


def add_warranty_period(start_date, period_value, period_unit):
    if not start_date or not period_value or not period_unit:
        return None

    months_to_add = period_value
    if period_unit == 'years':
        months_to_add *= 12

    year = start_date.year + (start_date.month - 1 + months_to_add) // 12
    month = (start_date.month - 1 + months_to_add) % 12 + 1
    day = min(start_date.day, monthrange(year, month)[1])
    return start_date.replace(year=year, month=month, day=day)


def warranty_period_label(period_value, period_unit):
    if not period_value or not period_unit:
        return ''
    unit = 'year' if period_unit == 'years' else 'month'
    suffix = '' if period_value == 1 else 's'
    return f'{period_value} {unit}{suffix}'


class Product(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField()
    image = models.ImageField(
        upload_to='products/',
        validators=[validate_product_image],
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def primary_image(self):
        active_variants = [
            variant for variant in self.variants.all()
            if variant.is_active and variant.image
        ]
        if active_variants:
            return active_variants[0].image
        return self.image

    def __str__(self):
        return self.name


class ProductVariant(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='variants',
    )
    name = models.CharField(max_length=80)
    color_code = models.CharField(
        max_length=7,
        default='#FFFFFF',
        validators=[validate_color_code],
    )
    sku = models.CharField(max_length=80, blank=True)
    image = models.ImageField(
        upload_to='product_variants/',
        validators=[validate_product_image],
        blank=True,
        null=True,
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['product', 'name'],
                name='unique_product_variant_name',
            )
        ]

    @property
    def display_name(self):
        return f'{self.product.name} - {self.name}'

    def __str__(self):
        return self.display_name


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


class ProductWarrantyComponent(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='warranty_components',
    )
    spare = models.ForeignKey(
        Spare,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='warranty_components',
    )
    name = models.CharField(max_length=100)
    warranty_period_value = models.PositiveIntegerField()
    warranty_period_unit = models.CharField(
        max_length=10,
        choices=WARRANTY_PERIOD_UNIT_CHOICES,
        default='months',
    )
    include_by_default = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['product', 'name'],
                name='unique_product_warranty_component_name',
            )
        ]

    @property
    def warranty_period_label(self):
        return warranty_period_label(
            self.warranty_period_value,
            self.warranty_period_unit,
        )

    def __str__(self):
        return f'{self.product.name} - {self.name}'

class ClientProduct(models.Model):
    WARRANTY_PERIOD_UNIT_CHOICES = WARRANTY_PERIOD_UNIT_CHOICES

    client = models.ForeignKey(User, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='client_assignments',
    )
    installation_label = models.CharField(max_length=100, blank=True, default='Home')
    installation_address = models.TextField(blank=True)
    serial_number = models.CharField(max_length=100, blank=True)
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

    def _current_warranty_items(self):
        return [
            item for item in self.warranty_items.all()
            if item.is_current
        ]

    def _uses_component_warranty_items(self, current_items=None):
        items = current_items if current_items is not None else self._current_warranty_items()
        return any(
            item.source_component_id or item.name != 'Whole Product'
            for item in items
        )

    @property
    def has_warranty(self):
        return self.warranty_configured or bool(self._current_warranty_items())

    @property
    def warranty_configured(self):
        return bool(
            self.warranty_start_date
            and self.warranty_period_value
            and self.warranty_period_unit
        )

    @property
    def warranty_end_date(self):
        current_items = self._current_warranty_items()
        if current_items:
            item_dates = [item.warranty_end_date for item in current_items if item.warranty_end_date]
            return max(item_dates) if item_dates else None
        if not self.warranty_configured:
            return None
        return add_warranty_period(
            self.warranty_start_date,
            self.warranty_period_value,
            self.warranty_period_unit,
        )

    @property
    def warranty_period_label(self):
        current_items = self._current_warranty_items()
        if current_items and (
            not self.warranty_configured
            or self._uses_component_warranty_items(current_items)
        ):
            if len(current_items) == 1 and current_items[0].warranty_period_label:
                return current_items[0].warranty_period_label
            return self.warranty_component_summary
        if self.warranty_configured:
            return warranty_period_label(
                self.warranty_period_value,
                self.warranty_period_unit,
            )
        return ''

    @property
    def is_warranty_active(self):
        current_items = self._current_warranty_items()
        if current_items:
            return any(item.is_warranty_active for item in current_items)
        if not self.warranty_configured:
            return False
        return bool(
            self.warranty_end_date
            and self.warranty_end_date >= timezone.localdate()
        )

    @property
    def warranty_status_label(self):
        if not self.has_warranty:
            return 'Not recorded'
        return 'Warranty Active' if self.is_warranty_active else 'Warranty Expired'

    @property
    def warranty_component_summary(self):
        items = list(self.warranty_items.all())
        current_items = [item for item in items if item.is_current]
        if not current_items:
            return ''
        active_count = sum(1 for item in current_items if item.is_warranty_active)
        expired_count = len(current_items) - active_count
        parts = []
        if active_count:
            parts.append(f'{active_count} active')
        if expired_count:
            parts.append(f'{expired_count} expired')
        return ', '.join(parts)

    @property
    def product_display_name(self):
        if self.variant_id:
            return self.variant.display_name
        return self.product.name

    @property
    def installation_display_label(self):
        return (self.installation_label or '').strip() or 'Home'

    @property
    def assignment_display_name(self):
        return f'{self.product_display_name} - {self.installation_display_label}'

    def __str__(self):
        return f'{self.client.username} - {self.assignment_display_name}'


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


class ClientProductWarrantyItem(models.Model):
    COVERAGE_SOURCE_CHOICES = [
        ('included', 'Included'),
        ('under_warranty_replacement', 'Under Warranty Replacement'),
        ('out_of_warranty_replacement', 'Out of Warranty Replacement'),
        ('goodwill_replacement', 'Goodwill Replacement'),
    ]

    client_product = models.ForeignKey(
        ClientProduct,
        on_delete=models.CASCADE,
        related_name='warranty_items',
    )
    source_component = models.ForeignKey(
        ProductWarrantyComponent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='client_items',
    )
    replacement_of = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='replacement_items',
    )
    name = models.CharField(max_length=100)
    warranty_start_date = models.DateField()
    warranty_period_value = models.PositiveIntegerField(blank=True, null=True)
    warranty_period_unit = models.CharField(
        max_length=10,
        choices=WARRANTY_PERIOD_UNIT_CHOICES,
        blank=True,
        default='',
    )
    warranty_end_date_override = models.DateField(blank=True, null=True)
    coverage_source = models.CharField(
        max_length=40,
        choices=COVERAGE_SOURCE_CHOICES,
        default='included',
    )
    replaced_at = models.DateTimeField(blank=True, null=True)
    replaced_on = models.DateField(blank=True, null=True)
    replacement_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']

    @property
    def is_current(self):
        return self.replaced_at is None

    @property
    def has_warranty(self):
        return bool(
            self.warranty_start_date
            and (
                self.warranty_end_date_override
                or (self.warranty_period_value and self.warranty_period_unit)
            )
        )

    @property
    def warranty_end_date(self):
        if not self.has_warranty:
            return None
        if self.warranty_end_date_override:
            return self.warranty_end_date_override
        return add_warranty_period(
            self.warranty_start_date,
            self.warranty_period_value,
            self.warranty_period_unit,
        )

    @property
    def warranty_period_label(self):
        return warranty_period_label(
            self.warranty_period_value,
            self.warranty_period_unit,
        )

    @property
    def is_warranty_active(self):
        return bool(
            self.is_current
            and self.warranty_end_date
            and self.warranty_end_date >= timezone.localdate()
        )

    @property
    def warranty_status_label(self):
        if not self.is_current:
            return 'Replaced'
        if not self.has_warranty:
            return 'No Warranty'
        return 'Warranty Active' if self.is_warranty_active else 'Warranty Expired'

    def __str__(self):
        return f'{self.client_product_id} - {self.name}'


class ClientProductWarrantyReplacement(models.Model):
    REPLACEMENT_TYPE_CHOICES = [
        ('under_warranty', 'Under Warranty'),
        ('out_of_warranty', 'Out of Warranty'),
        ('goodwill', 'Goodwill'),
    ]
    WARRANTY_POLICY_CHOICES = [
        ('remaining', 'Remaining Original Warranty'),
        ('full', 'Full New Warranty'),
        ('custom', 'Custom Warranty'),
        ('none', 'No New Warranty'),
    ]

    client_product = models.ForeignKey(
        ClientProduct,
        on_delete=models.CASCADE,
        related_name='warranty_replacements',
    )
    old_item = models.ForeignKey(
        ClientProductWarrantyItem,
        on_delete=models.CASCADE,
        related_name='replacement_records',
    )
    new_item = models.ForeignKey(
        ClientProductWarrantyItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_by_replacement_records',
    )
    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='warranty_replacements',
    )
    replacement_type = models.CharField(
        max_length=30,
        choices=REPLACEMENT_TYPE_CHOICES,
    )
    warranty_policy = models.CharField(
        max_length=20,
        choices=WARRANTY_POLICY_CHOICES,
        default='remaining',
    )
    replacement_date = models.DateField()
    new_warranty_start_date = models.DateField(blank=True, null=True)
    new_warranty_period_value = models.PositiveIntegerField(blank=True, null=True)
    new_warranty_period_unit = models.CharField(
        max_length=10,
        choices=WARRANTY_PERIOD_UNIT_CHOICES,
        blank=True,
        default='',
    )
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True,
    )
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.old_item.name} replacement on {self.replacement_date}'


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


class Technician(models.Model):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, unique=True)
    email = models.EmailField(blank=True, default='')
    skills = models.CharField(max_length=255, blank=True, default='Water Purifier Technician')
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return f'{self.name} ({self.phone})'


class ServiceType(models.Model):
    name = models.CharField(max_length=120, unique=True)
    default_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class ServiceRecord(models.Model):
    SERVICE_TYPE_CHOICES = [
        ('filter_change', 'Filter Change / Replacement'),
        ('ro_membrane', 'RO Membrane Service'),
        ('repair_leakage', 'Leakage & Tube Repair'),
        ('installation', 'New Purifier Installation'),
        ('general_maintenance', 'General Maintenance & Cleaning'),
        ('tds_inspection', 'TDS & Water Quality Inspection'),
        ('pump_electrical', 'Booster Pump / Electrical Repair'),
        ('other', 'Other Service'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending / Scheduled'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    PAYMENT_METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('upi', 'UPI / GPay / PhonePe'),
        ('bank_transfer', 'Bank Transfer / Net Banking'),
        ('unpaid', 'Not Paid / Later'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('pending', 'Payment Pending'),
        ('paid', 'Paid'),
        ('waived', 'Waived / Free Under Warranty'),
    ]

    client = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='service_records',
        limit_choices_to={'role': 'client'},
    )
    client_product = models.ForeignKey(
        ClientProduct,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='service_records',
    )
    technician = models.ForeignKey(
        Technician,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='service_records',
    )
    machine_name = models.CharField(max_length=160, blank=True, default='')
    service_type = models.CharField(max_length=120, blank=True, default='filter_change')
    service_types = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')

    # Financials ("എത്ര രൂപ വന്നു")
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='cash')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='pending')

    # Notes & details
    work_notes = models.TextField(blank=True, default='', help_text='Details of work done, spares used, TDS readings')
    client_complaint = models.TextField(blank=True, default='', help_text='Reported issue / requirement')

    # Timestamps
    scheduled_date = models.DateField(default=timezone.localdate)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-scheduled_date', '-created_at']

    @property
    def service_types_list(self):
        if isinstance(self.service_types, list) and self.service_types:
            return [str(item).strip() for item in self.service_types if str(item).strip()]
        choice_map = dict(self.SERVICE_TYPE_CHOICES)
        if self.service_type in choice_map:
            return [choice_map[self.service_type]]
        if self.service_type:
            return [self.service_type]
        return []

    @property
    def service_types_display(self):
        items = self.service_types_list
        return ', '.join(items) if items else 'Service'

    @property
    def machine_display(self):
        if self.machine_name and self.machine_name.strip():
            return self.machine_name.strip()
        if self.client_product and self.client_product.product:
            return self.client_product.product.name
        return ''

    def __str__(self):
        return f'{self.service_types_display} - {self.client.username} ({self.get_status_display()})'

