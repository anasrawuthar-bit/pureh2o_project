from datetime import date, timedelta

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
from products.models import (
    ClientProduct,
    ClientSpareSchedule,
    Product,
    Spare,
    SpareHistory,
    SpareTemplate,
)


class ClientProductWarrantyTests(TestCase):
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
            'Replacement request updated. Awaiting admin approval.',
        )

        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.client_response, 'accepted')
        self.assertEqual(schedule.response_note, 'Updated technician note')
        self.assertEqual(
            SpareHistory.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
                action='pending',
            ).count(),
            1,
        )
        self.assertEqual(
            SpareHistory.objects.get(
                client_product=self.assignment,
                spare=self.spare,
                action='pending',
            ).note,
            'Updated technician note',
        )
        notifications = Notification.objects.filter(
            user=self.admin,
            notification_type='spare_change',
            title='Spare Replacement Approval Needed',
        )
        self.assertEqual(notifications.count(), 1)
        self.assertIn('Updated technician note', notifications.get().message)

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
        self.assertEqual(schedule.client_response, 'accepted')
        self.assertEqual(schedule.response_note, 'Updated technician note')
        self.assertEqual(
            SpareHistory.objects.filter(
                client_product=self.assignment,
                spare=self.spare,
                action='pending',
            ).count(),
            1,
        )
        notifications = Notification.objects.filter(
            user=self.admin,
            notification_type='spare_change',
            title='Spare Replacement Approval Needed',
        )
        self.assertEqual(notifications.count(), 1)
        self.assertIn('Updated technician note', notifications.get().message)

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
            {
                'action': 'accept',
                'note': 'Technician: ashif',
                'replacement_date': '2026-04-10',
            },
        )
        self.assertEqual(response.status_code, 302)
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.assignment,
            spare=self.spare,
        )
        self.assertEqual(schedule.next_due_date.isoformat(), '2026-05-10')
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
        response = self.web_client.get('/products/all/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Create reusable spare items in the admin panel, then attach them while adding or editing purifier machines.',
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

        response = self.web_client.get('/products/all/')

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

    def test_add_product_page_uses_consistent_english_helper_copy(self):
        response = self.web_client.get('/products/add/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Save machine details, choose reusable spare items from the library, and create new spares on this same screen when needed.',
        )
        self.assertContains(
            response,
            'Save the machine name, image, and description here. The same details will be used in the admin product list and the client assignment flow.',
        )
        self.assertContains(
            response,
            'Create spare items with a number and unit, or select any existing library item',
        )
        self.assertContains(
            response,
            'The spare library is empty. Add a spare name and duration above to create your first reusable spare.',
        )
        self.assertNotContains(response, 'Admin side-il machine details save')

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
                'image': self._image(),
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
                'image': self._image('duplicate.jpg'),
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

    def test_edit_product_page_uses_consistent_history_copy(self):
        product = Product.objects.create(
            name='Edit Ready Product',
            description='For edit screen',
            image=self._image('edit-ready.jpg'),
        )

        response = self.web_client.get(f'/products/edit/{product.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'When you save edits, the selected library items stay synced with this product.',
        )
        self.assertContains(
            response,
            'If a spare has maintenance history, the system preserves it safely even after you unselect it.',
        )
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
