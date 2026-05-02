from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0019_supportsettings_whatsapp_separate_templates'),
    ]

    operations = [
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_combined_template_language',
            field=models.CharField(blank=True, default='en_US', max_length=20),
        ),
        migrations.AddField(
            model_name='supportsettings',
            name='spare_whatsapp_combined_template_name',
            field=models.CharField(blank=True, max_length=120),
        ),
    ]
