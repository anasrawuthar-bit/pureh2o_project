from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

User = get_user_model()

class Command(BaseCommand):
    help = 'Create admin user'

    def handle(self, *args, **options):
        admin_user = User.objects.filter(username='admin').first()

        if admin_user is None:
            User.objects.create_superuser(
                username='admin',
                email='admin@pureh2o.com',
                password='admin123',
                phone='0000000000',
            )
            self.stdout.write('Admin superuser created successfully')
            return

        updated_fields = []
        if admin_user.role != 'admin':
            admin_user.role = 'admin'
            updated_fields.append('role')
        if not admin_user.is_staff:
            admin_user.is_staff = True
            updated_fields.append('is_staff')
        if not admin_user.is_superuser:
            admin_user.is_superuser = True
            updated_fields.append('is_superuser')

        if updated_fields:
            admin_user.save(update_fields=updated_fields)
            self.stdout.write('Existing admin user repaired for Django admin access')
            return

        self.stdout.write('Admin user already has Django admin access')
