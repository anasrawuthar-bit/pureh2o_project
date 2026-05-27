from django.db import migrations, models


DEFAULT_ASSIGNMENT_TEMPLATE = (
    'Hello {client_name}, this is {company_name}. '
    '{product_name} has been assigned to your account. '
    'You can login on web: {web_login_url}. '
    'Android app download: {android_app_url}.'
)
DEFAULT_REPLACEMENT_TEMPLATE = (
    'Hello {client_name}, this is {company_name}. '
    '{spare_name} for {product_name} has been replaced. '
    'Next replacement due date: {next_due_date}.'
)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0024_supportsettings_whatsapp_reminder_message_template'),
    ]

    operations = [
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_messages_enabled',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_assignment_messages_enabled',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_spare_reminder_messages_enabled',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_replacement_messages_enabled',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_assignment_message_template',
            field=models.TextField(blank=True, default=DEFAULT_ASSIGNMENT_TEMPLATE),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='whatsapp_replacement_message_template',
            field=models.TextField(blank=True, default=DEFAULT_REPLACEMENT_TEMPLATE),
        ),
    ]
