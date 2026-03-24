from datetime import timedelta
import json

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.test import Client as DjangoClient
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    ProfileChangeHistory,
    SupportCallLog,
    SupportSettings,
    User,
)
from notifications.models import Notification
from notifications.redirects import (
    build_admin_edit_client_url,
    build_pending_approvals_url,
)
from products.models import ClientProduct, ClientSpareSchedule, Product, Spare, SpareHistory


class ProfileHistoryTests(TestCase):
    def setUp(self):
        self.api_client = APIClient()
        self.user = User.objects.create_user(
            username='client_user',
            email='client@example.com',
            password='testpass123',
            role='client',
            phone='1234567890',
            address='Old Address',
            spare_alert_lead_days=30,
        )
        self.api_client.force_authenticate(user=self.user)

    def test_profile_update_creates_history_entries(self):
        payload = {
            'phone': '9999999999',
            'address': 'New Address',
            'spare_alert_lead_days': 15,
        }
        response = self.api_client.put('/api/auth/profile/update/', payload, format='json')
        self.assertEqual(response.status_code, 200)

        history_fields = list(
            ProfileChangeHistory.objects.filter(user=self.user).values_list(
                'field_name',
                flat=True,
            )
        )
        self.assertIn('phone', history_fields)
        self.assertIn('address', history_fields)
        self.assertIn('spare_alert_lead_days', history_fields)

    def test_profile_history_endpoint_returns_entries(self):
        ProfileChangeHistory.objects.create(
            user=self.user,
            changed_by=self.user,
            field_name='phone',
            old_value='1234567890',
            new_value='8888888888',
        )
        response = self.api_client.get('/api/auth/profile/history/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['field_name'], 'phone')


class SupportCallApiTests(TestCase):
    def setUp(self):
        self.api_client = APIClient()
        self.client_user = User.objects.create_user(
            username='client_user',
            email='client@example.com',
            password='testpass123',
            role='client',
        )
        SupportSettings.objects.create(
            id=1,
            support_phone='+1-800-111-2222',
            support_email='support@example.com',
            support_address='HQ address',
        )
        self.api_client.force_authenticate(user=self.client_user)
        self.web_client = DjangoClient()
        self.web_client.force_login(self.client_user)

    def test_support_contact_api_returns_configured_phone(self):
        response = self.api_client.get('/api/auth/support/contact/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['support_phone'], '+1-800-111-2222')

    def test_support_call_api_logs_call_now(self):
        payload = {
            'action': 'call_now',
            'source_screen': 'product_detail',
            'phone_number': '+1-800-111-2222',
            'note': 'Need urgent help',
        }
        response = self.api_client.post('/api/auth/support/call/', payload, format='json')
        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            SupportCallLog.objects.filter(
                user=self.client_user,
                action='call_now',
                source_screen='product_detail',
            ).exists()
        )
        log_entry = SupportCallLog.objects.get(
            user=self.client_user,
            action='call_now',
            source_screen='product_detail',
        )
        self.assertEqual(log_entry.note, 'Need urgent help')

    def test_support_call_api_rejects_callback_action(self):
        payload = {
            'action': 'callback_request',
            'source_screen': 'product_detail',
            'phone_number': '+1-800-111-2222',
        }
        response = self.api_client.post('/api/auth/support/call/', payload, format='json')
        self.assertEqual(response.status_code, 400)

    def test_support_call_action_web_endpoint_logs_call_now(self):
        response = self.web_client.post(
            '/app/support/call-action/',
            {
                'action': 'call_now',
                'source_screen': 'contact_us',
                'phone_number': '+1-800-111-2222',
                'note': 'Call from web',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            SupportCallLog.objects.filter(
                user=self.client_user,
                action='call_now',
                source_screen='contact_us',
            ).exists()
        )


class PublicSupportContactApiTests(TestCase):
    def test_support_contact_api_is_public(self):
        SupportSettings.objects.create(
            id=1,
            support_phone='971501112233',
            support_email='support@example.com',
            support_address='Support HQ',
        )
        response = self.client.get('/api/auth/support/contact/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['support_phone'], '971501112233')


class NotificationRedirectFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='notify_client',
            email='notify_client@example.com',
            password='testpass123',
            role='client',
        )
        self.web_client = DjangoClient()
        self.web_client.force_login(self.user)

    def test_mark_notification_read_redirects_to_target_url(self):
        notification = Notification.objects.create(
            user=self.user,
            title='Profile Reminder',
            message='Complete your profile details.',
            notification_type='support',
            redirect_url=reverse('profile'),
        )

        response = self.web_client.post(
            reverse('mark_notification_read', kwargs={'notification_id': notification.id}),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('profile'))

        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_register_notification_uses_pending_approvals_target(self):
        admin_user = User.objects.create_user(
            username='notify_admin',
            email='notify_admin@example.com',
            password='testpass123',
            role='admin',
        )

        response = self.client.post(
            reverse('register'),
            {
                'username': 'new_notify_client',
                'email': 'new_notify_client@example.com',
                'password': 'testpass123',
                'phone': '5550001111',
                'address': 'Client road 12',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('login'))

        notification = Notification.objects.filter(
            user=admin_user,
            title='New Client Registration',
        ).first()
        self.assertIsNotNone(notification)
        self.assertEqual(notification.redirect_url, build_pending_approvals_url())

    def test_mark_notification_read_infers_redirect_from_spare_dedupe_key(self):
        admin_user = User.objects.create_user(
            username='notify_admin_dedupe',
            email='notify_admin_dedupe@example.com',
            password='testpass123',
            role='admin',
        )
        client_user = User.objects.create_user(
            username='notify_client_dedupe',
            email='notify_client_dedupe@example.com',
            password='testpass123',
            role='client',
            phone='5550009999',
            address='Client road 99',
        )
        image = SimpleUploadedFile(
            'notify-dedupe.jpg',
            b'notify-dedupe-image',
            content_type='image/jpeg',
        )
        product = Product.objects.create(
            name='Notify Dedupe Unit',
            description='Used for redirect fallback tests',
            image=image,
        )
        spare = Spare.objects.create(
            product=product,
            name='Notify Dedupe Spare',
            duration='Monthly',
            duration_days=30,
        )
        assignment = ClientProduct.objects.create(
            client=client_user,
            product=product,
            is_active=True,
        )

        notification = Notification.objects.create(
            user=admin_user,
            title='Client Spare Overdue',
            message='Fallback redirect target test',
            notification_type='spare_change',
            dedupe_key=(
                f'spare:{assignment.id}:{spare.id}:'
                f'{timezone.now().date().isoformat()}:overdue:pending'
            ),
            redirect_url='',
        )

        admin_client = DjangoClient()
        admin_client.force_login(admin_user)
        response = admin_client.get(
            reverse('mark_notification_read', kwargs={'notification_id': notification.id}),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            build_admin_edit_client_url(
                client_id=client_user.id,
                assignment_id=assignment.id,
                maintenance_filter='overdue',
            ),
        )

        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
        self.assertEqual(
            notification.redirect_url,
            build_admin_edit_client_url(
                client_id=client_user.id,
                assignment_id=assignment.id,
                maintenance_filter='overdue',
            ),
        )


class SignupPageTests(TestCase):
    def test_root_register_and_signup_alias_redirect_to_app_signup(self):
        register_response = self.client.get('/register/')
        self.assertEqual(register_response.status_code, 302)
        self.assertEqual(register_response.url, reverse('signup'))

        signup_response = self.client.get('/signup/')
        self.assertEqual(signup_response.status_code, 302)
        self.assertEqual(signup_response.url, reverse('signup'))

    def test_signup_alias_page_loads(self):
        response = self.client.get(reverse('signup'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/register.html')
        self.assertContains(response, 'Create Account')

    def test_login_page_links_to_signup_alias(self):
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{reverse("signup")}"', html=False)

    def test_signup_requires_matching_confirm_password_when_field_is_posted(self):
        response = self.client.post(
            reverse('signup'),
            {
                'username': 'signup_mismatch_user',
                'email': 'signup_mismatch_user@example.com',
                'password': 'testpass123',
                'confirm_password': 'differentpass123',
                'phone': '5550010001',
                'address': 'Signup mismatch lane',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Password and confirm password do not match.')
        self.assertContains(response, 'value="signup_mismatch_user"', html=False)
        self.assertFalse(User.objects.filter(username='signup_mismatch_user').exists())

class PasswordResetFlowTests(TestCase):
    def setUp(self):
        User.objects.create_user(
            username='admin_reset_contact',
            email='admin_reset_contact@example.com',
            password='testpass123',
            role='admin',
            phone='5554442233',
        )

    def test_password_reset_form_page_loads(self):
        response = self.client.get('/password-reset/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Request Admin Reset')
        self.assertContains(response, 'admin_reset_contact')
        self.assertContains(response, '5554442233')
        self.assertNotContains(response, 'id="id_email"', html=False)
        self.assertContains(response, 'Request on WhatsApp')

    def test_password_reset_uses_updated_support_phone_from_profile_settings(self):
        SupportSettings.objects.create(
            id=1,
            support_phone='971501234567',
            support_email='support@example.com',
            support_address='Support HQ',
        )
        response = self.client.get('/password-reset/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '971501234567')
        self.assertNotContains(response, '5554442233')

    def test_login_page_hides_quick_reset_panel(self):
        response = self.client.get('/login/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Forgot password?')
        self.assertNotContains(response, 'Need quick reset?')


class MobileLoginAndPhoneUniquenessTests(TestCase):
    def setUp(self):
        self.phone_owner = User.objects.create_user(
            username='mobile_owner',
            email='mobile_owner@example.com',
            password='testpass123',
            role='client',
            phone='+1 (555) 111-2222',
        )
        self.second_user = User.objects.create_user(
            username='mobile_second',
            email='mobile_second@example.com',
            password='testpass123',
            role='client',
            phone='',
        )
        self.web_client = DjangoClient()
        self.api_client = APIClient()

    def test_web_login_accepts_mobile_number(self):
        response = self.web_client.post(
            '/login/',
            {
                'username': '15551112222',
                'password': 'testpass123',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/dashboard/')

    def test_api_login_accepts_mobile_number(self):
        response = self.api_client.post(
            '/api/auth/login/',
            {
                'login': '15551112222',
                'password': 'testpass123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('token', response.data)
        self.assertEqual(response.data['user']['id'], self.phone_owner.id)

    def test_web_login_accepts_mobile_number_without_country_code(self):
        response = self.web_client.post(
            '/login/',
            {
                'username': '5551112222',
                'password': 'testpass123',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/dashboard/')

    def test_api_login_accepts_mobile_number_without_country_code(self):
        response = self.api_client.post(
            '/api/auth/login/',
            {
                'login': '5551112222',
                'password': 'testpass123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('token', response.data)
        self.assertEqual(response.data['user']['id'], self.phone_owner.id)

    def test_api_login_shows_identifier_not_found_error(self):
        response = self.api_client.post(
            '/api/auth/login/',
            {
                'login': 'missing_user_123',
                'password': 'testpass123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('login', response.data)
        self.assertIn('not found', response.data['login'][0].lower())

    def test_api_login_shows_password_incorrect_error(self):
        response = self.api_client.post(
            '/api/auth/login/',
            {
                'login': self.phone_owner.username,
                'password': 'wrong-password',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('password', response.data)
        self.assertIn('incorrect', response.data['password'][0].lower())

    def test_web_login_shows_identifier_not_found_error(self):
        response = self.web_client.post(
            '/login/',
            {
                'username': 'missing_user_123',
                'password': 'testpass123',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Username, email, or mobile number was not found.')

    def test_web_login_shows_password_incorrect_error(self):
        response = self.web_client.post(
            '/login/',
            {
                'username': self.phone_owner.username,
                'password': 'wrong-password',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Password is incorrect.')

    def test_profile_api_rejects_duplicate_phone(self):
        self.api_client.force_authenticate(user=self.second_user)
        response = self.api_client.put(
            '/api/auth/profile/update/',
            {'phone': '+1 (555) 111-2222'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('phone', response.data)

    def test_user_model_enforces_unique_nonblank_phone(self):
        with self.assertRaises(IntegrityError):
            User.objects.create_user(
                username='duplicate_phone',
                email='duplicate_phone@example.com',
                password='testpass123',
                role='client',
                phone='+1 (555) 111-2222',
            )


@override_settings(
    LOGIN_RATE_LIMIT_ENABLED=True,
    LOGIN_RATE_LIMIT_ATTEMPTS=2,
    LOGIN_RATE_LIMIT_WINDOW_SECONDS=300,
    LOGIN_RATE_LIMIT_LOCKOUT_SECONDS=300,
)
class LoginRateLimitSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username='rate_limit_user',
            email='rate_limit_user@example.com',
            password='SafePass#1234',
            role='client',
        )
        self.web_client = DjangoClient()
        self.api_client = APIClient()

    def tearDown(self):
        cache.clear()

    def test_api_login_locks_after_repeated_failed_attempts(self):
        for _ in range(2):
            response = self.api_client.post(
                '/api/auth/login/',
                {
                    'login': self.user.username,
                    'password': 'wrong-password',
                },
                format='json',
            )
            self.assertEqual(response.status_code, 400)

        locked_response = self.api_client.post(
            '/api/auth/login/',
            {
                'login': self.user.username,
                'password': 'wrong-password',
            },
            format='json',
        )
        self.assertEqual(locked_response.status_code, 429)
        payload = json.loads(locked_response.content.decode('utf-8'))
        self.assertIn('Too many login attempts', str(payload.get('detail')))

    def test_web_login_locks_after_repeated_failed_attempts(self):
        for _ in range(2):
            response = self.web_client.post(
                '/login/',
                {
                    'username': self.user.username,
                    'password': 'wrong-password',
                },
            )
            self.assertEqual(response.status_code, 200)

        locked_response = self.web_client.post(
            '/login/',
            {
                'username': self.user.username,
                'password': 'wrong-password',
            },
        )
        self.assertEqual(locked_response.status_code, 429)
        self.assertIn(
            'Too many login attempts',
            locked_response.content.decode('utf-8'),
        )

    def test_successful_login_clears_failed_attempt_counter(self):
        first_fail = self.web_client.post(
            '/login/',
            {
                'username': self.user.username,
                'password': 'wrong-password',
            },
        )
        self.assertEqual(first_fail.status_code, 200)

        success = self.web_client.post(
            '/login/',
            {
                'username': self.user.username,
                'password': 'SafePass#1234',
            },
        )
        self.assertEqual(success.status_code, 302)
        self.web_client.post('/logout/')

        post_success_fail = self.web_client.post(
            '/login/',
            {
                'username': self.user.username,
                'password': 'wrong-password',
            },
        )
        self.assertEqual(post_success_fail.status_code, 200)


class ClientProfileSetupRequirementTests(TestCase):
    def setUp(self):
        self.incomplete_client = User.objects.create_user(
            username='incomplete_client',
            email='incomplete_client@example.com',
            password='testpass123',
            role='client',
            phone='',
            address='',
        )
        self.complete_client = User.objects.create_user(
            username='complete_client',
            email='complete_client@example.com',
            password='testpass123',
            role='client',
            phone='5551239999',
            address='Client street 10',
        )

        image = SimpleUploadedFile(
            'profile-setup-product.jpg',
            b'profile-setup-image',
            content_type='image/jpeg',
        )
        self.product = Product.objects.create(
            name='Profile Setup Unit',
            description='Used for profile setup redirect tests',
            image=image,
        )
        self.spare = Spare.objects.create(
            product=self.product,
            name='Setup Spare',
            duration='Monthly',
            duration_days=30,
        )
        self.incomplete_assignment = ClientProduct.objects.create(
            client=self.incomplete_client,
            product=self.product,
            is_active=True,
        )

        self.web_client = DjangoClient()

    def test_dashboard_redirects_incomplete_client_to_profile(self):
        self.web_client.force_login(self.incomplete_client)
        response = self.web_client.get('/dashboard/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/profile/')

    def test_client_dashboard_redirects_incomplete_client_to_profile(self):
        self.web_client.force_login(self.incomplete_client)
        response = self.web_client.get('/app/client-dashboard/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/profile/')

    def test_product_detail_redirects_incomplete_client_to_profile(self):
        self.web_client.force_login(self.incomplete_client)
        response = self.web_client.get(f'/products/detail/{self.incomplete_assignment.id}/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/profile/')

    def test_client_dashboard_allows_complete_client(self):
        self.web_client.force_login(self.complete_client)
        response = self.web_client.get('/app/client-dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'My Dashboard')


class ProfileLayoutTests(TestCase):
    def test_admin_profile_uses_admin_layout(self):
        admin_user = User.objects.create_user(
            username='admin_layout',
            email='admin_layout@example.com',
            password='testpass123',
            role='admin',
        )
        client = DjangoClient()
        client.force_login(admin_user)

        response = client.get('/app/profile/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Admin Panel')
        self.assertContains(response, 'Company Profile')

    def test_client_profile_uses_client_layout(self):
        client_user = User.objects.create_user(
            username='client_layout',
            email='client_layout@example.com',
            password='testpass123',
            role='client',
        )
        client = DjangoClient()
        client.force_login(client_user)

        response = client.get('/app/profile/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'My Dashboard')

    def test_admin_profile_edit_uses_generic_phone_placeholder(self):
        admin_user = User.objects.create_user(
            username='admin_layout_edit',
            email='admin_layout_edit@example.com',
            password='testpass123',
            role='admin',
        )
        client = DjangoClient()
        client.force_login(admin_user)

        response = client.get('/app/profile/?edit=1')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Enter support phone number')
        self.assertNotContains(response, '+1 (555) 123-4567')

    def test_admin_profile_edit_saves_company_settings_without_logo(self):
        admin_user = User.objects.create_user(
            username='admin_profile_save',
            email='admin_profile_save@example.com',
            password='testpass123',
            role='admin',
        )
        client = DjangoClient()
        client.force_login(admin_user)

        response = client.post(
            '/app/profile/?edit=1',
            {
                'company_name': 'Pure H2O Central',
                'company_logo_url': '',
                'support_phone': '+91',
                'support_phone_optional': '+91',
                'support_email': '',
                'support_address': '',
            },
        )
        self.assertEqual(response.status_code, 302)
        support_settings = SupportSettings.objects.get(id=1)
        self.assertEqual(support_settings.company_name, 'Pure H2O Central')
        self.assertEqual(support_settings.support_phone, '')
        self.assertEqual(support_settings.support_phone_optional, '')
        self.assertEqual(support_settings.support_email, '')
        self.assertEqual(support_settings.support_address, '')


class ProfilePhoneCountryCodeTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            username='country_code_client',
            email='country_code_client@example.com',
            password='testpass123',
            role='client',
            phone='+15551112222',
            address='Old address',
            spare_alert_lead_days=30,
        )
        self.web_client = DjangoClient()
        self.web_client.force_login(self.client_user)

    def test_profile_edit_combines_country_code_and_local_phone(self):
        response = self.web_client.post(
            '/app/profile/?edit=1',
            {
                'username': 'country_code_client',
                'email': 'country_code_client@example.com',
                'phone_country_code': '+971',
                'phone': '501234567',
                'address': 'New address',
                'spare_alert_lead_days': '14',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/profile/')

        self.client_user.refresh_from_db()
        self.assertEqual(self.client_user.phone, '+971501234567')


class AdminClientDetailsPageTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='admin_client_page',
            email='admin_client_page@example.com',
            password='testpass123',
            role='admin',
        )
        self.client_user = User.objects.create_user(
            username='client_page',
            email='client_page@example.com',
            password='testpass123',
            role='client',
            spare_alert_lead_days=15,
        )
        image = SimpleUploadedFile(
            'client-page.jpg',
            b'fake-image-content',
            content_type='image/jpeg',
        )
        product = Product.objects.create(
            name='UV RO Combo',
            description='Client page product',
            image=image,
        )
        denied_spare = Spare.objects.create(
            product=product,
            name='Sediment Cartridge',
            duration='Monthly',
            duration_days=30,
        )
        approval_spare = Spare.objects.create(
            product=product,
            name='Post Carbon Filter',
            duration='Quarterly',
            duration_days=90,
        )
        assignment = ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            is_active=True,
        )
        ClientSpareSchedule.objects.create(
            client_product=assignment,
            spare=denied_spare,
            client_response='denied',
            response_note='Need technician visit first',
            next_due_date=timezone.now().date() - timedelta(days=2),
        )
        SpareHistory.objects.create(
            client_product=assignment,
            spare=denied_spare,
            actor=self.client_user,
            action='denied',
            note='Need technician visit first',
        )
        ClientSpareSchedule.objects.create(
            client_product=assignment,
            spare=approval_spare,
            client_response='accepted',
            response_note='Technician/Company',
            next_due_date=timezone.now().date() - timedelta(days=1),
        )
        SpareHistory.objects.create(
            client_product=assignment,
            spare=approval_spare,
            actor=self.client_user,
            action='pending',
            note='Technician/Company',
        )
        self.web_client = DjangoClient()
        self.web_client.force_login(self.admin_user)

    def test_admin_client_page_has_maintenance_filter_and_replace_button(self):
        response = self.web_client.get(f'/app/edit-client/{self.client_user.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Maintenance Schedule & Details')
        self.assertContains(response, 'Filter Maintenance')
        self.assertContains(response, 'Mark Replaced')
        self.assertNotContains(response, 'Update Due Schedule')
        self.assertNotContains(response, '>Deny<', html=False)

    def test_admin_client_page_denied_filter_returns_denied_entries(self):
        response = self.web_client.get(
            f'/app/edit-client/{self.client_user.id}/',
            {'maintenance_filter': 'denied'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['maintenance_filter'], 'denied')
        statuses = [item['maintenance_status'] for item in response.context['spare_schedule_entries']]
        self.assertTrue(statuses)
        self.assertTrue(all(status == 'denied' for status in statuses))

    def test_admin_client_page_approval_pending_filter(self):
        response = self.web_client.get(
            f'/app/edit-client/{self.client_user.id}/',
            {'maintenance_filter': 'approval_pending'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['maintenance_filter'], 'approval_pending')
        statuses = [item['maintenance_status'] for item in response.context['spare_schedule_entries']]
        self.assertTrue(statuses)
        self.assertTrue(all(status == 'approval_pending' for status in statuses))

    def test_admin_can_reset_client_password(self):
        new_password = 'S4fety#9842Pass'
        response = self.web_client.post(
            f'/app/edit-client/{self.client_user.id}/?mode=edit',
            {
                'form_action': 'reset_password',
                'new_password': new_password,
                'confirm_new_password': new_password,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.client_user.refresh_from_db()
        self.assertTrue(self.client_user.check_password(new_password))

    def test_admin_can_reset_client_password_from_view_mode(self):
        new_password = 'Reset#1234'
        response = self.web_client.post(
            f'/app/edit-client/{self.client_user.id}/',
            {
                'form_action': 'reset_password',
                'new_password': new_password,
                'confirm_new_password': new_password,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.client_user.refresh_from_db()
        self.assertTrue(self.client_user.check_password(new_password))

    def test_admin_reset_password_requires_matching_values(self):
        old_password = 'testpass123'
        response = self.web_client.post(
            f'/app/edit-client/{self.client_user.id}/?mode=edit',
            {
                'form_action': 'reset_password',
                'new_password': 'S4fety#9842Pass',
                'confirm_new_password': 'Mismatch#9842',
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'do not match')
        self.client_user.refresh_from_db()
        self.assertTrue(self.client_user.check_password(old_password))


class ReportsStatsTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='admin_reports',
            email='admin_reports@example.com',
            password='testpass123',
            role='admin',
        )
        self.client_user = User.objects.create_user(
            username='client_reports',
            email='client_reports@example.com',
            password='testpass123',
            role='client',
        )

        image = SimpleUploadedFile(
            'reports-test.jpg',
            b'fake-image-content',
            content_type='image/jpeg',
        )
        product = Product.objects.create(
            name='RO Unit',
            description='Reports test product',
            image=image,
        )
        spare = Spare.objects.create(
            product=product,
            name='Sediment Filter',
            duration='Monthly',
            duration_days=30,
        )
        assignment = ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            is_active=True,
        )

        recent_sale = SpareHistory.objects.create(
            client_product=assignment,
            spare=spare,
            actor=self.client_user,
            action='accepted',
            note='Replaced now',
        )
        old_sale = SpareHistory.objects.create(
            client_product=assignment,
            spare=spare,
            actor=self.client_user,
            action='accepted',
            note='Old replacement',
        )
        SpareHistory.objects.filter(id=old_sale.id).update(
            created_at=timezone.now() - timedelta(days=45)
        )
        recent_sale.refresh_from_db()
        old_sale.refresh_from_db()
        SpareHistory.objects.create(
            client_product=assignment,
            spare=spare,
            actor=self.client_user,
            action='denied',
            note='Denied once',
        )

        self.web_client = DjangoClient()
        self.web_client.force_login(self.admin_user)

        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.admin_user)

    def test_web_reports_contains_parts_sales_metrics(self):
        response = self.web_client.get('/app/reports/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['parts_sales_total'], 2)
        self.assertEqual(response.context['parts_sales_selected_range'], 1)
        self.assertEqual(response.context['parts_denied_selected_range'], 1)
        self.assertEqual(response.context['parts_acceptance_rate'], 67)
        self.assertEqual(response.context['parts_acceptance_rate_range'], 50)
        self.assertEqual(response.context['top_parts_sales'][0]['total_sold'], 1)
        self.assertNotContains(response, 'Sold (90 days)')
        self.assertNotContains(response, 'View as Client')

    def test_web_reports_applies_custom_date_range(self):
        response = self.web_client.get(
            '/app/reports/',
            {
                'sales_start': (timezone.now() - timedelta(days=60)).date().isoformat(),
                'sales_end': (timezone.now() - timedelta(days=40)).date().isoformat(),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['parts_sales_selected_range'], 1)
        self.assertEqual(response.context['parts_denied_selected_range'], 0)
        self.assertEqual(response.context['parts_acceptance_rate_range'], 100)
        self.assertEqual(response.context['top_parts_sales'][0]['total_sold'], 1)

    def test_admin_reports_api_returns_parts_sales_metrics(self):
        response = self.api_client.get('/api/auth/admin/reports/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['parts_sales_total'], 2)
        self.assertEqual(response.data['parts_sales_last_30_days'], 1)
        self.assertEqual(response.data['parts_sales_last_90_days'], 2)
        self.assertEqual(response.data['parts_denied_total'], 1)
        self.assertEqual(response.data['parts_acceptance_rate'], 67)
        self.assertEqual(response.data['top_parts_sales'][0]['total_sold'], 2)


class AdminListsAndBadgesTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='admin_lists',
            email='admin_lists@example.com',
            password='testpass123',
            role='admin',
        )
        self.pending_client = User.objects.create_user(
            username='pending_client',
            email='pending_client@example.com',
            password='testpass123',
            role='client',
            is_approved=False,
        )
        self.client_one = User.objects.create_user(
            username='ahmed_client',
            email='ahmed_client@example.com',
            password='testpass123',
            role='client',
            is_approved=True,
            phone='5551112222',
        )
        self.client_two = User.objects.create_user(
            username='sara_client',
            email='sara_client@example.com',
            password='testpass123',
            role='client',
            is_approved=True,
            phone='5559990000',
        )
        image = SimpleUploadedFile(
            'assigned-product.jpg',
            b'fake-image-content',
            content_type='image/jpeg',
        )
        self.assigned_product = Product.objects.create(
            name='Assigned Product',
            description='Assigned product description',
            image=image,
        )
        self.assigned_spare = Spare.objects.create(
            product=self.assigned_product,
            name='Sediment Filter',
            duration='Monthly',
            duration_days=30,
        )
        other_image = SimpleUploadedFile(
            'secondary-product.jpg',
            b'secondary-fake-image-content',
            content_type='image/jpeg',
        )
        self.other_product = Product.objects.create(
            name='UV Sterilizer',
            description='Secondary product description',
            image=other_image,
        )
        Spare.objects.create(
            product=self.other_product,
            name='UV Lamp',
            duration='Yearly',
            duration_days=365,
        )
        self.client_one_assignment = ClientProduct.objects.create(
            client=self.client_one,
            product=self.assigned_product,
            is_active=True,
        )
        ClientProduct.objects.create(
            client=self.client_two,
            product=self.assigned_product,
            is_active=True,
        )
        ClientSpareSchedule.objects.create(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
            next_due_date=timezone.now().date() + timedelta(days=3),
        )

        self.web_client = DjangoClient()
        self.web_client.force_login(self.admin_user)

    def test_pending_approvals_badge_count_is_available(self):
        response = self.web_client.get('/app/assigned-clients/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['pending_approval_count'], 1)

    def test_assigned_clients_search_by_name(self):
        response = self.web_client.get('/app/assigned-clients/', {'q': 'ahmed'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['clients_with_products']), 1)
        self.assertEqual(
            response.context['clients_with_products'][0]['client'].username,
            'ahmed_client',
        )

    def test_assigned_clients_page_contains_call_link(self):
        response = self.web_client.get('/app/assigned-clients/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="tel:5551112222"', html=False)

    def test_assigned_clients_search_by_phone(self):
        response = self.web_client.get('/app/assigned-clients/', {'q': '9990000'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['clients_with_products']), 1)
        self.assertEqual(
            response.context['clients_with_products'][0]['client'].username,
            'sara_client',
        )

    def test_assigned_clients_search_normalizes_formatted_phone(self):
        response = self.web_client.get('/app/assigned-clients/', {'q': '(555) 999-0000'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['clients_with_products']), 1)
        self.assertEqual(
            response.context['clients_with_products'][0]['client'].username,
            'sara_client',
        )

    def test_edit_client_page_contains_call_link(self):
        response = self.web_client.get(f'/app/edit-client/{self.client_one.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="tel:5551112222"', html=False)

    def test_admin_dashboard_spare_alert_links_to_client_profile(self):
        response = self.web_client.get('/app/admin-dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            (
                f'href="/app/edit-client/{self.client_one.id}/'
                f'?assignment_id={self.client_one_assignment.id}"'
            ),
            html=False,
        )

    def test_edit_client_can_add_multiple_products(self):
        new_image = SimpleUploadedFile(
            'third-product.jpg',
            b'third-fake-image-content',
            content_type='image/jpeg',
        )
        new_product = Product.objects.create(
            name='Booster Pump',
            description='Booster pump description',
            image=new_image,
        )
        response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'add_assignment',
                'product_id': str(new_product.id),
            },
        )
        self.assertEqual(response.status_code, 302)
        active_assignments = ClientProduct.objects.filter(
            client=self.client_one,
            is_active=True,
        )
        self.assertEqual(active_assignments.count(), 2)
        self.assertTrue(active_assignments.filter(product=new_product).exists())

    def test_edit_client_remove_assignment_only_deactivates_target(self):
        extra_image = SimpleUploadedFile(
            'extra-product.jpg',
            b'extra-fake-image-content',
            content_type='image/jpeg',
        )
        extra_product = Product.objects.create(
            name='Mineral Cartridge',
            description='Mineral cartridge description',
            image=extra_image,
        )
        extra_assignment = ClientProduct.objects.create(
            client=self.client_one,
            product=extra_product,
            is_active=True,
        )
        response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'remove_assignment',
                'assignment_id': str(extra_assignment.id),
            },
        )
        self.assertEqual(response.status_code, 302)
        extra_assignment.refresh_from_db()
        self.assertFalse(extra_assignment.is_active)
        self.assertTrue(
            ClientProduct.objects.filter(
                client=self.client_one,
                product=self.assigned_product,
                is_active=True,
            ).exists()
        )

    def test_all_products_search_by_product_name(self):
        response = self.web_client.get('/products/all/', {'q': 'assigned'})
        self.assertEqual(response.status_code, 200)
        product_ids = list(response.context['products'].values_list('id', flat=True))
        self.assertEqual(product_ids, [self.assigned_product.id])

    def test_all_products_search_by_spare_name(self):
        response = self.web_client.get('/products/all/', {'q': 'sediment'})
        self.assertEqual(response.status_code, 200)
        product_ids = list(response.context['products'].values_list('id', flat=True))
        self.assertEqual(product_ids, [self.assigned_product.id])
