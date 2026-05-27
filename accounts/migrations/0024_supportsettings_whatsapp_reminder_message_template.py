from django.db import migrations, models


DEFAULT_TEMPLATE = (
    'Hello {client_name}, this is {company_name}. '
    'Reminder: {spare_name} for {product_name} is {reminder_status}. '
    'Please confirm replacement status.'
)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0023_remove_supportsettings_spare_whatsapp_assignment_enabled_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_reminder_message_template',
            field=models.TextField(blank=True, default=DEFAULT_TEMPLATE),
        ),
    ]
