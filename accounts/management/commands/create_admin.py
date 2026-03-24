from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

User = get_user_model()

class Command(BaseCommand):
    help = 'Create admin user'

    def handle(self, *args, **options):
        if not User.objects.filter(username='admin').exists():
            User.objects.create_user(
                username='admin',
                email='admin@pureh2o.com',
                password='admin123',
                role='admin',
                phone='0000000000',
            )
            self.stdout.write('Admin user created successfully')
        else:
            self.stdout.write('Admin user already exists')
