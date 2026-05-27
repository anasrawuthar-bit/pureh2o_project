from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client as DjangoClient
from django.test import TestCase

from accounts.models import User
from products.models import ClientProduct, Product


class WarrantyDisplayTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            username='expired_warranty_client',
            email='expired-warranty@example.com',
            password='testpass123',
            role='client',
            phone='5554443333',
            address='Warranty street',
        )
        self.product = Product.objects.create(
            name='Expired Warranty Purifier',
            description='Expired warranty test',
            image=SimpleUploadedFile(
                'expired-warranty.jpg',
                b'fake-image-content',
                content_type='image/jpeg',
            ),
        )
        self.assignment = ClientProduct.objects.create(
            client=self.client_user,
            product=self.product,
            is_active=True,
            warranty_start_date=date(2020, 1, 1),
            warranty_period_value=1,
            warranty_period_unit='months',
        )
        self.web_client = DjangoClient()
        self.web_client.force_login(self.client_user)

    def test_client_dashboard_shows_expired_warranty(self):
        response = self.web_client.get('/app/client-dashboard/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Warranty Expired')
        self.assertNotContains(response, 'Warranty Active')
        self.assertContains(response, 'Until Feb 01, 2020')

    def test_product_detail_shows_expired_warranty(self):
        response = self.web_client.get(f'/products/detail/{self.assignment.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Warranty Expired')
        self.assertNotContains(response, 'Warranty Active')
        self.assertContains(response, '1 month warranty. From Jan 01, 2020 to Feb 01, 2020')
