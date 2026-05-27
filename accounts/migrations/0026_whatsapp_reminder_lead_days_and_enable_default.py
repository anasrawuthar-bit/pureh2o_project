from django.db import migrations, models


def enable_whatsapp_messages(apps, schema_editor):
    support_settings = apps.get_model('accounts', 'SupportSettings')
    support_settings.objects.update(whatsapp_messages_enabled=True)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0025_supportsettings_whatsapp_message_controls'),
    ]

    operations = [
        migrations.AlterField(
            model_name='supportsettings',
            name='whatsapp_messages_enabled',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_reminder_lead_days',
            field=models.PositiveIntegerField(default=5),
        ),
        migrations.RunPython(enable_whatsapp_messages, migrations.RunPython.noop),
    ]
