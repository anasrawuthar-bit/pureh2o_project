from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0026_whatsapp_reminder_lead_days_and_enable_default'),
    ]

    operations = [
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_message_delay_seconds',
            field=models.PositiveIntegerField(default=6),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_message_delay_jitter_seconds',
            field=models.PositiveIntegerField(default=4),
        ),
    ]
