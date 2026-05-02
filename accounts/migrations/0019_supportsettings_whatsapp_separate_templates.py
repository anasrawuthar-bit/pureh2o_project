from django.db import migrations, models


def copy_existing_spare_template(apps, schema_editor):
    support_settings = apps.get_model('accounts', 'SupportSettings')
    for settings in support_settings.objects.all():
        if settings.spare_whatsapp_template_name:
            if not settings.spare_whatsapp_assignment_template_name:
                settings.spare_whatsapp_assignment_template_name = (
                    settings.spare_whatsapp_template_name
                )
            if not settings.spare_whatsapp_replacement_template_name:
                settings.spare_whatsapp_replacement_template_name = (
                    settings.spare_whatsapp_template_name
                )
        if settings.spare_whatsapp_template_language:
            if not settings.spare_whatsapp_assignment_template_language:
                settings.spare_whatsapp_assignment_template_language = (
                    settings.spare_whatsapp_template_language
                )
            if not settings.spare_whatsapp_replacement_template_language:
                settings.spare_whatsapp_replacement_template_language = (
                    settings.spare_whatsapp_template_language
                )
        settings.save(
            update_fields=[
                'spare_whatsapp_assignment_template_name',
                'spare_whatsapp_assignment_template_language',
                'spare_whatsapp_replacement_template_name',
                'spare_whatsapp_replacement_template_language',
            ]
        )


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0018_supportsettings_whatsapp_message_options'),
    ]

    operations = [
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_assignment_template_language',
            field=models.CharField(blank=True, default='en_US', max_length=20),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_assignment_template_name',
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_replacement_template_language',
            field=models.CharField(blank=True, default='en_US', max_length=20),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_replacement_template_name',
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.RunPython(copy_existing_spare_template, migrations.RunPython.noop),
    ]
