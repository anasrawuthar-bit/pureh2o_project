from datetime import date, timedelta
import json
from unittest.mock import patch

import requests
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import QueryDict
from django.test import Client as DjangoClient
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from accounts.models import SupportSettings, User
from notifications.models import Notification
from notifications.redirects import (
    build_admin_edit_client_url,
    build_client_product_detail_url,
)
from notifications.services import collect_spare_alerts_for_user
from products.models import (
    ClientProduct,
    ClientProductWarrantyItem,
    ClientProductWarrantyReplacement,
    ClientSpareSchedule,
    Product,
    ProductVariant,
    ProductWarrantyComponent,
    Spare,
    SpareHistory,
    SpareTemplate,
)
from products.views import _create_warranty_items_for_assignment, _replace_warranty_item


class ClientProductWarrantyTests(TestCase):
    def _create_client_and_product(self, username='warranty_client'):
        client_user = User.objects.create_user(
            username=username,
            email=f'{username}@example.com',
            password='testpass123',
            role='client',
        )
        product = Product.objects.create(
            name=f'{username} RO',
            description='Test purifier',
            image=SimpleUploadedFile(
                f'{username}.jpg',
                b'fake-image-content',
                content_type='image/jpeg',
            ),
        )
        return client_user, product

    def test_warranty_end_date_supports_month_and_year_periods(self):
        client_user = User.objects.create_user(
            username='warranty_client',
            email='warranty@example.com',
            password='testpass123',
            role='client',
        )
        image = SimpleUploadedFile(
            'warranty.jpg',
            b'fake-image-content',
            content_type='image/jpeg',
        )
        product = Product.objects.create(
            name='Warranty RO',
            description='Test purifier',
            image=image,
        )

        monthly = ClientProduct.objects.create(
            client=client_user,
            product=product,
            warranty_start_date=date(2026, 1, 31),
            warranty_period_value=1,
            warranty_period_unit='months',
        )
        yearly = ClientProduct.objects.create(
            client=client_user,
            product=product,
            warranty_start_date=date(2026, 4, 15),
            warranty_period_value=1,
            warranty_period_unit='years',
        )

        self.assertEqual(monthly.warranty_end_date, date(2026, 2, 28))
        self.assertEqual(yearly.warranty_end_date, date(2027, 4, 15))
        self.assertEqual(yearly.warranty_period_label, '1 year')

    def test_warranty_active_status_uses_end_date(self):
        client_user = User.objects.create_user(
            username='warranty_status_client',
            email='warranty-status@example.com',
            password='testpass123',
            role='client',
        )
        product = Product.objects.create(
            name='Warranty Status RO',
            description='Test purifier',
            image=SimpleUploadedFile(
                'warranty-status.jpg',
                b'fake-image-content',
                content_type='image/jpeg',
            ),
        )
        expired = ClientProduct.objects.create(
            client=client_user,
            product=product,
            warranty_start_date=date(2020, 1, 1),
            warranty_period_value=1,
            warranty_period_unit='months',
        )
        active = ClientProduct.objects.create(
            client=client_user,
            product=product,
            warranty_start_date=timezone.localdate(),
            warranty_period_value=1,
            warranty_period_unit='months',
        )

        self.assertTrue(expired.has_warranty)
        self.assertFalse(expired.is_warranty_active)
        self.assertEqual(expired.warranty_status_label, 'Warranty Expired')
        self.assertTrue(active.is_warranty_active)
        self.assertEqual(active.warranty_status_label, 'Warranty Active')

    def test_assignment_can_customize_component_warranty_items(self):
        client_user, product = self._create_client_and_product('component_client')
        pump = ProductWarrantyComponent.objects.create(
            product=product,
            name='Pump',
            warranty_period_value=1,
            warranty_period_unit='years',
            include_by_default=True,
        )
        adapter = ProductWarrantyComponent.objects.create(
            product=product,
            name='Adapter',
            warranty_period_value=6,
            warranty_period_unit='months',
            include_by_default=False,
        )
        assignment = ClientProduct.objects.create(client=client_user, product=product)
        start_date = timezone.localdate()

        data = QueryDict('', mutable=True)
        data['warranty_enabled'] = 'on'
        data['warranty_component_selection_present'] = '1'
        data.setlist('warranty_component_ids', [str(adapter.id)])
        data[f'warranty_component_period_value_{adapter.id}'] = '9'
        data[f'warranty_component_period_unit_{adapter.id}'] = 'months'

        _create_warranty_items_for_assignment(
            assignment,
            data,
            {'warranty_start_date': start_date},
        )

        self.assertFalse(
            ClientProductWarrantyItem.objects.filter(
                client_product=assignment,
                source_component=pump,
            ).exists()
        )
        item = ClientProductWarrantyItem.objects.get(client_product=assignment)
        self.assertEqual(item.name, 'Adapter')
        self.assertEqual(item.warranty_period_value, 9)
        self.assertEqual(item.warranty_period_unit, 'months')
        self.assertEqual(item.warranty_start_date, start_date)

    def test_component_warranty_selection_marker_allows_no_selected_parts(self):
        client_user, product = self._create_client_and_product('no_component_client')
        ProductWarrantyComponent.objects.create(
            product=product,
            name='Pump',
            warranty_period_value=1,
            warranty_period_unit='years',
            include_by_default=True,
        )
        assignment = ClientProduct.objects.create(client=client_user, product=product)
        data = QueryDict('', mutable=True)
        data['warranty_enabled'] = 'on'
        data['warranty_component_selection_present'] = '1'

        created_items = _create_warranty_items_for_assignment(
            assignment,
            data,
            {'warranty_start_date': timezone.localdate()},
        )

        self.assertEqual(created_items, [])
        self.assertFalse(assignment.warranty_items.exists())

    def test_component_warranty_defaults_are_used_without_explicit_selection(self):
        client_user, product = self._create_client_and_product('default_component_client')
        default_component = ProductWarrantyComponent.objects.create(
            product=product,
            name='Pump',
            warranty_period_value=1,
            warranty_period_unit='years',
            include_by_default=True,
        )
        ProductWarrantyComponent.objects.create(
            product=product,
            name='Adapter',
            warranty_period_value=6,
            warranty_period_unit='months',
            include_by_default=False,
        )
        assignment = ClientProduct.objects.create(client=client_user, product=product)
        data = QueryDict('', mutable=True)
        data['warranty_enabled'] = 'on'

        _create_warranty_items_for_assignment(
            assignment,
            data,
            {'warranty_start_date': timezone.localdate()},
        )

        item = ClientProductWarrantyItem.objects.get(client_product=assignment)
        self.assertEqual(item.source_component, default_component)
        self.assertEqual(item.name, 'Pump')

    def test_under_warranty_replacement_keeps_remaining_warranty(self):
        admin = User.objects.create_user(
            username='warranty_admin',
            email='warranty_admin@example.com',
            password='testpass123',
            role='admin',
        )
        client_user, product = self._create_client_and_product('replace_client')
        assignment = ClientProduct.objects.create(client=client_user, product=product)
        item = ClientProductWarrantyItem.objects.create(
            client_product=assignment,
            name='UV Light',
            warranty_start_date=timezone.localdate() - timedelta(days=10),
            warranty_period_value=1,
            warranty_period_unit='years',
            coverage_source='included',
        )
        original_end_date = item.warranty_end_date

        replacement = _replace_warranty_item(
            item=item,
            actor=admin,
            data={
                'replacement_date': timezone.localdate().isoformat(),
                'replacement_type': 'under_warranty',
                'warranty_policy': 'remaining',
                'note': 'Replaced during warranty.',
            },
        )

        item.refresh_from_db()
        self.assertIsNotNone(item.replaced_at)
        self.assertEqual(item.replaced_on, timezone.localdate())
        self.assertEqual(replacement.new_item.replacement_of, item)
        self.assertEqual(replacement.new_item.warranty_end_date, original_end_date)
        self.assertEqual(replacement.new_item.coverage_source, 'under_warranty_replacement')

    def test_expired_warranty_must_be_replaced_as_paid_or_goodwill(self):
        admin = User.objects.create_user(
            username='expired_warranty_admin',
            email='expired_warranty_admin@example.com',
            password='testpass123',
            role='admin',
        )
        client_user, product = self._create_client_and_product('expired_replace_client')
        assignment = ClientProduct.objects.create(client=client_user, product=product)
        item = ClientProductWarrantyItem.objects.create(
            client_product=assignment,
            name='Adapter',
            warranty_start_date=date(2020, 1, 1),
            warranty_period_value=1,
            warranty_period_unit='months',
            coverage_source='included',
        )

        with self.assertRaises(ValidationError):
            _replace_warranty_item(
                item=item,
                actor=admin,
                data={
                    'replacement_date': timezone.localdate().isoformat(),
                    'replacement_type': 'under_warranty',
                    'warranty_policy': 'remaining',
                },
            )

        replacement = _replace_warranty_item(
            item=item,
            actor=admin,
            data={
                'replacement_date': timezone.localdate().isoformat(),
                'replacement_type': 'out_of_warranty',
                'warranty_policy': 'full',
                'amount': '250.00',
            },
        )

        self.assertEqual(replacement.replacement_type, 'out_of_warranty')
        self.assertEqual(replacement.amount, 250)
        self.assertEqual(replacement.new_item.coverage_source, 'out_of_warranty_replacement')
        self.assertEqual(replacement.new_item.warranty_period_value, 1)
        self.assertEqual(replacement.new_item.warranty_period_unit, 'months')

    def test_admin_can_record_warranty_replacement_from_web(self):
        admin = User.objects.create_user(
            username='web_warranty_admin',
            email='web_warranty_admin@example.com',
            password='testpass123',
            role='admin',
        )
        client_user, product = self._create_client_and_product('web_replace_client')
        assignment = ClientProduct.objects.create(client=client_user, product=product)
        item = ClientProductWarrantyItem.objects.create(
            client_product=assignment,
            name='Pump',
            warranty_start_date=timezone.localdate() - timedelta(days=1),
            warranty_period_value=1,
            warranty_period_unit='years',
            coverage_source='included',
        )
        web_client = DjangoClient()
        web_client.force_login(admin)

        response = web_client.post(
            reverse(
                'web_replace_warranty_item',
                args=[assignment.id, item.id],
            ),
            {
                'replacement_date': timezone.localdate().isoformat(),
                'replacement_type': 'under_warranty',
                'warranty_policy': 'remaining',
                'note': 'Technician changed pump.',
            },
        )

        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertIsNotNone(item.replaced_at)
        self.assertEqual(ClientProductWarrantyReplacement.objects.count(), 1)


class ProductApiTests(TestCase):
    def setUp(self):
        self.api_client = APIClient()
        self.admin_user = User.objects.create_user(
            username='product_api_admin',
            email='product_api_admin@example.com',
            password='testpass123',
            role='admin',
        )
        self.client_user = User.objects.create_user(
            username='product_api_client',
            email='product_api_client@example.com',
            password='testpass123',
            role='client',
        )

    def test_admin_can_create_product_with_image_and_spares_json(self):
        self.api_client.force_authenticate(user=self.admin_user)
        response = self.api_client.post(
            '/products/api/products/',
            {
                'name': 'Native API RO',
                'description': 'Created from mobile admin.',
                'image': SimpleUploadedFile(
                    'native-api-ro.gif',
                    (
                        b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00'
                        b'\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00'
                        b'\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02L\x01\x00;'
                    ),
                    content_type='image/gif',
                ),
                'spares_json': json.dumps(
                    [
                        {
                            'name': 'Sediment Filter',
                            'duration': '180 day(s)',
                            'duration_days': 180,
                        },
                        {
                            'name': 'Membrane',
                            'duration': '1 year',
                            'duration_days': 365,
                        },
                    ]
                ),
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, 201, response.data)
        product = Product.objects.get(name='Native API RO')
        self.assertTrue(product.image)
        self.assertEqual(product.spares.count(), 2)
        self.assertEqual(SpareTemplate.objects.count(), 2)
        self.assertTrue(
            product.spares.filter(
                template__name__iexact='Sediment Filter',
                template__duration_days=180,
            ).exists()
        )
        self.assertIn('template_id', response.data['spares'][0])

    def test_spare_library_api_reuses_universal_spare_for_multiple_products(self):
        self.api_client.force_authenticate(user=self.admin_user)
        shared_template = SpareTemplate.objects.create(
            name='Carbon Block',
            duration='6 Months',
            duration_days=180,
        )
        first_image = SimpleUploadedFile(
            'first-library-product.gif',
            (
                b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00'
                b'\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00'
                b'\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02L\x01\x00;'
            ),
            content_type='image/gif',
        )
        second_image = SimpleUploadedFile(
            'second-library-product.gif',
            (
                b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00'
                b'\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00'
                b'\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02L\x01\x00;'
            ),
            content_type='image/gif',
        )

        first_response = self.api_client.post(
            '/products/api/products/',
            {
                'name': 'Library Product One',
                'description': 'Uses template ids.',
                'image': first_image,
                'spare_template_ids_json': json.dumps([shared_template.id]),
            },
            format='multipart',
        )
        second_response = self.api_client.post(
            '/products/api/products/',
            {
                'name': 'Library Product Two',
                'description': 'Uses API spare data.',
                'image': second_image,
                'spares_json': json.dumps(
                    [
                        {
                            'name': 'carbon block',
                            'duration': '6 months',
                            'duration_days': 180,
                        }
                    ]
                ),
            },
            format='multipart',
        )

        self.assertEqual(first_response.status_code, 201, first_response.data)
        self.assertEqual(second_response.status_code, 201, second_response.data)
        self.assertEqual(
            SpareTemplate.objects.filter(duration_days=180).count(),
            1,
        )
        self.assertEqual(
            Product.objects.get(name='Library Product One').spares.get().template_id,
            shared_template.id,
        )
        self.assertEqual(
            Product.objects.get(name='Library Product Two').spares.get().template_id,
            shared_template.id,
        )

    def test_admin_can_fetch_spare_library(self):
        self.api_client.force_authenticate(user=self.admin_user)
        SpareTemplate.objects.create(
            name='UV Lamp',
            duration='Year',
            duration_days=365,
        )

        response = self.api_client.get('/products/api/spare-templates/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]['name'], 'UV Lamp')

    def test_client_cannot_create_product(self):
        self.api_client.force_authenticate(user=self.client_user)
        response = self.api_client.post(
            '/products/api/products/',
            {
                'name': 'Client Product',
                'description': 'Should not be allowed.',
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, 403)


class SpareScheduleApiTests(TestCase):
    def setUp(self):
        self.api_client = APIClient()
        self.admin = User.objects.create_user(
            username='admin_user',
            email='admin@example.com',
            password='testpass123',
            role='admin',
        )
        self.client_user = User.objects.create_user(
            username='client_user',
            email='client@example.com',
            password='testpass123',
            role='client',
            phone='5552003000',
            address='Client street 1',
            spare_alert_lead_days=7,
        )
        image = SimpleUploadedFile(
            'test.jpg',
            b'fake-image-content',
            content_type='image/jpeg',
        )
        self.product = Product.objects.create(
            name='RO Purifier',
            description='Test purifier',
            image=image,
        )
        self.spare = Spare.objects.create(
            product=self.product,
            name='Carbon Filter',
            duration='Monthly',
            duration_days=30,
        )
        self.assignment = ClientProduct.objects.create(
            client=self.client_user,
            product=self.product,
            is_active=True,
        )
        ClientProduct.objects.filter(id=self.assignment.id).update(
            assigned_date=timezone.now() - timedelta(days=40)
        )
        self.assignment.refresh_from_db()
        self.web_client = DjangoClient()
        self.web_client.force_login(self.client_user)
        self.admin_web_client = DjangoClient()
        self.admin_web_client.force_login(self.admin)

    def _schedule_url(self):
        return f'/api/client-products/{self.assignment.id}/spares/{self.spare.id}/schedule/'

    def _respond_url(self):
        return f'/api/client-products/{self.assignment.id}/spares/{self.spare.id}/respond/'

    def test_collect_alerts_uses_custom_schedule(self):
        target_due_date = timezone.now().date() + timedelta(days=5)
        ClientSpareSchedule.objects.create(
            client_product=self.assignment,
            spare=self.spare,
            custom_duration_days=10,
            custom_duration_label='10 Day Custom',
            next_due_date=target_due_date,
        )

        alerts = collect_spare_alerts_for_user(self.client_user)
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert['due_date'], target_due_date)
        self.assertEqual(alert['duration_days'], 10)
        self.assertEqual(alert['duration'], '10 Day Custom')
        self.assertEqual(alert['status'], 'due_soon')

    def test_update_spare_schedule_creates_history(self):
        self.api_client.force_authenticate(user=self.admin)
        payload = {
            'duration_label': '45 Day Cycle',
            'duration_days': 45,
            'next_due_date': '2026-03-30',
            'note': 'Client requested custom plan',
        }
        response = self.api_client.patch(self._schedule_url(), payload, format='json')
        self.assertEqual(response.status_code, 200)

        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.custom_duration_label, '45 Day Cycle')
        self.assertEqual(schedule.custom_duration_days, 45)
        self.assertEqual(schedule.next_due_date.isoformat(), '2026-03-30')

        history = SpareHistory.objects.filter(
            client_product=self.assignment,
            spare=self.spare,
            action='schedule_updated',
        ).first()
        self.assertIsNotNone(history)
        self.assertEqual(history.note, 'Client requested custom plan')

    def test_client_cannot_update_spare_schedule(self):
        self.api_client.force_authenticate(user=self.client_user)
        response = self.api_client.patch(
            self._schedule_url(),
            {'duration_days': 35},
            format='json',
        )
        self.assertEqual(response.status_code, 403)

    def test_client_accept_creates_approval_request(self):
        self.api_client.force_authenticate(user=self.client_user)
        response = self.api_client.post(
            self._respond_url(),
            {'action': 'accept', 'note': 'Technician/Company'},
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data['message'],
            'Spare marked as replaced. Next due date moved forward.',
        )

        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        expected_due = timezone.now().date() + timedelta(days=self.spare.duration_days)
        self.assertEqual(schedule.next_due_date, expected_due)
        self.assertEqual(schedule.client_response, 'pending')

        self.assertTrue(
            SpareHistory.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
                action='accepted',
                note='Technician/Company',
            ).exists()
        )
        admin_notification = Notification.objects.filter(
            user=self.admin,
            notification_type='spare_change',
            title='Spare Replaced by Customer',
        ).first()
        self.assertIsNotNone(admin_notification)
        self.assertEqual(
            admin_notification.redirect_url,
            build_admin_edit_client_url(
                client_id=self.client_user.id,
                assignment_id=self.assignment.id,
            ),
        )
        self.assertFalse(
            Notification.objects.filter(
                user=self.client_user,
                notification_type='spare_change',
            ).exists()
        )

    def test_client_redo_updates_existing_approval_request(self):
        self.api_client.force_authenticate(user=self.client_user)
        first_response = self.api_client.post(
            self._respond_url(),
            {'action': 'accept', 'note': 'Technician/Company'},
            format='json',
        )
        self.assertEqual(first_response.status_code, 200)

        second_response = self.api_client.post(
            self._respond_url(),
            {'action': 'accept', 'note': 'Updated technician note'},
            format='json',
        )
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(
            second_response.data['message'],
            'Spare marked as replaced. Next due date moved forward.',
        )

        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.client_response, 'pending')
        self.assertEqual(
            SpareHistory.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
                action='accepted',
            ).count(),
            2,
        )

    def test_admin_api_accept_requires_technician_name(self):
        self.api_client.force_authenticate(user=self.admin)
        response = self.api_client.post(
            self._respond_url(),
            {'action': 'accept'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('note', response.data)

    def test_client_deny_is_blocked(self):
        self.api_client.force_authenticate(user=self.client_user)
        response = self.api_client.post(
            self._respond_url(),
            {'action': 'deny', 'note': 'Need service visit first'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('action', response.data)

    def test_client_web_mark_replaced_creates_approval_request(self):
        response = self.web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {'action': 'accept', 'note': 'Technician/Company'},
        )
        self.assertEqual(response.status_code, 302)
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.client_response, 'pending')
        self.assertEqual(
            schedule.next_due_date,
            timezone.now().date() + timedelta(days=self.spare.duration_days),
        )
        self.assertFalse(
            Notification.objects.filter(
                user=self.client_user,
                notification_type='spare_change',
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.admin,
                notification_type='spare_change',
                title='Spare Replaced by Customer',
            ).exists()
        )

    def test_client_web_redo_updates_existing_approval_request(self):
        url = f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/'
        first_response = self.web_client.post(
            url,
            {'action': 'accept', 'note': 'Technician/Company'},
        )
        self.assertEqual(first_response.status_code, 302)

        second_response = self.web_client.post(
            url,
            {'action': 'accept', 'note': 'Updated technician note'},
        )
        self.assertEqual(second_response.status_code, 302)

        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.client_response, 'pending')
        self.assertEqual(
            SpareHistory.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
                action='accepted',
            ).count(),
            2,
        )
        notifications = Notification.objects.filter(
            user=self.admin,
            notification_type='spare_change',
            title='Spare Replaced by Customer',
        )
        self.assertEqual(notifications.count(), 2)
        self.assertIn('Updated technician note', notifications.order_by('-created_at').first().message)

    def test_client_api_accept_requires_technician_or_company_name(self):
        self.api_client.force_authenticate(user=self.client_user)
        response = self.api_client.post(
            self._respond_url(),
            {'action': 'accept'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('note', response.data)

    def test_client_web_deny_is_blocked(self):
        response = self.web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {'action': 'deny', 'note': 'No longer needed'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ClientSpareSchedule.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
                client_response='denied',
            ).exists()
        )

    def test_admin_web_mark_replaced_requires_technician_name(self):
        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {'action': 'accept'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ClientSpareSchedule.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
            ).exists()
        )

    def test_admin_web_mark_replaced_saves_technician_name(self):
        self.web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {'action': 'accept', 'note': 'Technician/Company'},
        )
        replacement_date = timezone.now().date()

        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {
                'action': 'accept',
                'note': 'Technician: ashif',
                'replacement_date': replacement_date.isoformat(),
            },
        )
        self.assertEqual(response.status_code, 302)
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.next_due_date, replacement_date + timedelta(days=30))
        latest_history = SpareHistory.objects.filter(
            client_product=self.assignment,
            spare=self.spare,
            action='accepted',
        ).first()
        self.assertIsNotNone(latest_history)
        self.assertEqual(latest_history.note, 'Technician: ashif')
        self.assertEqual(schedule.client_response, 'pending')
        self.assertEqual(schedule.response_note, '')
        self.assertTrue(
            Notification.objects.filter(
                user=self.client_user,
                notification_type='spare_change',
                title='Spare Replaced',
            ).exists()
        )
        client_notification = Notification.objects.filter(
            user=self.client_user,
            notification_type='spare_change',
            title='Spare Replaced',
        ).first()
        self.assertIsNotNone(client_notification)
        self.assertEqual(
            client_notification.redirect_url,
            build_client_product_detail_url(self.assignment.id),
        )

    def test_admin_web_mark_replaced_rejects_future_replacement_date(self):
        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {
                'action': 'accept',
                'note': 'Technician: ashif',
                'replacement_date': (timezone.now().date() + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ClientSpareSchedule.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
            ).exists()
        )

    def test_admin_web_mark_replaced_rejects_date_before_replacement_window(self):
        due_date = self.assignment.assigned_date.date() + timedelta(days=self.spare.duration_days)
        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {
                'action': 'accept',
                'note': 'Technician: ashif',
                'replacement_date': (due_date - timedelta(days=31)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ClientSpareSchedule.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
            ).exists()
        )

    def test_admin_web_mark_replaced_rejects_invalid_replacement_date(self):
        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {
                'action': 'accept',
                'note': 'Technician: ashif',
                'replacement_date': '10-04-2026',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ClientSpareSchedule.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
            ).exists()
        )

    @patch('accounts.whatsapp_bridge.ensure_bridge_running', return_value=False)
    @patch(
        'accounts.whatsapp_bridge.requests.request',
        side_effect=requests.ConnectionError(
            "HTTPConnectionPool(host='127.0.0.1', port=3001): Max retries exceeded "
            "(Caused by NewConnectionError('[WinError 10061] Connection refused'))"
        ),
    )
    def test_client_web_mark_replaced_hides_whatsapp_bridge_errors(self, mock_request, mock_autostart):
        self.client_user.phone = '+919876543210'
        self.client_user.save(update_fields=['phone'])
        SupportSettings.objects.update_or_create(
            id=1,
            defaults={
                'whatsapp_messages_enabled': True,
                'whatsapp_replacement_messages_enabled': True,
            },
        )

        response = self.web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {'action': 'accept', 'note': 'Technician: Self'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        queued_messages = list(get_messages(response.wsgi_request))
        self.assertEqual([msg.message for msg in queued_messages], [f'{self.spare.name} marked as replaced.'])
        self.assertEqual(len(mock_request.call_args_list), 1)
        for forbidden in ('WhatsApp', '127.0.0.1', 'HTTPConnectionPool', 'npm start', 'WinError', 'was not sent'):
            self.assertNotContains(response, forbidden)

    @patch('accounts.whatsapp_bridge.ensure_bridge_running', return_value=False)
    @patch(
        'accounts.whatsapp_bridge.requests.request',
        side_effect=requests.ConnectionError(
            "HTTPConnectionPool(host='127.0.0.1', port=3001): Max retries exceeded "
            "(Caused by NewConnectionError('[WinError 10061] Connection refused'))"
        ),
    )
    def test_admin_web_mark_replaced_shows_clean_whatsapp_warning_reason(self, mock_request, mock_autostart):
        self.client_user.phone = '+919876543210'
        self.client_user.save(update_fields=['phone'])
        SupportSettings.objects.update_or_create(
            id=1,
            defaults={
                'whatsapp_messages_enabled': True,
                'whatsapp_replacement_messages_enabled': True,
            },
        )

        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {'action': 'accept', 'note': 'Technician: ashif'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'{self.spare.name} marked as replaced.')
        self.assertContains(
            response,
            f'{self.spare.name} replacement was saved, but the WhatsApp notification could not be sent. '
            'Reason: WhatsApp service is offline or unreachable. Open WhatsApp Hub to reconnect it.',
        )
        for forbidden in ('127.0.0.1', 'HTTPConnectionPool', 'cd whatsapp_bridge', 'npm start', 'WinError'):
            self.assertNotContains(response, forbidden)

    def test_client_api_mark_replaced_within_replacement_window_is_allowed(self):
        ClientSpareSchedule.objects.create(
            client_product=self.assignment,
            spare=self.spare,
            next_due_date=timezone.now().date() + timedelta(days=3),
        )
        self.api_client.force_authenticate(user=self.client_user)

        response = self.api_client.post(
            self._respond_url(),
            {'action': 'accept', 'note': 'Technician/Company'},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.client_response, 'pending')
        self.assertEqual(
            schedule.next_due_date,
            timezone.now().date() + timedelta(days=self.spare.duration_days),
        )

    def test_client_api_mark_replaced_before_replacement_window_is_blocked(self):
        ClientSpareSchedule.objects.create(
            client_product=self.assignment,
            spare=self.spare,
            next_due_date=timezone.now().date() + timedelta(days=31),
        )
        self.api_client.force_authenticate(user=self.client_user)

        response = self.api_client.post(
            self._respond_url(),
            {'action': 'accept', 'note': 'Technician/Company'},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('replacement_date', response.data)
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.client_response, 'pending')

    def test_client_product_detail_shows_mark_replaced_within_replacement_window(self):
        ClientSpareSchedule.objects.create(
            client_product=self.assignment,
            spare=self.spare,
            next_due_date=timezone.now().date() + timedelta(days=3),
        )

        response = self.web_client.get(f'/products/detail/{self.assignment.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Mark Replaced')

    def test_client_product_detail_hides_mark_replaced_before_replacement_window(self):
        ClientSpareSchedule.objects.create(
            client_product=self.assignment,
            spare=self.spare,
            next_due_date=timezone.now().date() + timedelta(days=31),
        )

        response = self.web_client.get(f'/products/detail/{self.assignment.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Mark Replaced')
        self.assertNotContains(response, 'Redo Request')

    def test_web_schedule_update_endpoint_sets_due_date(self):
        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/schedule/',
            {
                'duration_label': 'Custom Cycle',
                'duration_days': '40',
                'next_due_date': '2026-05-01',
            },
        )
        self.assertEqual(response.status_code, 302)
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.custom_duration_label, 'Custom Cycle')
        self.assertEqual(schedule.custom_duration_days, 40)
        self.assertEqual(schedule.next_due_date.isoformat(), '2026-05-01')


class ProductSpareLibraryTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='product_admin',
            email='product_admin@example.com',
            password='testpass123',
            role='admin',
        )
        self.client_user = User.objects.create_user(
            username='product_client',
            email='product_client@example.com',
            password='testpass123',
            role='client',
            phone='5551002000',
            address='Client road',
        )
        self.web_client = DjangoClient()
        self.web_client.force_login(self.admin)

    def _image(self, filename='product.jpg'):
        return SimpleUploadedFile(
            filename,
            b'fake-image-content',
            content_type='image/jpeg',
        )

    def test_all_products_post_creates_spare_template(self):
        response = self.web_client.post(
            '/products/all/',
            {
                'spare_name': 'Sediment Filter',
                'spare_duration_value': '10',
                'spare_duration_unit': 'months',
            },
        )

        self.assertEqual(response.status_code, 302)
        template = SpareTemplate.objects.get(name='Sediment Filter')
        self.assertEqual(template.duration, '10 Months')
        self.assertEqual(template.duration_days, 300)

    def test_all_products_post_creates_spare_template_with_days_unit(self):
        response = self.web_client.post(
            '/products/all/',
            {
                'spare_name': 'UV Lamp',
                'spare_duration_value': '45',
                'spare_duration_unit': 'days',
            },
        )

        self.assertEqual(response.status_code, 302)
        template = SpareTemplate.objects.get(name='UV Lamp')
        self.assertEqual(template.duration, '45 Days')
        self.assertEqual(template.duration_days, 45)

    def test_all_products_page_uses_consistent_english_helper_copy(self):
        response = self.web_client.get('/products/all/?tab=spares')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Create Reusable Spare Items',
        )
        self.assertContains(
            response,
            'Enter a spare name, set the replacement interval in days or months, and save it to the library.',
        )
        self.assertContains(
            response,
            'The spare library is empty. Create your first reusable spare item here.',
        )
        self.assertNotContains(response, 'Admin-il reusable spare items create')

    def test_all_products_page_shows_product_spare_details(self):
        product = Product.objects.create(
            name='PureH2O Spare Ready',
            description='Product with spare details',
            image=self._image('spare-ready.jpg'),
        )
        Spare.objects.create(
            product=product,
            name='Carbon Filter',
            duration='6 Months',
            duration_days=180,
        )

        response = self.web_client.get('/products/all/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Spare Details')
        self.assertContains(response, 'Carbon Filter')
        self.assertContains(response, '6 Months / 180 day(s)')

    def test_all_products_page_prefills_form_when_editing_spare(self):
        template = SpareTemplate.objects.create(
            name='Carbon Filter',
            duration='Month',
            duration_days=30,
        )

        response = self.web_client.get('/products/all/', {'edit_spare': template.id})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Spare Library Item')
        self.assertContains(response, 'value="Carbon Filter"')
        self.assertContains(response, 'Update Spare Item')
        self.assertContains(response, 'Cancel Editing')

    def test_all_products_post_updates_spare_template_and_linked_spares(self):
        template = SpareTemplate.objects.create(
            name='Carbon Filter',
            duration='Month',
            duration_days=30,
        )
        product = Product.objects.create(
            name='PureH2O Existing',
            description='Existing purifier',
            image=self._image('existing.jpg'),
        )
        linked_spare = Spare.objects.create(
            product=product,
            template=template,
            name='Carbon Filter',
            duration='Month',
            duration_days=30,
        )

        response = self.web_client.post(
            '/products/all/',
            {
                'spare_template_id': str(template.id),
                'spare_name': 'Carbon Filter Plus',
                'spare_duration_value': '6',
                'spare_duration_unit': 'months',
            },
        )

        self.assertEqual(response.status_code, 302)
        template.refresh_from_db()
        linked_spare.refresh_from_db()
        self.assertEqual(template.name, 'Carbon Filter Plus')
        self.assertEqual(template.duration, '6 Months')
        self.assertEqual(template.duration_days, 180)
        self.assertEqual(linked_spare.name, 'Carbon Filter Plus')
        self.assertEqual(linked_spare.duration, '6 Months')
        self.assertEqual(linked_spare.duration_days, 180)

    def test_delete_spare_template_blocks_when_attached_to_purifier_machine(self):
        template = SpareTemplate.objects.create(
            name='Carbon Filter',
            duration='Month',
            duration_days=30,
        )
        product = Product.objects.create(
            name='PureH2O Existing',
            description='Existing purifier',
            image=self._image('existing-spare.jpg'),
        )
        Spare.objects.create(
            product=product,
            template=template,
            name='Carbon Filter',
            duration='Month',
            duration_days=30,
        )

        response = self.web_client.post(
            f'/products/spares/delete/{template.id}/',
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(SpareTemplate.objects.filter(id=template.id).exists())
        self.assertContains(
            response,
            'Cannot delete Carbon Filter because it is still used in 1 purifier machine: PureH2O Existing. Remove it from those purifier machines first.',
        )

    def test_all_products_page_shows_spare_delete_warning_for_used_template(self):
        template = SpareTemplate.objects.create(
            name='Carbon Filter',
            duration='Month',
            duration_days=30,
        )
        product = Product.objects.create(
            name='PureH2O Existing',
            description='Existing purifier',
            image=self._image('existing-warning.jpg'),
        )
        Spare.objects.create(
            product=product,
            template=template,
            name='Carbon Filter',
            duration='Month',
            duration_days=30,
        )

        response = self.web_client.get('/products/all/?tab=spares')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Used in 1 purifier machine(s): PureH2O Existing.',
        )
        self.assertContains(
            response,
            'Cannot delete Carbon Filter because it is still used in 1 purifier machine: PureH2O Existing. Remove it from those purifier machines first.',
        )

    def test_delete_spare_template_succeeds_when_unused(self):
        template = SpareTemplate.objects.create(
            name='Unused Filter',
            duration='Year',
            duration_days=365,
        )

        response = self.web_client.post(
            f'/products/spares/delete/{template.id}/',
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(SpareTemplate.objects.filter(id=template.id).exists())
        self.assertContains(response, 'Unused Filter deleted from the spare library.')

    def test_add_product_page_uses_compact_roadmap_wizard(self):
        response = self.web_client.get('/products/add/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Preliminary Info')
        self.assertContains(response, 'Spares')
        self.assertContains(response, 'Machine Photos')
        self.assertContains(response, 'Covered Parts')
        self.assertContains(response, 'data-step-panel="0"', html=False)
        self.assertContains(response, 'data-step-panel="1" class="d-none" hidden', html=False)
        self.assertContains(response, 'data-step-panel="2" class="d-none" hidden', html=False)
        self.assertContains(response, 'data-step-panel="3" class="d-none" hidden', html=False)
        self.assertNotContains(response, 'Admin side-il machine details save')
        self.assertNotContains(
            response,
            'Save machine details, choose reusable spare items from the library, and create new spares on this same screen when needed.',
        )

    def test_add_product_opens_variant_step_when_variant_photo_missing(self):
        response = self.web_client.post(
            '/products/add/',
            {
                'name': 'Missing Photo Purifier',
                'description': 'Variant error should land on step 3',
                'variant_key': ['white-row'],
                'variant_name': ['White'],
                'variant_is_active': ['white-row'],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'showStep(2, true);')
        self.assertContains(response, 'Add a photo for &quot;White&quot;.')

    def test_add_product_page_lists_previously_added_covered_parts(self):
        older = Product.objects.create(name='Older Machine', description='Old model')
        newer = Product.objects.create(name='Newer Machine', description='New model')
        ProductWarrantyComponent.objects.create(
            product=older,
            name='Booster Pump',
            warranty_period_value=1,
            warranty_period_unit='years',
            include_by_default=True,
        )
        ProductWarrantyComponent.objects.create(
            product=newer,
            name='Booster Pump',
            warranty_period_value=18,
            warranty_period_unit='months',
            include_by_default=False,
        )
        ProductWarrantyComponent.objects.create(
            product=newer,
            name='UV Lamp',
            warranty_period_value=2,
            warranty_period_unit='years',
            include_by_default=True,
        )

        response = self.web_client.get('/products/add/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="warrantyPresetPool"', html=False)
        self.assertContains(response, 'data-part-name="Booster Pump"', html=False)
        self.assertContains(response, 'data-period-value="18"', html=False)
        self.assertContains(response, 'data-period-unit="months"', html=False)
        self.assertContains(response, 'data-part-name="UV Lamp"', html=False)
        self.assertEqual(len(response.context['reusable_warranty_components']), 2)

    def test_add_product_page_starts_with_one_blank_variant_and_add_card(self):
        response = self.web_client.get('/products/add/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="variant_key" value="new-1"', html=False)
        self.assertContains(response, 'product-variant-add-card')
        self.assertContains(response, 'Add another color')
        self.assertContains(response, 'variant-photo-edit-btn')
        self.assertContains(response, 'fa-pen')
        self.assertNotContains(response, 'data-variant-image-input required', html=False)

    def test_add_product_attaches_selected_and_new_spares(self):
        existing_template = SpareTemplate.objects.create(
            name='Carbon Filter',
            duration='6 Months',
            duration_days=180,
        )

        response = self.web_client.post(
            '/products/add/',
            {
                'name': 'PureH2O Prime',
                'description': 'New purifier machine',
                'spare_template_ids': [str(existing_template.id)],
                'new_spare_name': ['UV Lamp'],
                'new_spare_duration_value': ['12'],
                'new_spare_duration_unit': ['months'],
                'variant_key': ['white-row'],
                'variant_name': ['White'],
                'variant_is_active': ['white-row'],
                'variant_image_white-row': self._image('prime-white.jpg'),
            },
        )

        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name='PureH2O Prime')
        spare_names = set(product.spares.values_list('name', flat=True))
        self.assertEqual(spare_names, {'Carbon Filter', 'UV Lamp'})
        self.assertTrue(
            SpareTemplate.objects.filter(
                name='UV Lamp',
                duration='12 Months',
                duration_days=360,
            ).exists()
        )

    def test_add_product_saves_color_variants(self):
        response = self.web_client.post(
            '/products/add/',
            {
                'name': 'Color Ready Purifier',
                'description': 'Product with selectable colors',
                'variant_key': ['white-row', 'black-row'],
                'variant_name': ['White', 'Black'],
                'variant_is_active': ['white-row', 'black-row'],
                'variant_image_white-row': self._image('color-white.jpg'),
                'variant_image_black-row': self._image('color-black.jpg'),
            },
        )

        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name='Color Ready Purifier')
        variants = {
            variant.name: (bool(variant.image), variant.is_active)
            for variant in product.variants.all()
        }
        self.assertEqual(
            variants,
            {
                'Black': (True, True),
                'White': (True, True),
            },
        )

    def test_add_product_ignores_blank_variant_cards(self):
        response = self.web_client.post(
            '/products/add/',
            {
                'name': 'Single Filled Variant Purifier',
                'description': 'Blank cards should not be saved',
                'variant_key': ['white-row', 'blank-row'],
                'variant_name': ['White', ''],
                'variant_is_active': ['white-row', 'blank-row'],
                'variant_image_white-row': self._image('single-white.jpg'),
            },
        )

        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name='Single Filled Variant Purifier')
        self.assertEqual(list(product.variants.values_list('name', flat=True)), ['White'])

    def test_edit_product_keeps_assigned_removed_variant_inactive(self):
        product = Product.objects.create(
            name='Assigned Variant Product',
            description='Variant assigned product',
            image=self._image('assigned-variant.jpg'),
        )
        assigned_variant = ProductVariant.objects.create(
            product=product,
            name='White',
            color_code='#FFFFFF',
        )
        removable_variant = ProductVariant.objects.create(
            product=product,
            name='Black',
            color_code='#111827',
        )
        ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            variant=assigned_variant,
            is_active=True,
        )

        response = self.web_client.post(
            f'/products/edit/{product.id}/',
            {
                'name': 'Assigned Variant Product',
                'description': 'Variant assigned product',
                'variant_key': [f'existing-{removable_variant.id}'],
                'variant_id': [str(removable_variant.id)],
                'variant_name': ['Black'],
                'variant_is_active': [f'existing-{removable_variant.id}'],
            },
        )

        self.assertEqual(response.status_code, 302)
        assigned_variant.refresh_from_db()
        removable_variant.refresh_from_db()
        self.assertFalse(assigned_variant.is_active)
        self.assertTrue(removable_variant.is_active)
        self.assertTrue(ProductVariant.objects.filter(id=assigned_variant.id).exists())

    def test_add_product_blocks_duplicate_name_case_insensitively(self):
        Product.objects.create(
            name='PureH2O Prime',
            description='Existing purifier',
            image=self._image('original.jpg'),
        )

        response = self.web_client.post(
            '/products/add/',
            {
                'name': 'pureh2o prime',
                'description': 'Duplicate purifier machine',
                'variant_key': ['white-row'],
                'variant_name': ['White'],
                'variant_is_active': ['white-row'],
                'variant_image_white-row': self._image('duplicate-white.jpg'),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Product.objects.filter(name__iexact='PureH2O Prime').count(), 1)
        self.assertContains(
            response,
            'A purifier machine named &quot;pureh2o prime&quot; already exists.',
        )

    def test_edit_product_preserves_history_backed_spares_when_unselected(self):
        product = Product.objects.create(
            name='Legacy Product',
            description='Before edit',
            image=self._image('legacy.jpg'),
        )
        blocked_spare = Spare.objects.create(
            product=product,
            name='Legacy Filter',
            duration='Month',
            duration_days=30,
        )
        removable_spare = Spare.objects.create(
            product=product,
            name='Old Sediment',
            duration='Year',
            duration_days=365,
        )
        assignment = ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            is_active=True,
        )
        SpareHistory.objects.create(
            client_product=assignment,
            spare=blocked_spare,
            actor=self.admin,
            action='pending',
            note='History keeps this spare safe',
        )
        replacement_template = SpareTemplate.objects.create(
            name='Carbon Filter',
            duration='6 Months',
            duration_days=180,
        )

        response = self.web_client.post(
            f'/products/edit/{product.id}/',
            {
                'name': 'Legacy Product Updated',
                'description': 'After edit',
                'spare_template_ids': [str(replacement_template.id)],
            },
        )

        self.assertEqual(response.status_code, 302)
        product.refresh_from_db()
        remaining_spares = set(product.spares.values_list('name', flat=True))
        self.assertEqual(remaining_spares, {'Legacy Filter', 'Carbon Filter'})
        self.assertFalse(
            product.spares.filter(name='Old Sediment').exists()
        )

    def test_edit_product_blocks_duplicate_name_from_another_machine(self):
        existing_product = Product.objects.create(
            name='PureH2O Prime',
            description='Existing purifier',
            image=self._image('existing-unique.jpg'),
        )
        editable_product = Product.objects.create(
            name='PureH2O Basic',
            description='Editable purifier',
            image=self._image('editable-unique.jpg'),
        )

        response = self.web_client.post(
            f'/products/edit/{editable_product.id}/',
            {
                'name': existing_product.name,
                'description': 'Updated description',
            },
        )

        self.assertEqual(response.status_code, 200)
        editable_product.refresh_from_db()
        self.assertEqual(editable_product.name, 'PureH2O Basic')
        self.assertContains(
            response,
            'A purifier machine named &quot;PureH2O Prime&quot; already exists.',
        )

    def test_edit_product_page_shows_roadmap_and_history_note(self):
        product = Product.objects.create(
            name='Edit Ready Product',
            description='For edit screen',
            image=self._image('edit-ready.jpg'),
        )

        response = self.web_client.get(f'/products/edit/{product.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Preliminary Info')
        self.assertContains(response, 'Save Changes')
        self.assertContains(response, 'History-backed spares stay preserved automatically.')
        self.assertNotContains(response, 'Edit save à´šàµ†à´¯àµà´¤')

    def test_delete_product_blocks_when_active_client_assignments_exist(self):
        product = Product.objects.create(
            name='Assigned Purifier',
            description='Assigned product',
            image=self._image('assigned-delete.jpg'),
        )
        ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            is_active=True,
        )

        response = self.web_client.post(
            f'/products/delete/{product.id}/',
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Product.objects.filter(id=product.id).exists())
        self.assertContains(
            response,
            'Cannot delete Assigned Purifier because it is still assigned to 1 client profile: product_client. Remove it from those profiles first.',
        )

    def test_all_products_page_uses_product_delete_warning_only_on_click(self):
        product = Product.objects.create(
            name='Assigned Purifier',
            description='Assigned product',
            image=self._image('assigned-card.jpg'),
        )
        ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            is_active=True,
        )

        response = self.web_client.get('/products/all/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Cannot delete Assigned Purifier because it is still assigned to 1 client profile: product_client. Remove it from those profiles first.',
        )
        self.assertNotContains(
            response,
            'Remove this product from 1 assigned client profile(s) before deleting it.',
        )

    def test_all_products_delete_prompt_uses_custom_modal(self):
        response = self.web_client.get('/products/all/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="catalogDeletePromptModal"', html=False)
        self.assertContains(response, 'handleCatalogDeleteAttempt')
        self.assertNotContains(response, 'window.alert(')
        self.assertNotContains(response, 'window.confirm(')

    def test_all_products_single_search_result_uses_feature_card_layout(self):
        Product.objects.create(
            name='SkyLand',
            description='SkyLand purifier',
            image=self._image('single-skyland.jpg'),
        )

        response = self.web_client.get('/products/all/', {'q': 'skyland'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'product-grid product-grid-single')

    def test_delete_product_succeeds_after_assignment_removed(self):
        product = Product.objects.create(
            name='Removable Purifier',
            description='Assigned product',
            image=self._image('removable-delete.jpg'),
        )
        assignment = ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            is_active=True,
        )
        assignment.is_active = False
        assignment.save(update_fields=['is_active'])

        response = self.web_client.post(
            f'/products/delete/{product.id}/',
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Product.objects.filter(id=product.id).exists())
        self.assertContains(response, 'Product deleted successfully!')
        self.assertNotContains(response, 'Edit save ചെയ്ത')
