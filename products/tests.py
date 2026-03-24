from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client as DjangoClient
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from notifications.models import Notification
from notifications.redirects import (
    build_admin_edit_client_url,
    build_client_product_detail_url,
)
from notifications.services import collect_spare_alerts_for_user
from products.models import ClientProduct, ClientSpareSchedule, Product, Spare, SpareHistory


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

        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertIsNone(schedule.next_due_date)
        self.assertEqual(schedule.client_response, 'accepted')
        self.assertEqual(schedule.response_note, 'Technician/Company')
        self.assertIsNotNone(schedule.responded_at)

        self.assertTrue(
            SpareHistory.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
                action='pending',
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.admin,
                notification_type='spare_change',
                title='Spare Replacement Approval Needed',
            ).exists()
        )
        admin_notification = Notification.objects.filter(
            user=self.admin,
            notification_type='spare_change',
            title='Spare Replacement Approval Needed',
        ).first()
        self.assertIsNotNone(admin_notification)
        self.assertEqual(
            admin_notification.redirect_url,
            build_admin_edit_client_url(
                client_id=self.client_user.id,
                assignment_id=self.assignment.id,
                maintenance_filter='approval_pending',
            ),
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
        self.assertEqual(schedule.client_response, 'accepted')
        self.assertIsNone(schedule.next_due_date)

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

        response = self.admin_web_client.post(
            f'/products/client-product/{self.assignment.id}/spare/{self.spare.id}/respond/',
            {'action': 'accept', 'note': 'Technician: ashif'},
        )
        self.assertEqual(response.status_code, 302)
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.next_due_date, timezone.now().date() + timedelta(days=30))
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
                title='Spare Replacement Approved',
            ).exists()
        )
        client_notification = Notification.objects.filter(
            user=self.client_user,
            notification_type='spare_change',
            title='Spare Replacement Approved',
        ).first()
        self.assertIsNotNone(client_notification)
        self.assertEqual(
            client_notification.redirect_url,
            build_client_product_detail_url(self.assignment.id),
        )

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
