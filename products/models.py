from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()

class Product(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField()
    image = models.ImageField(upload_to='products/')
    created_at = models.DateTimeField(auto_now_add=True)

class Spare(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='spares')
    name = models.CharField(max_length=100)
    duration = models.CharField(max_length=50, default='Monthly')
    duration_days = models.PositiveIntegerField()

class ClientProduct(models.Model):
    client = models.ForeignKey(User, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    assigned_date = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)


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
