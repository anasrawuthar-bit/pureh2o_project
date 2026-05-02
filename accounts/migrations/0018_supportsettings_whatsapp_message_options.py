from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0017_supportsettings_whatsapp_access_token_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_assignment_enabled',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_replacement_enabled',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_reminder_lead_days',
            field=models.PositiveIntegerField(default=30),
        ),
    ]
