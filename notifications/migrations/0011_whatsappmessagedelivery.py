from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0010_remove_spareremindersendlog_spare_reminder_row_idx_and_more'),
        ('products', '0006_alter_clientproduct_assigned_date'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='WhatsAppMessageDelivery',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name='ID',
                    ),
                ),
                ('dedupe_key', models.CharField(max_length=255, unique=True)),
                (
                    'message_type',
                    models.CharField(
                        choices=[
                            ('assignment', 'Product Assignment'),
                            ('reminder', 'Spare Reminder'),
                            ('replacement', 'Spare Replacement'),
                        ],
                        db_index=True,
                        max_length=20,
                    ),
                ),
                ('due_date', models.DateField(blank=True, null=True)),
                ('recipient_phone', models.CharField(blank=True, max_length=32)),
                ('message_text', models.TextField(blank=True)),
                (
                    'status',
                    models.CharField(
                        choices=[
                            ('sent', 'Sent'),
                            ('failed', 'Failed'),
                            ('skipped', 'Skipped'),
                        ],
                        db_index=True,
                        max_length=20,
                    ),
                ),
                ('bridge_message_id', models.CharField(blank=True, max_length=255)),
                ('error', models.TextField(blank=True)),
                ('attempted_at', models.DateTimeField(blank=True, null=True)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'client',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='whatsapp_message_deliveries',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    'client_product',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='whatsapp_message_deliveries',
                        to='products.clientproduct',
                    ),
                ),
                (
                    'notification',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='whatsapp_message_deliveries',
                        to='notifications.notification',
                    ),
                ),
                (
                    'spare',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='whatsapp_message_deliveries',
                        to='products.spare',
                    ),
                ),
            ],
            options={
                'ordering': ['-created_at'],
                'indexes': [
                    models.Index(
                        fields=['message_type', 'status', 'attempted_at'],
                        name='wa_delivery_status_idx',
                    ),
                    models.Index(
                        fields=['client_product', 'spare', 'due_date'],
                        name='wa_delivery_spare_idx',
                    ),
                ],
            },
        ),
    ]
