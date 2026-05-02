from django.db import migrations


def sync_admin_role_permissions(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    User.objects.filter(role='admin').update(is_staff=True, is_superuser=True)
    User.objects.filter(is_superuser=True).exclude(role='admin').update(
        role='admin',
        is_staff=True,
    )


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0013_remove_supportmessage_conversation_and_more'),
    ]

    operations = [
        migrations.RunPython(sync_admin_role_permissions, migrations.RunPython.noop),
    ]
