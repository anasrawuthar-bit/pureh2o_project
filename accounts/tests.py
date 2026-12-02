from datetime import date, timedelta
import json
from unittest.mock import Mock, patch

import requests
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.test import Client as DjangoClient
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    AppRelease,
    ProfileChangeHistory,
    SupportCallLog,
    SupportSettings,
    User,
)
from notifications.models import (
    Notification,
)
from notifications.redirects import (
    build_admin_edit_client_url,
    build_pending_approvals_url,
)
from products.models import (
    ClientProduct,
    ClientProductWarrantyItem,
    ClientSpareSchedule,
    Product,
    ProductVariant,
    ProductWarrantyComponent,
    Spare,
    SpareHistory,
    Technician,
    ServiceRecord,
)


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

    def test_profile_history_is_not_exposed_by_api(self):
        ProfileChangeHistory.objects.create(
            user=self.user,
            changed_by=self.user,
            field_name='phone',
            old_value='1234567890',
            new_value='8888888888',
        )
        response = self.api_client.get('/api/auth/profile/history/')
        self.assertEqual(response.status_code, 404)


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

    def test_notifications_page_removed_and_header_bell_used_instead(self):
        self.user.phone = '+915551112233'
        self.user.address = 'Bell Dropdown Street'
        self.user.save(update_fields=['phone', 'address'])
        Notification.objects.create(
            user=self.user,
            title='Header Bell Alert',
            message='Rendered inside the navbar bell dropdown.',
            notification_type='support',
        )

        legacy_response = self.web_client.get('/app/notifications/')
        self.assertEqual(legacy_response.status_code, 302)
        self.assertEqual(legacy_response.url, reverse('dashboard'))

        dashboard_response = self.web_client.get(reverse('client_dashboard'))
        self.assertEqual(dashboard_response.status_code, 200)
        self.assertContains(dashboard_response, 'Header Bell Alert')
        self.assertNotContains(dashboard_response, 'View all notifications')
        self.assertNotContains(dashboard_response, 'href="/app/notifications/"', html=False)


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
            support_phone='91XXXXXXXXXX',
            support_email='support@example.com',
            support_address='Support HQ',
        )
        response = self.client.get('/password-reset/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '91XXXXXXXXXX')
        self.assertNotContains(response, '5554442233')

    def test_admin_login_page_hides_forgot_password_and_quick_reset(self):
        response = self.client.get('/admin-login/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Forgot password?')
        self.assertNotContains(response, '/password-reset/')
        self.assertNotContains(response, 'Need quick reset?')


class LogoutConfirmationPageTests(TestCase):
    def test_logout_confirmation_page_uses_branded_layout(self):
        user = User.objects.create_user(
            username='logout_user',
            email='logout_user@example.com',
            password='testpass123',
            role='client',
        )
        client = DjangoClient()
        client.force_login(user)

        response = client.get('/logout/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ready to step out?')
        self.assertContains(response, 'Confirm logout')
        self.assertContains(response, 'Stay signed in')
        self.assertContains(response, 'logout-card')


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

    def test_api_login_accepts_username(self):
        response = self.api_client.post(
            '/api/auth/login/',
            {
                'username': self.phone_owner.username,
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

    def test_api_login_accepts_mobile_number(self):
        response = self.api_client.post(
            '/api/auth/login/',
            {
                'username': '5551112222',
                'password': 'testpass123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 200)

    def test_api_customer_login_passwordless(self):
        # Test passwordless login via /api/auth/customer-login/
        response = self.api_client.post(
            '/api/auth/customer-login/',
            {'phone': '5551112222'},
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('token', response.data)
        self.assertEqual(response.data['user']['role'], 'client')

        # Test passwordless login via legacy /api/auth/login/ with blank password
        response2 = self.api_client.post(
            '/api/auth/login/',
            {'username': '5551112222', 'password': ''},
            format='json',
        )
        self.assertEqual(response2.status_code, 200)
        self.assertIn('token', response2.data)

        # Test with phone field in /api/auth/login/
        response3 = self.api_client.post(
            '/api/auth/login/',
            {'phone': '+1 (555) 111-2222'},
            format='json',
        )
        self.assertEqual(response3.status_code, 200)

    def test_api_register_allows_client_without_email(self):
        response = self.api_client.post(
            '/api/auth/register/',
            {
                'username': 'email_optional_client',
                'password': 'testpass123',
                'phone': '5553334444',
                'address': 'Optional email address',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        created_user = User.objects.get(username='email_optional_client')
        self.assertEqual(created_user.email, '')
        self.assertEqual(created_user.role, 'client')
        self.assertEqual(created_user.phone, '+915553334444')

    def test_api_register_rejects_existing_phone_number_variant(self):
        response = self.api_client.post(
            '/api/auth/register/',
            {
                'username': 'duplicate_mobile_variant',
                'password': 'testpass123',
                'phone': '5551112222',
                'address': 'Duplicate phone lane',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('phone', response.data)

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
        self.assertIn('username', response.data)
        self.assertIn('not found', response.data['username'][0].lower())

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
                'username': '9998887777',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Customer mobile number was not found.')

    def test_admin_web_login_shows_password_incorrect_error(self):
        admin = User.objects.create_user(
            username='admin_pass_test',
            password='RealPassword#123',
            role='admin',
        )
        response = self.web_client.post(
            '/admin-login/',
            {
                'username': admin.username,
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
            phone='+1 (555) 333-4444',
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
                    'username': '9990001111',
                },
            )
            self.assertEqual(response.status_code, 200)

        locked_response = self.web_client.post(
            '/login/',
            {
                'username': '9990001111',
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
                'username': '9990001111',
            },
        )
        self.assertEqual(first_fail.status_code, 200)

        success = self.web_client.post(
            '/login/',
            {
                'username': '5553334444',
            },
        )
        self.assertEqual(success.status_code, 302)
        self.web_client.post('/logout/')

        post_success_fail = self.web_client.post(
            '/login/',
            {
                'username': '9990001111',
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
        self.complete_assignment = ClientProduct.objects.create(
            client=self.complete_client,
            product=self.product,
            is_active=True,
            warranty_start_date=date(2026, 4, 15),
            warranty_period_value=1,
            warranty_period_unit='years',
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

    def test_client_dashboard_shows_warranty_information(self):
        self.web_client.force_login(self.complete_client)
        response = self.web_client.get('/app/client-dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Warranty Active')
        self.assertContains(response, '1 year')
        self.assertContains(response, 'Until Apr 15, 2027')

    def test_product_detail_shows_warranty_information(self):
        self.web_client.force_login(self.complete_client)
        response = self.web_client.get(f'/products/detail/{self.complete_assignment.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Warranty Information')
        self.assertContains(response, '1 year warranty')
        self.assertContains(response, 'From Apr 15, 2026 to Apr 15, 2027')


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
        self.assertContains(response, 'href="/app/whatsapp-integration/"', html=False)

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
        self.assertNotContains(response, 'WhatsApp Business Account ID')

    def test_admin_profile_edit_no_longer_shows_whatsapp_fields(self):
        admin_user = User.objects.create_user(
            username='admin_profile_without_whatsapp',
            email='admin_profile_without_whatsapp@example.com',
            password='testpass123',
            role='admin',
        )
        client = DjangoClient()
        client.force_login(admin_user)

        response = client.get('/app/profile/?edit=1')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'WhatsApp Business Account ID')
        self.assertNotContains(response, 'WhatsApp Template Manager')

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
                'support_phone': '+919048253862',
                'support_phone_optional': '',
                'support_email': 'support@example.com',
                'support_address': 'Dubai',
            },
        )
        self.assertEqual(response.status_code, 302)
        support_settings = SupportSettings.objects.get(id=1)
        self.assertEqual(support_settings.company_name, 'Pure H2O Central')
        self.assertEqual(support_settings.support_phone, '+919048253862')
        self.assertEqual(support_settings.support_phone_optional, '')
        self.assertEqual(support_settings.support_email, 'support@example.com')
        self.assertEqual(support_settings.support_address, 'Dubai')


class WhatsAppBridgeAdminTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='whatsapp_admin',
            email='whatsapp_admin@example.com',
            password='testpass123',
            role='admin',
        )
        self.client_user = User.objects.create_user(
            username='whatsapp_client',
            email='whatsapp_client@example.com',
            password='testpass123',
            role='client',
        )
        self.web_client = DjangoClient()

    def _bridge_response(self, payload):
        response = Mock()
        response.ok = True
        response.json.return_value = payload
        response.text = ''
        return response

    @override_settings(WHATSAPP_BRIDGE_URL='http://bridge.test')
    @patch('accounts.whatsapp_bridge.requests.request')
    def test_admin_can_view_whatsapp_qr_page(self, mock_request):
        mock_request.return_value = self._bridge_response(
            {
                'clientId': 'botgi_default',
                'mode': 'whatsapp-web.js',
                'connected': False,
                'initialized': True,
                'initializing': False,
                'status': 'qr',
                'qrAvailable': True,
                'qrDataUrl': 'data:image/png;base64,abc123',
                'lastError': '',
            }
        )
        self.web_client.force_login(self.admin_user)

        response = self.web_client.get('/app/whatsapp-integration/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'WhatsApp QR Login')
        self.assertContains(response, 'data:image/png;base64,abc123')
        self.assertContains(response, 'Connection Status')
        self.assertContains(response, 'Bridge running')
        self.assertContains(response, 'QR ready')
        self.assertContains(response, 'Device connected')
        self.assertContains(response, 'Regenerate QR')
        self.assertNotContains(response, 'Bridge URL')
        self.assertNotContains(response, 'Client ID')
        self.assertNotContains(response, 'botgi_default')

    def test_client_cannot_view_whatsapp_qr_page(self):
        self.web_client.force_login(self.client_user)

        response = self.web_client.get('/app/whatsapp-integration/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/client-dashboard/')

    @override_settings(WHATSAPP_BRIDGE_URL='http://bridge.test')
    @patch('accounts.whatsapp_bridge.requests.request')
    def test_status_endpoint_proxies_bridge_status(self, mock_request):
        mock_request.return_value = self._bridge_response(
            {
                'clientId': 'botgi_default',
                'connected': True,
                'initialized': True,
                'initializing': False,
                'status': 'ready',
                'qrAvailable': False,
                'qrDataUrl': None,
                'lastError': '',
            }
        )
        self.web_client.force_login(self.admin_user)

        response = self.web_client.get('/app/whatsapp-integration/status/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ready')
        self.assertTrue(response.json()['connected'])
        self.assertEqual(response.json()['bridgeUrl'], 'http://bridge.test')

    @override_settings(WHATSAPP_BRIDGE_URL='http://bridge.test')
    @patch('accounts.whatsapp_bridge.requests.request')
    def test_restart_posts_to_bridge(self, mock_request):
        mock_request.return_value = self._bridge_response({'ok': True})
        self.web_client.force_login(self.admin_user)

        response = self.web_client.post('/app/whatsapp-integration/restart/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/whatsapp-integration/')
        mock_request.assert_called_once()
        self.assertEqual(mock_request.call_args.args[0], 'POST')
        self.assertEqual(
            mock_request.call_args.args[1],
            'http://bridge.test/api/session/restart',
        )

    def test_admin_can_save_whatsapp_message_settings(self):
        self.web_client.force_login(self.admin_user)
        assignment_template = (
            'Hi {client_name}, {product_name} assigned. Login: {web_login_url}. '
            'App: {android_app_url}.'
        )
        message_template = (
            'Hi {client_name}, {spare_name} for {product_name} is '
            '{reminder_status}. Call {support_phone}.'
        )
        replacement_template = (
            'Hi {client_name}, {spare_name} replaced. Next: {next_due_date}.'
        )

        response = self.web_client.post(
            '/app/whatsapp-integration/message-settings/',
            {
                'whatsapp_messages_enabled': 'on',
                'whatsapp_assignment_messages_enabled': 'on',
                'whatsapp_assignment_message_template': assignment_template,
                'whatsapp_spare_reminder_messages_enabled': 'on',
                'whatsapp_reminder_lead_days': '7',
                'whatsapp_reminder_message_template': message_template,
                'whatsapp_replacement_messages_enabled': 'on',
                'whatsapp_replacement_message_template': replacement_template,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/whatsapp-integration/')
        support_settings = SupportSettings.objects.get(id=1)
        self.assertTrue(support_settings.whatsapp_messages_enabled)
        self.assertTrue(support_settings.whatsapp_assignment_messages_enabled)
        self.assertTrue(support_settings.whatsapp_spare_reminder_messages_enabled)
        self.assertTrue(support_settings.whatsapp_replacement_messages_enabled)
        self.assertEqual(support_settings.whatsapp_reminder_lead_days, 7)
        self.assertEqual(
            support_settings.whatsapp_assignment_message_template,
            assignment_template,
        )
        self.assertEqual(
            support_settings.whatsapp_reminder_message_template,
            message_template,
        )
        self.assertEqual(
            support_settings.whatsapp_replacement_message_template,
            replacement_template,
        )

    @override_settings(WHATSAPP_BRIDGE_URL='http://bridge.test')
    @patch('accounts.whatsapp_bridge.ensure_bridge_running', return_value=False)
    @patch(
        'accounts.whatsapp_bridge.requests.request',
        side_effect=requests.ConnectionError(
            "HTTPConnectionPool(host='127.0.0.1', port=3001): Max retries exceeded "
            "(Caused by NewConnectionError('[WinError 10061] Connection refused'))"
        ),
    )
    def test_whatsapp_offline_status_sanitizes_internal_connection_errors(self, mock_request, mock_autostart):
        self.web_client.force_login(self.admin_user)
        response = self.web_client.get('/app/whatsapp-integration/status/')

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['status'], 'offline')
        self.assertEqual(
            payload['lastError'],
            'WhatsApp service is offline or unreachable. Open WhatsApp Hub to reconnect it.',
        )
        for forbidden in ('127.0.0.1', 'HTTPConnectionPool', 'npm start', 'WinError'):
            self.assertNotIn(forbidden, payload['lastError'])

    @override_settings(WHATSAPP_BRIDGE_URL='http://bridge.test')
    @patch('accounts.whatsapp_bridge.ensure_bridge_running', return_value=False)
    @patch(
        'accounts.whatsapp_bridge.requests.request',
        side_effect=requests.ConnectionError(
            "HTTPConnectionPool(host='127.0.0.1', port=3001): [WinError 10061] Connection refused"
        ),
    )
    def test_restart_failure_shows_professional_reason_without_technical_leak(self, mock_request, mock_autostart):
        self.web_client.force_login(self.admin_user)
        response = self.web_client.post('/app/whatsapp-integration/restart/', follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Could not restart WhatsApp service. Reason: '
            'WhatsApp service is offline or unreachable. Open WhatsApp Hub to reconnect it.',
        )
        for forbidden in ('127.0.0.1', 'HTTPConnectionPool', 'cd whatsapp_bridge', 'npm start', 'WinError'):
            self.assertNotContains(response, forbidden)

    def test_format_whatsapp_error_reason_maps_known_failure_modes(self):
        from accounts.whatsapp_messages import format_whatsapp_error_reason

        self.assertIn(
            'not registered on WhatsApp',
            format_whatsapp_error_reason('No LID for user: number is not registered on WhatsApp'),
        )
        self.assertIn(
            'scan the QR code',
            format_whatsapp_error_reason('WhatsApp client is not connected yet'),
        )
        self.assertIn(
            'timed out while sending',
            format_whatsapp_error_reason('Send confirmation timed out. Check chat.'),
        )
        self.assertIn(
            'disabled in WhatsApp Hub',
            format_whatsapp_error_reason('', reason='disabled'),
        )
        raw_leak = format_whatsapp_error_reason('Traceback https://internal.local:8080/api/secret {error}')
        self.assertNotIn('https://', raw_leak)
        self.assertNotIn('Traceback', raw_leak)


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
            phone='9048253862',
            address='Mina Road, Abu Dhabi',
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
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.admin_user)

    def test_admin_client_page_has_maintenance_filter_and_replace_button(self):
        response = self.web_client.get(f'/app/edit-client/{self.client_user.id}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Client Details')
        self.assertContains(response, 'Maintenance Schedule & Details')
        self.assertContains(response, 'Filter Maintenance')
        self.assertContains(response, 'Reset Password')
        self.assertContains(response, 'Mark Replaced')
        self.assertContains(response, 'Replacement Date')
        self.assertContains(response, 'name="replacement_date"', html=False)
        self.assertContains(response, 'id="adminReplacementDateInput"', html=False)
        self.assertContains(response, 'id="assignmentListContainer"', html=False)
        self.assertContains(response, 'id="clientMaintenancePanel"', html=False)
        self.assertContains(response, 'id="clientMaintenanceHistoryModals"', html=False)
        self.assertContains(
            response,
            "replaceSectionFromResponse('clientMaintenanceHistoryModals'",
            html=False,
        )
        self.assertNotContains(response, 'Customize')
        self.assertNotContains(response, 'scheduleModal')
        self.assertNotContains(response, 'Client Information')
        self.assertNotContains(response, 'Current Focus')
        self.assertNotContains(response, 'Update Due Schedule')
        self.assertNotContains(response, '>Deny<', html=False)

    def test_admin_client_page_shows_inline_contact_summary_and_edit_modal(self):
        response = self.web_client.get(f'/app/edit-client/{self.client_user.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'client_page@example.com')
        self.assertContains(response, '9048253862')
        self.assertContains(response, 'Mina Road, Abu Dhabi')
        self.assertContains(response, 'Back to Assigned Clients')
        self.assertContains(response, 'Client Name')
        self.assertContains(response, 'id="openEditClientModalBtn"', html=False)
        self.assertContains(response, 'id="editClientModal"', html=False)
        self.assertContains(response, 'Toggle Status')
        self.assertContains(response, 'Apply Changes')
        self.assertNotContains(response, 'Client Snapshot')
        self.assertNotContains(response, 'id="editClientLeadDaysInput"', html=False)

    def test_admin_client_edit_does_not_update_spare_alert_lead_days(self):
        response = self.web_client.post(
            f'/app/edit-client/{self.client_user.id}/',
            {
                'username': 'client_page_updated',
                'email': 'client_page_updated@example.com',
                'phone': '9876543211',
                'address': 'Updated Mina Road',
                'spare_alert_lead_days': '99',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.client_user.refresh_from_db()
        self.assertEqual(self.client_user.username, 'client_page_updated')
        self.assertEqual(self.client_user.spare_alert_lead_days, 15)

    def test_admin_client_edit_allows_blank_email(self):
        response = self.web_client.post(
            f'/app/edit-client/{self.client_user.id}/',
            {
                'username': 'client_without_email',
                'email': '',
                'phone': '9876543211',
                'address': 'Updated Mina Road',
                'spare_alert_lead_days': '15',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.client_user.refresh_from_db()
        self.assertEqual(self.client_user.email, '')

    def test_admin_client_page_mode_edit_keeps_modal_flow_markup(self):
        response = self.web_client.get(
            f'/app/edit-client/{self.client_user.id}/',
            {'mode': 'edit'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Client - client_page')
        self.assertContains(response, 'if (true && editClientModal)', html=False)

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

    def test_web_reports_shows_assignments_without_parts_sales(self):
        response = self.web_client.get('/app/reports/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Product Assignment Report')
        self.assertContains(response, 'Assigned Products Details')
        self.assertNotContains(response, 'Parts Sales Overview')
        self.assertNotContains(response, 'Top Selling Parts')
        self.assertNotContains(response, 'reports-hero')
        self.assertNotContains(response, 'View as Client')

    def test_web_reports_applies_assignment_filters(self):
        response = self.web_client.get(
            '/app/reports/',
            {
                'status': 'active',
                'q': 'client_reports',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['filtered_count'], 1)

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
        self.second_assigned_spare = Spare.objects.create(
            product=self.assigned_product,
            name='UV Filter',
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
        ClientSpareSchedule.objects.create(
            client_product=self.client_one_assignment,
            spare=self.second_assigned_spare,
            next_due_date=timezone.now().date() + timedelta(days=4),
        )

        self.web_client = DjangoClient()
        self.web_client.force_login(self.admin_user)
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.admin_user)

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
        self.assertContains(response, 'href="tel:+915551112222"', html=False)

    def test_manage_users_does_not_show_internal_client_id(self):
        response = self.web_client.get('/app/clients/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, f'ID #{self.client_one.id}')

    def test_manage_users_shows_assigned_products_without_spare_chips(self):
        response = self.web_client.get('/app/clients/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Assigned Product')
        self.assertContains(response, 'Assigned Products')
        html = response.content.decode()
        self.assertIn('data-products="assigned product ', html)
        self.assertNotIn('data-products="assigned product sediment filter', html)
        self.assertNotContains(response, 'Assigned Products &amp; Spares')
        self.assertNotContains(response, 'client-spare-chip')
        self.assertContains(response, 'data-assigned="true"', html=False)

    def test_manage_users_defaults_to_pending_first_and_all_last(self):
        response = self.web_client.get('/app/clients/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        pending_pos = html.index('data-filter="pending"')
        assigned_pos = html.index('data-filter="assigned"')
        inactive_pos = html.index('data-filter="inactive"')
        all_pos = html.index('data-filter="all"')
        self.assertLess(pending_pos, assigned_pos)
        self.assertLess(assigned_pos, inactive_pos)
        self.assertLess(inactive_pos, all_pos)
        self.assertContains(
            response,
            '<button class="filter-tab active" data-filter="pending">',
            html=False,
        )

    def test_admin_clients_api_includes_client_workspace_assignments(self):
        response = self.api_client.get('/api/auth/admin/clients/')

        self.assertEqual(response.status_code, 200)
        client_payload = next(
            item for item in response.data if item['id'] == self.client_one.id
        )
        self.assertIn('active_assignments', client_payload)
        self.assertEqual(len(client_payload['active_assignments']), 1)
        assignment = client_payload['active_assignments'][0]
        self.assertEqual(assignment['product_name'], 'Assigned Product')
        self.assertEqual(len(assignment['spares']), 2)
        self.assertEqual(assignment['spares'][0]['name'], 'Sediment Filter')

    def test_admin_create_client_api_creates_pending_client(self):
        response = self.api_client.post(
            '/api/auth/admin/clients/create/',
            {
                'username': 'new_mobile_client',
                'email': 'new_mobile_client@example.com',
                'password': 'testpass123',
                'phone': '9048123456',
                'address': 'New service road',
                'location': '11.2588,75.7804',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        created = User.objects.get(username='new_mobile_client')
        self.assertEqual(created.phone, '+919048123456')
        self.assertFalse(created.is_approved)
        self.assertEqual(response.data['client']['id'], created.id)

    def test_admin_create_client_api_rejects_duplicate_phone(self):
        response = self.api_client.post(
            '/api/auth/admin/clients/create/',
            {
                'username': 'duplicate_phone_client',
                'password': 'testpass123',
                'phone': '+91 555 111 2222',
                'address': 'Duplicate phone road',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('phone', response.data)

    def test_admin_client_update_api_edits_client_profile(self):
        response = self.api_client.patch(
            f'/api/auth/admin/clients/{self.client_one.id}/update/',
            {
                'username': 'ahmed_updated',
                'email': 'ahmed_updated@example.com',
                'phone': '5551113333',
                'address': 'Updated street',
                'location': '11.2588,75.7804',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.client_one.refresh_from_db()
        self.assertEqual(self.client_one.username, 'ahmed_updated')
        self.assertEqual(self.client_one.phone, '+915551113333')
        self.assertEqual(response.data['location'], '11.2588,75.7804')

    def test_remove_assignment_api_only_removes_selected_assignment(self):
        extra_image = SimpleUploadedFile(
            'extra-product-api.jpg',
            b'extra-api-fake-image-content',
            content_type='image/jpeg',
        )
        extra_product = Product.objects.create(
            name='Mineral Cartridge API',
            description='Mineral cartridge API description',
            image=extra_image,
        )
        extra_assignment = ClientProduct.objects.create(
            client=self.client_one,
            product=extra_product,
            is_active=True,
        )

        response = self.api_client.post(
            f'/api/auth/admin/clients/{self.client_one.id}/remove-assignment/',
            {'assignment_id': extra_assignment.id},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        extra_assignment.refresh_from_db()
        self.client_one_assignment.refresh_from_db()
        self.assertFalse(extra_assignment.is_active)
        self.assertTrue(self.client_one_assignment.is_active)

    def test_manage_users_can_create_client_without_email(self):
        response = self.web_client.post(
            '/app/clients/',
            {
                'username': 'no_email_client',
                'email': '',
                'password': 'SafePass#1234',
                'phone': '5553334444',
                'address': 'No email street',
            },
        )
        self.assertEqual(response.status_code, 302)
        client = User.objects.get(username='no_email_client')
        self.assertEqual(client.email, '')

    def test_pending_approvals_does_not_show_internal_client_id(self):
        response = self.web_client.get('/app/pending-approvals/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, f'ID: #{self.pending_client.id}')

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
        self.assertContains(response, 'href="tel:+915551112222"', html=False)

    def test_edit_client_uses_unified_maintenance_list_without_left_spare_chips(self):
        response = self.web_client.get(f'/app/edit-client/{self.client_one.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'maintenance-list')
        self.assertContains(response, 'maintenance-row')
        self.assertContains(response, 'maintenance-metrics')
        self.assertContains(response, 'data-maintenance-history-target="mhModal', html=False)
        self.assertContains(response, 'id="mhModal', html=False)
        self.assertContains(response, '#clientMaintenanceHistoryModals')
        self.assertContains(response, 'animation: none !important;')
        self.assertContains(response, 'transform: none !important;')
        self.assertContains(response, 'Sediment Filter')
        self.assertContains(response, 'UV Filter')
        self.assertNotContains(response, 'assignment-spare-strip')
        self.assertNotContains(response, 'assignment-spare-chip')
        self.assertNotContains(response, 'maintenance-item')
        self.assertNotContains(response, 'data-bs-target="#mhModal', html=False)

    def test_edit_client_add_product_uses_searchable_picker(self):
        for index in range(105):
            Product.objects.create(
                name=f'Large Catalog Machine {index:03d}',
                description='Large catalog purifier',
                image=SimpleUploadedFile(
                    f'large-catalog-machine-{index}.jpg',
                    b'fake-image-content',
                    content_type='image/jpeg',
                ),
            )

        response = self.web_client.get(f'/app/edit-client/{self.client_one.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-product-picker', html=False)
        self.assertContains(response, 'id="productPickerModal"', html=False)
        self.assertContains(response, 'data-product-picker-open', html=False)
        self.assertContains(response, 'No product selected')
        self.assertContains(response, 'Search product name or spare name')
        self.assertContains(response, 'Large Catalog Machine 104')
        self.assertContains(response, 'Select from 107 available product(s).')
        self.assertContains(response, 'data-product-name="Assigned Product"', html=False)
        self.assertNotContains(response, '<select class="form-select form-select-sm" id="product_id"', html=False)

    def test_edit_client_renders_spacious_add_assignment_modal(self):
        response = self.web_client.get(f'/app/edit-client/{self.client_one.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="openAddAssignmentModalBtn"', html=False)
        self.assertContains(response, 'id="addAssignmentModal"', html=False)
        self.assertContains(response, 'id="addAssignmentForm"', html=False)
        self.assertContains(response, 'data-usage-chip="Home"', html=False)
        self.assertContains(response, 'id="warrantyFieldsBody"', html=False)
        self.assertNotContains(response, '<details class="mb-3"', html=False)

    def test_admin_shell_applies_pre_paint_collapsed_sidebar_state(self):
        response = self.web_client.get('/app/admin-dashboard/')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        head_section, body_section = html.split('</head>', 1)
        self.assertIn('pureh2o.adminSidebarCollapsed', head_section)
        self.assertIn("classList.add('sidebar-collapsed', 'sidebar-preload')", head_section)
        self.assertIn('html.sidebar-preload body.admin-shell .sidebar', head_section)
        sidebar_index = body_section.index('<div class="sidebar"')
        early_sync_index = body_section.index("document.body.classList.add('sidebar-collapsed')")
        self.assertLess(early_sync_index, sidebar_index)
        self.assertContains(response, 'id="sidebarCollapsedFlyout"', html=False)
        self.assertContains(response, 'id="sidebarCollapsedFlyoutList"', html=False)

    def test_assign_product_page_uses_searchable_picker(self):
        response = self.web_client.get(f'/products/assign/{self.pending_client.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-product-picker', html=False)
        self.assertContains(response, 'Search product name, description, or spare')
        self.assertContains(response, 'data-product-label="Assigned Product"', html=False)
        self.assertNotContains(response, '<select class="form-control" name="product_id"', html=False)

    def test_admin_dashboard_spare_alert_links_to_client_profile(self):
        response = self.web_client.get('/app/admin-dashboard/', {'days': '45'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            (
                f'href="/app/edit-client/{self.client_one.id}/'
                f'?assignment_id={self.client_one_assignment.id}"'
            ),
            html=False,
        )

    def test_admin_dashboard_shows_approve_for_client_replacement_request(self):
        ClientSpareSchedule.objects.filter(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
        ).update(
            client_response='accepted',
            response_note='Technician Team',
            responded_at=timezone.now(),
            next_due_date=timezone.now().date() + timedelta(days=3),
        )

        response = self.web_client.get('/app/admin-dashboard/', {'days': '45'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Awaiting Approval')
        self.assertContains(response, 'dashboard-approve-replacement')
        self.assertContains(response, 'dashboard-deny-replacement')
        self.assertContains(response, 'id="dashboardApprovalModal"', html=False)
        self.assertContains(response, 'id="dashboardDenyModal"', html=False)
        self.assertContains(response, 'Confirm Replacement')
        self.assertContains(response, 'Technician Team')
        self.assertContains(
            response,
            f'/products/client-product/{self.client_one_assignment.id}/spare/{self.assigned_spare.id}/respond/',
            html=False,
        )

    def test_admin_dashboard_hides_approve_until_replacement_window(self):
        ClientSpareSchedule.objects.filter(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
        ).update(
            client_response='accepted',
            response_note='Technician Team',
            responded_at=timezone.now(),
            next_due_date=timezone.now().date() + timedelta(days=31),
        )

        response = self.web_client.get('/app/admin-dashboard/', {'days': '45'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Awaiting Approval')
        self.assertContains(response, 'Available within 30 days')
        self.assertNotContains(
            response,
            'class="btn btn-success btn-sm dashboard-approve-replacement"',
            html=False,
        )
        self.assertContains(response, 'dashboard-deny-replacement')

    def test_admin_dashboard_approve_resolves_pending_replacement_history(self):
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
        )
        schedule.client_response = 'accepted'
        schedule.response_note = 'Technician Team'
        schedule.responded_at = timezone.now()
        schedule.next_due_date = timezone.now().date()
        schedule.save()
        pending_history = SpareHistory.objects.create(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
            actor=self.client_one,
            action='pending',
            previous_due_date=schedule.next_due_date,
            new_due_date=schedule.next_due_date,
            previous_duration_days=30,
            new_duration_days=30,
            note='Technician Team',
        )

        response = self.web_client.post(
            f'/products/client-product/{self.client_one_assignment.id}/spare/{self.assigned_spare.id}/respond/',
            {
                'action': 'accept',
                'note': 'Pure H2O Service Team',
                'replacement_date': timezone.now().date().isoformat(),
                'next': '/app/admin-dashboard/',
            },
        )

        self.assertEqual(response.status_code, 302)
        pending_history.refresh_from_db()
        self.assertEqual(pending_history.action, 'accepted')
        self.assertEqual(pending_history.actor, self.admin_user)
        self.assertEqual(pending_history.note, 'Pure H2O Service Team')

    def test_admin_dashboard_deny_resolves_pending_replacement_history(self):
        schedule = ClientSpareSchedule.objects.get(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
        )
        schedule.client_response = 'accepted'
        schedule.response_note = 'Technician Team'
        schedule.responded_at = timezone.now()
        schedule.save()
        pending_history = SpareHistory.objects.create(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
            actor=self.client_one,
            action='pending',
            previous_due_date=schedule.next_due_date,
            new_due_date=schedule.next_due_date,
            previous_duration_days=30,
            new_duration_days=30,
            note='Technician Team',
        )

        response = self.web_client.post(
            f'/products/client-product/{self.client_one_assignment.id}/spare/{self.assigned_spare.id}/respond/',
            {
                'action': 'deny',
                'note': 'Photo verification required',
                'next': '/app/admin-dashboard/',
            },
        )

        self.assertEqual(response.status_code, 302)
        pending_history.refresh_from_db()
        self.assertEqual(pending_history.action, 'denied')
        self.assertEqual(pending_history.actor, self.admin_user)
        self.assertEqual(pending_history.note, 'Photo verification required')

    def test_admin_dashboard_spare_alerts_do_not_show_bulk_whatsapp_controls(self):
        response = self.web_client.get('/app/admin-dashboard/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Upcoming Spare Changes')
        self.assertNotContains(response, 'id="dashboardSpareReminderForm"', html=False)
        self.assertNotContains(response, 'id="selectAllSpareReminders"', html=False)
        self.assertNotContains(response, 'name="selected_alert_keys"', html=False)
        self.assertNotContains(response, 'Reminder Sent')
        self.assertNotContains(response, 'Send WhatsApp Reminder')

    def test_admin_dashboard_api_returns_web_usage_spare_alerts(self):
        ClientSpareSchedule.objects.filter(
            client_product=self.client_one_assignment,
            spare=self.assigned_spare,
        ).update(
            client_response='accepted',
            response_note='Technician Team',
            responded_at=timezone.now(),
        )

        response = self.api_client.get('/api/auth/dashboard/', {'days': '10'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['role'], 'admin')
        self.assertEqual(response.data['days_filter'], 10)
        self.assertIn(10, response.data['days_filter_options'])
        self.assertGreaterEqual(response.data['spare_alert_total'], 2)
        first_alert = response.data['spare_alerts'][0]
        self.assertIn('alert_key', first_alert)
        self.assertIn('client_id', first_alert)
        self.assertIn('client_phone', first_alert)
        self.assertIn('whatsapp_url', first_alert)
        self.assertNotIn('reminder_sent_count', first_alert)
        self.assertTrue(
            any(
                alert['client_response'] == 'accepted'
                and alert['response_note'] == 'Technician Team'
                for alert in response.data['spare_alerts']
            )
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
                'assigned_date': '2026-04-15',
            },
        )
        self.assertEqual(response.status_code, 302)
        active_assignments = ClientProduct.objects.filter(
            client=self.client_one,
            is_active=True,
        )
        self.assertEqual(active_assignments.count(), 2)
        self.assertTrue(active_assignments.filter(product=new_product).exists())
        self.assertEqual(
            timezone.localtime(
                active_assignments.get(product=new_product).assigned_date
            ).date().isoformat(),
            '2026-04-15',
        )

    def test_edit_client_can_assign_two_colors_from_same_product(self):
        color_product = Product.objects.create(
            name='Color Select Purifier',
            description='Color variant product',
            image=SimpleUploadedFile(
                'color-select-product.jpg',
                b'color-product-content',
                content_type='image/jpeg',
            ),
        )
        white_variant = ProductVariant.objects.create(
            product=color_product,
            name='White',
            color_code='#FFFFFF',
            sku='WHITE-01',
        )
        black_variant = ProductVariant.objects.create(
            product=color_product,
            name='Black',
            color_code='#111827',
            sku='BLACK-01',
        )

        first_response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'add_assignment',
                'product_id': str(color_product.id),
                'variant_id': str(white_variant.id),
                'assigned_date': '2026-04-15',
            },
        )
        second_response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'add_assignment',
                'product_id': str(color_product.id),
                'variant_id': str(black_variant.id),
                'assigned_date': '2026-04-16',
            },
        )

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 302)
        assigned_variants = set(
            ClientProduct.objects.filter(
                client=self.client_one,
                product=color_product,
                is_active=True,
            ).values_list('variant_id', flat=True)
        )
        self.assertEqual(assigned_variants, {white_variant.id, black_variant.id})

    def test_edit_client_can_assign_same_product_to_home_and_office(self):
        multi_site_product = Product.objects.create(
            name='Multi Site Purifier',
            description='Same purifier in multiple places',
            image=SimpleUploadedFile(
                'multi-site-product.jpg',
                b'multi-site-product-content',
                content_type='image/jpeg',
            ),
        )

        home_response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'add_assignment',
                'product_id': str(multi_site_product.id),
                'installation_label': 'Home',
                'assigned_date': '2026-04-15',
            },
        )
        office_response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'add_assignment',
                'product_id': str(multi_site_product.id),
                'installation_label': 'Office',
                'assigned_date': '2026-04-16',
            },
        )

        self.assertEqual(home_response.status_code, 302)
        self.assertEqual(office_response.status_code, 302)
        labels = set(
            ClientProduct.objects.filter(
                client=self.client_one,
                product=multi_site_product,
                is_active=True,
            ).values_list('installation_label', flat=True)
        )
        self.assertEqual(labels, {'Home', 'Office'})

    def test_edit_client_prevents_same_product_same_location_duplicate(self):
        duplicate_product = Product.objects.create(
            name='Duplicate Location Purifier',
            description='Duplicate location product',
            image=SimpleUploadedFile(
                'duplicate-location-product.jpg',
                b'duplicate-location-product-content',
                content_type='image/jpeg',
            ),
        )

        for _ in range(2):
            response = self.web_client.post(
                f'/app/edit-client/{self.client_one.id}/',
                {
                    'form_action': 'add_assignment',
                    'product_id': str(duplicate_product.id),
                    'installation_label': 'Office',
                    'assigned_date': '2026-04-15',
                },
            )
            self.assertEqual(response.status_code, 302)

        self.assertEqual(
            ClientProduct.objects.filter(
                client=self.client_one,
                product=duplicate_product,
                installation_label__iexact='Office',
                is_active=True,
            ).count(),
            1,
        )

    def test_edit_client_can_add_product_with_warranty(self):
        new_image = SimpleUploadedFile(
            'warranty-product.jpg',
            b'warranty-fake-image-content',
            content_type='image/jpeg',
        )
        new_product = Product.objects.create(
            name='Warranty Pump',
            description='Warranty pump description',
            image=new_image,
        )
        response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'add_assignment',
                'product_id': str(new_product.id),
                'assigned_date': '2026-04-15',
                'warranty_enabled': 'on',
                'warranty_start_date': '2026-04-15',
                'warranty_period_value': '1',
                'warranty_period_unit': 'years',
            },
        )
        self.assertEqual(response.status_code, 302)
        assignment = ClientProduct.objects.get(
            client=self.client_one,
            product=new_product,
        )
        self.assertTrue(assignment.has_warranty)
        self.assertEqual(assignment.warranty_start_date.isoformat(), '2026-04-15')
        self.assertEqual(assignment.warranty_period_value, 1)
        self.assertEqual(assignment.warranty_period_unit, 'years')
        self.assertEqual(assignment.warranty_end_date.isoformat(), '2027-04-15')

    def test_edit_client_can_add_product_with_component_warranty(self):
        new_product = Product.objects.create(
            name='Component Warranty Pump',
            description='Product with different component warranties',
            image=SimpleUploadedFile(
                'component-warranty-product.jpg',
                b'warranty-fake-image-content',
                content_type='image/jpeg',
            ),
        )
        ProductWarrantyComponent.objects.create(
            product=new_product,
            name='Pump',
            warranty_period_value=1,
            warranty_period_unit='years',
            include_by_default=True,
        )
        adapter = ProductWarrantyComponent.objects.create(
            product=new_product,
            name='Adapter',
            warranty_period_value=6,
            warranty_period_unit='months',
            include_by_default=False,
        )

        response = self.web_client.post(
            f'/app/edit-client/{self.client_one.id}/',
            {
                'form_action': 'add_assignment',
                'product_id': str(new_product.id),
                'assigned_date': '2026-04-15',
                'warranty_enabled': 'on',
                'warranty_start_date': '2026-04-15',
                'warranty_period_value': '1',
                'warranty_period_unit': 'years',
                'warranty_component_selection_present': '1',
                'warranty_component_ids': [str(adapter.id)],
                f'warranty_component_period_value_{adapter.id}': '8',
                f'warranty_component_period_unit_{adapter.id}': 'months',
            },
        )

        self.assertEqual(response.status_code, 302)
        assignment = ClientProduct.objects.get(
            client=self.client_one,
            product=new_product,
        )
        self.assertIsNone(assignment.warranty_period_value)
        self.assertEqual(assignment.warranty_period_unit, '')
        item = ClientProductWarrantyItem.objects.get(client_product=assignment)
        self.assertEqual(item.source_component, adapter)
        self.assertEqual(item.warranty_period_value, 8)
        self.assertEqual(item.warranty_period_unit, 'months')
        self.assertEqual(assignment.warranty_period_label, '8 months')

    def test_assign_product_api_accepts_assigned_date(self):
        response = self.api_client.post(
            f'/api/auth/admin/clients/{self.pending_client.id}/assign-product/',
            {
                'product_id': self.other_product.id,
                'assigned_date': '2026-04-20',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        assignment = ClientProduct.objects.get(
            client=self.pending_client,
            product=self.other_product,
        )
        self.assertEqual(
            timezone.localtime(assignment.assigned_date).date().isoformat(),
            '2026-04-20',
        )
        self.assertEqual(response.data['assignment']['assigned_date'], assignment.assigned_date)

    def test_assign_product_api_accepts_warranty_period(self):
        response = self.api_client.post(
            f'/api/auth/admin/clients/{self.pending_client.id}/assign-product/',
            {
                'product_id': self.other_product.id,
                'assigned_date': '2026-04-20',
                'warranty_enabled': True,
                'warranty_start_date': '2026-04-20',
                'warranty_period_value': 6,
                'warranty_period_unit': 'months',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        assignment = ClientProduct.objects.get(
            client=self.pending_client,
            product=self.other_product,
        )
        self.assertTrue(response.data['assignment']['has_warranty'])
        self.assertEqual(assignment.warranty_end_date.isoformat(), '2026-10-20')
        self.assertEqual(response.data['assignment']['warranty_period_unit'], 'months')

    def test_assign_product_api_creates_default_component_warranty_items(self):
        component_product = Product.objects.create(
            name='Component API Warranty',
            description='API product with component warranty',
            image=SimpleUploadedFile(
                'component-api-warranty.jpg',
                b'warranty-fake-image-content',
                content_type='image/jpeg',
            ),
        )
        pump = ProductWarrantyComponent.objects.create(
            product=component_product,
            name='Pump',
            warranty_period_value=1,
            warranty_period_unit='years',
            include_by_default=True,
        )
        ProductWarrantyComponent.objects.create(
            product=component_product,
            name='Adapter',
            warranty_period_value=6,
            warranty_period_unit='months',
            include_by_default=False,
        )

        response = self.api_client.post(
            f'/api/auth/admin/clients/{self.client_one.id}/assign-product/',
            {
                'product_id': component_product.id,
                'assigned_date': '2026-04-20',
                'warranty_enabled': True,
                'warranty_start_date': '2026-04-20',
                'warranty_period_value': 1,
                'warranty_period_unit': 'years',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        assignment = ClientProduct.objects.get(
            client=self.client_one,
            product=component_product,
        )
        self.assertIsNone(assignment.warranty_period_value)
        self.assertEqual(assignment.warranty_period_unit, '')
        item = ClientProductWarrantyItem.objects.get(client_product=assignment)
        self.assertEqual(item.source_component, pump)
        self.assertEqual(response.data['assignment']['warranty_component_summary'], '1 active')
        self.assertEqual(len(response.data['assignment']['warranty_items']), 1)

    def test_assign_product_api_can_replace_current_assignment(self):
        response = self.api_client.post(
            f'/api/auth/admin/clients/{self.client_one.id}/assign-product/',
            {
                'product_id': self.other_product.id,
                'assigned_date': '2026-04-20',
                'replace_current': True,
            },
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.client_one_assignment.refresh_from_db()
        self.assertFalse(self.client_one_assignment.is_active)
        self.assertTrue(
            ClientProduct.objects.filter(
                client=self.client_one,
                product=self.other_product,
                is_active=True,
            ).exists()
        )

    def test_assign_product_api_rejects_invalid_assigned_date(self):
        response = self.api_client.post(
            f'/api/auth/admin/clients/{self.pending_client.id}/assign-product/',
            {
                'product_id': self.other_product.id,
                'assigned_date': '20-04-2026',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('assigned_date', response.data)

    def test_assign_product_api_requires_color_for_multi_color_product(self):
        color_product = Product.objects.create(
            name='API Color Purifier',
            description='API product with colors',
            image=SimpleUploadedFile(
                'api-color-product.jpg',
                b'api-color-product-content',
                content_type='image/jpeg',
            ),
        )
        silver_variant = ProductVariant.objects.create(
            product=color_product,
            name='Silver',
            color_code='#C0C0C0',
            sku='SILVER-01',
        )
        ProductVariant.objects.create(
            product=color_product,
            name='Blue',
            color_code='#2563EB',
            sku='BLUE-01',
        )

        missing_color_response = self.api_client.post(
            f'/api/auth/admin/clients/{self.pending_client.id}/assign-product/',
            {
                'product_id': color_product.id,
                'assigned_date': '2026-04-20',
            },
            format='json',
        )
        selected_color_response = self.api_client.post(
            f'/api/auth/admin/clients/{self.pending_client.id}/assign-product/',
            {
                'product_id': color_product.id,
                'variant_id': silver_variant.id,
                'assigned_date': '2026-04-20',
            },
            format='json',
        )

        self.assertEqual(missing_color_response.status_code, 400)
        self.assertIn('variant_id', missing_color_response.data)
        self.assertEqual(selected_color_response.status_code, 200)
        assignment = ClientProduct.objects.get(
            client=self.pending_client,
            product=color_product,
        )
        self.assertEqual(assignment.variant, silver_variant)
        self.assertEqual(selected_color_response.data['assignment']['variant_name'], 'Silver')
        self.assertEqual(
            selected_color_response.data['assignment']['product_display_name'],
            'API Color Purifier - Silver',
        )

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


class DjangoAdminAccessTests(TestCase):
    def setUp(self):
        self.web_client = DjangoClient()

    def test_admin_route_redirects_unauthenticated_to_admin_login(self):
        response = self.web_client.get('/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/admin-login/?next=/admin/')

    def test_admin_route_redirects_admin_to_admin_dashboard(self):
        admin_user = User.objects.create_user(
            username='admin_panel_test',
            email='admin_panel_test@example.com',
            password='SafePass#1234',
            role='admin',
        )
        self.web_client.force_login(admin_user)
        response = self.web_client.get('/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/app/admin-dashboard/')

    def test_admin_subpath_redirects_to_admin_panel(self):
        response = self.web_client.get('/admin/legacy-path/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/admin-login/?next=/admin/')

    def test_node_route_redirects_unauthenticated_to_django_admin_login(self):
        response = self.web_client.get('/node/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/node/login/?next=/node/')

    def test_admin_role_user_is_created_with_django_admin_flags(self):
        admin_user = User.objects.create_user(
            username='django_admin_user',
            email='django_admin_user@example.com',
            password='SafePass#1234',
            role='admin',
        )

        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)

    def test_admin_role_user_can_log_into_django_admin(self):
        User.objects.create_user(
            username='django_admin_login',
            email='django_admin_login@example.com',
            password='SafePass#1234',
            role='admin',
        )

        response = self.web_client.post(
            '/node/login/?next=/node/',
            {
                'username': 'django_admin_login',
                'password': 'SafePass#1234',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/node/')

    def test_admin_group_changelist_page_loads(self):
        admin_user = User.objects.create_user(
            username='django_admin_page',
            email='django_admin_page@example.com',
            password='SafePass#1234',
            role='admin',
        )
        self.web_client.force_login(admin_user)

        response = self.web_client.get('/node/auth/group/')

        self.assertEqual(response.status_code, 200)

    def test_admin_can_reset_user_password_from_django_admin(self):
        admin_user = User.objects.create_user(
            username='django_admin_password_reset',
            email='django_admin_password_reset@example.com',
            password='SafePass#1234',
            role='admin',
        )
        client_user = User.objects.create_user(
            username='django_admin_target_client',
            email='django_admin_target_client@example.com',
            password='OldPass#1234',
            role='client',
        )
        self.web_client.force_login(admin_user)

        change_response = self.web_client.get(f'/node/accounts/user/{client_user.id}/change/')
        self.assertEqual(change_response.status_code, 200)
        self.assertContains(change_response, '../password/', html=False)

        new_password = 'NewSafePass#5678'
        reset_response = self.web_client.post(
            f'/node/accounts/user/{client_user.id}/password/',
            {
                'password1': new_password,
                'password2': new_password,
            },
        )

        self.assertEqual(reset_response.status_code, 302)
        client_user.refresh_from_db()
        self.assertTrue(client_user.check_password(new_password))


class ServicesAndTechniciansTests(TestCase):
    def setUp(self):
        self.web_client = DjangoClient()
        self.api_client = APIClient()
        self.admin = User.objects.create_user(
            username='service_admin',
            email='service_admin@example.com',
            password='SafePass#1234',
            role='admin',
        )
        self.client_user = User.objects.create_user(
            username='water_client',
            email='water_client@example.com',
            password='SafePass#1234',
            role='client',
            phone='+919876543210',
            is_approved=True,
        )

    def test_admin_can_access_services_dashboard(self):
        self.web_client.force_login(self.admin)
        response = self.web_client.get('/app/services/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Water Purifier Services')

    def test_technician_creation_and_service_logging(self):
        self.web_client.force_login(self.admin)
        # Create technician
        create_tech_res = self.web_client.post('/app/technicians/create/', {
            'name': 'Ramesh Kumar',
            'phone': '+919988776655',
            'email': 'ramesh@example.com',
            'skills': 'RO Membrane Specialist',
        })
        self.assertEqual(create_tech_res.status_code, 302)
        tech = Technician.objects.get(phone='+919988776655')
        self.assertEqual(tech.name, 'Ramesh Kumar')

        # Create service job
        create_svc_res = self.web_client.post('/app/services/create/', {
            'client_id': self.client_user.id,
            'technician_id': tech.id,
            'service_type': 'filter_change',
            'status': 'in_progress',
            'amount': '850.00',
            'payment_method': 'upi',
            'payment_status': 'paid',
            'work_notes': 'Sediment and pre-carbon filter changed. TDS reading 45 ppm.',
            'scheduled_date': '2026-11-24',
        })
        self.assertEqual(create_svc_res.status_code, 302)
        svc = ServiceRecord.objects.get(client=self.client_user)
        self.assertEqual(float(svc.amount), 850.00)
        self.assertEqual(svc.payment_status, 'paid')
        self.assertEqual(svc.technician, tech)

    def test_services_and_technicians_api(self):
        self.api_client.force_authenticate(user=self.admin)
        # Create tech via API
        tech_res = self.api_client.post('/api/technicians/', {
            'name': 'API Tech',
            'phone': '+919112233445',
            'skills': 'Water Filter Specialist',
        }, format='json')
        self.assertEqual(tech_res.status_code, 201)
        tech_id = tech_res.data['id']

        # Create service record via API
        svc_res = self.api_client.post('/api/services/', {
            'client': self.client_user.id,
            'technician': tech_id,
            'service_type': 'ro_membrane',
            'status': 'completed',
            'amount': '1200.00',
            'payment_method': 'cash',
            'payment_status': 'paid',
            'work_notes': 'RO membrane replaced.',
        }, format='json')
        self.assertEqual(svc_res.status_code, 201)
        self.assertEqual(float(svc_res.data['amount']), 1200.00)

    def test_service_types_quick_client_and_service_report(self):
        from products.models import ServiceType
        self.web_client.force_login(self.admin)
        # Quick client creation from services
        qc_res = self.web_client.post('/app/services/quick-client/', {
            'username': 'Quick Walkin Client',
            'phone': '9876501234',
            'address': 'Main Road',
        })
        self.assertEqual(qc_res.status_code, 201)
        qc_data = qc_res.json()
        self.assertEqual(qc_data['username'], 'Quick Walkin Client')

        # Create and delete custom ServiceType
        st_res = self.web_client.post('/app/service-types/create/', {'name': 'UV Lamp Replacement'})
        self.assertEqual(st_res.status_code, 302)
        st = ServiceType.objects.get(name='UV Lamp Replacement')

        # Create technician and multi-service-type job with typed machine_name
        tech = Technician.objects.create(name='Arun Tech', phone='+919800112233')
        today = timezone.localdate()
        svc_res = self.web_client.post('/app/services/create/', {
            'client_id': qc_data['id'],
            'machine_name': 'Kent Grand Plus RO',
            'technician_id': tech.id,
            'service_types_json': json.dumps(['UV Lamp Replacement', 'TDS Check']),
            'status': 'completed',
            'amount': '1500.00',
            'payment_method': 'upi',
            'payment_status': 'paid',
            'scheduled_date': today.isoformat(),
        })
        self.assertEqual(svc_res.status_code, 302)
        svc = ServiceRecord.objects.get(client_id=qc_data['id'])
        self.assertEqual(svc.machine_name, 'Kent Grand Plus RO')
        self.assertEqual(svc.service_types, ['UV Lamp Replacement', 'TDS Check'])

        # Check Service & Technician Report
        rep_res = self.web_client.get('/app/reports/services/', {'preset': 'this_month'})
        self.assertEqual(rep_res.status_code, 200)
        self.assertContains(rep_res, 'Arun Tech')
        self.assertContains(rep_res, '1500')
        self.assertEqual(rep_res.context['month_completed'], 1)
        self.assertEqual(float(rep_res.context['month_revenue']), 1500.0)

        # Delete custom ServiceType
        del_res = self.web_client.post(f'/app/service-types/{st.id}/delete/')
        self.assertEqual(del_res.status_code, 302)
        self.assertFalse(ServiceType.objects.filter(id=st.id).exists())

    def test_services_page_includes_assigned_client_purifiers_and_validates_ownership(self):
        product = Product.objects.create(name='PureH2O RO', description='RO System')
        assignment = ClientProduct.objects.create(
            client=self.client_user,
            product=product,
            installation_label='Home',
            is_active=True,
        )
        other_client = User.objects.create_user(
            username='other_service_client',
            email='other@example.com',
            password='SafePass#1234',
            role='client',
            phone='+919876543219',
            is_approved=True,
        )
        self.web_client.force_login(self.admin)

        response = self.web_client.get('/app/services/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="clientAssignmentsData"', html=False)
        self.assertContains(response, 'PureH2O RO - Home')
        self.assertContains(response, 'id="svcQuickTypePills"', html=False)

        # Creating service with mismatched client_product_id ignores foreign assignment safely
        res = self.web_client.post('/app/services/create/', {
            'client_id': other_client.id,
            'client_product_id': assignment.id,
            'machine_name': 'Kent Grand',
            'service_types_json': json.dumps(['TDS Check']),
            'status': 'pending',
            'amount': '500.00',
        })
        self.assertEqual(res.status_code, 302)
        created = ServiceRecord.objects.get(client=other_client)
        self.assertIsNone(created.client_product)
        self.assertEqual(created.machine_name, 'Kent Grand')

    def test_service_record_api_blocks_client_mutations(self):
        service = ServiceRecord.objects.create(
            client=self.client_user,
            machine_name='PureH2O RO',
            service_type='Filter Change',
            status='pending',
            amount=500,
        )
        self.api_client.force_authenticate(user=self.client_user)
        patch_res = self.api_client.patch(f'/api/services/{service.id}/', {'status': 'completed'})
        del_res = self.api_client.delete(f'/api/services/{service.id}/')
        self.assertEqual(patch_res.status_code, 403)
        self.assertEqual(del_res.status_code, 403)
        service.refresh_from_db()
        self.assertEqual(service.status, 'pending')


class AppReleaseAndVersionManagerTests(TestCase):
    def setUp(self):
        self.web_client = DjangoClient()
        self.api_client = APIClient()
        self.admin = User.objects.create_user(
            username='release_admin',
            email='release_admin@example.com',
            password='SafePass#1234',
            role='admin',
        )

    def test_app_version_api_returns_dynamic_versions(self):
        AppRelease.objects.create(
            app_type='customer',
            version_name='2.1.0',
            version_code=5,
            min_supported_version_code=2,
            release_notes='New customer features',
            is_active=True,
        )
        AppRelease.objects.create(
            app_type='admin',
            version_name='1.5.0',
            version_code=3,
            min_supported_version_code=1,
            release_notes='Technician assignment update',
            is_active=True,
        )

        response = self.api_client.get('/api/auth/app/version/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['customer_app']['latest_version'], '2.1.0')
        self.assertEqual(response.data['customer_app']['latest_version_code'], 5)
        self.assertEqual(response.data['admin_app']['latest_version'], '1.5.0')
        self.assertEqual(response.data['admin_app']['latest_version_code'], 3)


class UnifiedWhatsAppHubTests(TestCase):
    def setUp(self):
        self.web_client = DjangoClient()
        self.admin = User.objects.create_user(
            username='wa_admin',
            email='wa_admin@example.com',
            password='SafePass#1234',
            role='admin',
        )

    def test_whatsapp_hub_renders_unified_tabs(self):
        self.web_client.force_login(self.admin)
        response = self.web_client.get('/app/whatsapp-integration/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'WhatsApp Hub')
        self.assertContains(response, 'Live Chats')
        self.assertContains(response, 'QR Code & Scanner')
        self.assertContains(response, 'Message Settings & Pacing')

    def test_whatsapp_chats_redirects_to_unified_hub(self):
        self.web_client.force_login(self.admin)
        response = self.web_client.get('/app/whatsapp-chats/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/app/whatsapp-integration/?tab=chats', response.url)


class ErrorHandlingTests(TestCase):
    def setUp(self):
        self.web_client = DjangoClient()
        self.api_client = APIClient()

    def test_api_404_returns_json_error(self):
        response = self.api_client.get('/api/non-existent-endpoint/')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response['content-type'], 'application/json')
        data = response.json()
        self.assertIn('error', data)
        self.assertEqual(data['error'], 'Not Found')

    def test_web_404_returns_html_error(self):
        response = self.web_client.get('/non-existent-page/')
        self.assertEqual(response.status_code, 404)
        self.assertIn('text/html', response['content-type'])


class PublicWebsitePagesTests(TestCase):
    def setUp(self):
        self.client = DjangoClient()

    def test_all_public_website_pages_render_with_pureh2o_details(self):
        pages = [
            ('/', 'Better water.'),
            ('/about/', 'Ashif'),
            ('/our-products/', 'Aqua V5 RO Water Purifier'),
            ('/solutions/', 'Solutions for Every Need'),
            ('/gallery/', '@_pure_h2o'),
            ('/contact/', 'pureh2opattambi@gmail.com'),
        ]
        for url, expected_text in pages:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, f'Failed on {url}')
            self.assertContains(response, expected_text)
            self.assertContains(response, '/login/')
            self.assertContains(response, 'wa.me/919087495253')


class MediaCleanupTests(TestCase):
    def _dummy_png(self, name='sample.png'):
        from django.core.files.uploadedfile import SimpleUploadedFile

        # Minimal valid 1x1 PNG bytes
        png_bytes = (
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
            b'\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00'
            b'\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82'
        )
        return SimpleUploadedFile(name, png_bytes, content_type='image/png')

    def test_gallery_photo_replace_and_delete_removes_files_from_storage(self):
        import os
        import tempfile
        from django.test import override_settings
        from accounts.models import GalleryPhoto

        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(MEDIA_ROOT=tmpdir):
                photo = GalleryPhoto.objects.create(
                    title='Install 1',
                    image=self._dummy_png('first.png'),
                )
                first_path = photo.image.path
                self.assertTrue(os.path.exists(first_path))

                photo.image = self._dummy_png('second.png')
                photo.save()
                second_path = photo.image.path
                self.assertFalse(os.path.exists(first_path))
                self.assertTrue(os.path.exists(second_path))

                photo.delete()
                self.assertFalse(os.path.exists(second_path))

    def test_product_delete_removes_image_from_storage(self):
        import os
        import tempfile
        from django.test import override_settings
        from products.models import Product

        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(MEDIA_ROOT=tmpdir):
                product = Product.objects.create(
                    name='RO Unit',
                    description='Test',
                    image=self._dummy_png('ro.png'),
                )
                img_path = product.image.path
                self.assertTrue(os.path.exists(img_path))

                product.delete()
                self.assertFalse(os.path.exists(img_path))


class MobileAdminParityApiTests(TestCase):
    def _dummy_png(self, name='sample.png'):
        import io
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new('RGB', (40, 40), (14, 116, 144)).save(buf, format='PNG')
        return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')

    def setUp(self):
        self.admin = User.objects.create_user(
            username='mob_admin',
            email='mob_admin@example.com',
            password='SafePass#1234',
            role='admin',
            is_approved=True,
        )
        self.client_user = User.objects.create_user(
            username='mob_client',
            email='mob_client@example.com',
            password='SafePass#1234',
            role='client',
            phone='+919876543288',
            address='Pattambi',
            is_approved=False,
        )
        self.api_client = APIClient()
        self.api_client.force_authenticate(user=self.admin)

    def test_product_variants_warranty_presets_and_approve_assign_flow(self):
        import json
        import tempfile
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(MEDIA_ROOT=tmpdir):
                create_res = self.api_client.post(
                    '/api/products/',
                    {
                        'name': 'Pure Elite Max',
                        'description': 'UV + RO purifier',
                        'spares_json': json.dumps([
                            {'name': 'Sediment Filter', 'duration': '3 Months', 'duration_days': 90},
                        ]),
                        'warranty_components_json': json.dumps([
                            {'name': 'Pump', 'warranty_period_value': 1, 'warranty_period_unit': 'years', 'include_by_default': True},
                        ]),
                    },
                )
                self.assertEqual(create_res.status_code, 201)
                product_id = create_res.data['id']

                var_res = self.api_client.post(
                    f'/api/products/{product_id}/variants/',
                    {
                        'name': 'Cobalt Blue',
                        'color_code': '#1D4ED8',
                        'image': self._dummy_png('blue.png'),
                    },
                )
                self.assertEqual(var_res.status_code, 201)
                variant_id = var_res.data['id']

                list_res = self.api_client.get('/api/products/')
                self.assertEqual(list_res.status_code, 200)
                created_prod = next(item for item in list_res.data if item['id'] == product_id)
                self.assertTrue(created_prod['primary_image_url'])
                self.assertEqual(len(created_prod['variants']), 1)
                self.assertEqual(len(created_prod['warranty_components']), 1)

                presets_res = self.api_client.get('/api/products/warranty-presets/')
                self.assertEqual(presets_res.status_code, 200)
                self.assertEqual(presets_res.data[0]['name'], 'Pump')

                # Approve & Assign in one step (auto-approves pending client without serial_number)
                assign_res = self.api_client.post(
                    f'/api/auth/admin/clients/{self.client_user.id}/assign-product/',
                    {
                        'product_id': product_id,
                        'variant_id': variant_id,
                        'installation_label': 'Kitchen',
                        'warranty_enabled': True,
                        'warranty_start_date': '2026-12-01',
                        'warranty_period_value': 1,
                        'warranty_period_unit': 'years',
                    },
                    format='json',
                )
                self.assertEqual(assign_res.status_code, 200)
                self.assertTrue(assign_res.data['client_is_approved'])
                self.assertTrue(assign_res.data['assignment']['product_image'])
                self.client_user.refresh_from_db()
                self.assertTrue(self.client_user.is_approved)

                # Test warranty replacement API
                cp_id = assign_res.data['assignment']['client_product_id']
                w_item_id = assign_res.data['assignment']['warranty_items'][0]['id']
                rep_res = self.api_client.post(
                    f'/api/client-products/{cp_id}/warranty/{w_item_id}/replace/',
                    {
                        'replacement_date': '2026-12-01',
                        'replacement_type': 'under_warranty',
                        'warranty_policy': 'remaining',
                        'note': 'Pump replaced cleanly',
                    },
                    format='json',
                )
                self.assertEqual(rep_res.status_code, 200)

    def test_service_reports_gallery_website_products_and_support_settings_apis(self):
        import tempfile
        from django.test import override_settings

        tech = Technician.objects.create(name='Arun', phone='+919876500001', is_active=True)
        ServiceRecord.objects.create(
            client=self.client_user,
            technician=tech,
            machine_name='Aqua V5',
            service_type='Membrane Check',
            status='completed',
            amount=850,
            payment_status='paid',
        )

        # Service & Technician Report API
        srv_res = self.api_client.get('/api/auth/admin/reports/services/', {'preset': 'all'})
        self.assertEqual(srv_res.status_code, 200)
        self.assertEqual(srv_res.data['overview']['total_jobs'], 1)
        self.assertEqual(srv_res.data['overview']['paid_revenue'], 850.0)
        self.assertEqual(srv_res.data['technician_metrics'][0]['name'], 'Arun')

        # Assignment Report API with detailed list
        rep_res = self.api_client.get('/api/auth/admin/reports/', {'status': 'all'})
        self.assertEqual(rep_res.status_code, 200)
        self.assertIn('assignments', rep_res.data)
        self.assertIn('filtered_summary', rep_res.data)

        # SpareTemplate & ServiceType APIs under /api/
        st_res = self.api_client.post('/api/service-types/', {'name': 'RO Sanitizing'}, format='json')
        self.assertEqual(st_res.status_code, 201)
        tmpl_res = self.api_client.get('/api/spare-templates/')
        self.assertEqual(tmpl_res.status_code, 200)

        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(MEDIA_ROOT=tmpdir):
                # Gallery API
                gal_post = self.api_client.post(
                    '/api/auth/admin/gallery/',
                    {'title': 'Kochi Site', 'image': self._dummy_png('gal.png')},
                )
                self.assertEqual(gal_post.status_code, 201)
                gal_id = gal_post.data['id']
                self.assertEqual(self.api_client.patch(f'/api/auth/admin/gallery/{gal_id}/', {'title': 'Kochi Updated'}).status_code, 200)
                self.assertEqual(self.api_client.delete(f'/api/auth/admin/gallery/{gal_id}/').status_code, 204)

                # Website Products API
                wp_post = self.api_client.post(
                    '/api/auth/admin/website-products/',
                    {
                        'title': 'PureHome Gold',
                        'description': 'Alkaline RO',
                        'position': 1,
                        'is_published': 'true',
                        'is_homepage_featured': 'true',
                        'image': self._dummy_png('wp.png'),
                    },
                )
                self.assertEqual(wp_post.status_code, 201)
                self.assertTrue(wp_post.data['is_homepage_featured'])
                self.assertEqual(self.api_client.delete(f"/api/auth/admin/website-products/{wp_post.data['id']}/").status_code, 204)

        # Password reset & Support settings & non-admin blocks
        self.assertEqual(
            self.api_client.post(
                f'/api/auth/admin/clients/{self.client_user.id}/reset-password/',
                {'new_password': 'NewPass#9876'},
                format='json',
            ).status_code,
            200,
        )
        self.assertEqual(
            self.api_client.put(
                '/api/auth/admin/support-settings/',
                {'company_name': 'Pure H2O Care', 'support_phone': '+919087495253'},
                format='json',
            ).status_code,
            200,
        )
        self.api_client.force_authenticate(user=self.client_user)
        self.assertEqual(self.api_client.get('/api/auth/admin/reports/services/').status_code, 403)
        self.assertEqual(self.api_client.get('/api/auth/admin/gallery/').status_code, 403)
        self.assertEqual(self.api_client.get('/api/auth/admin/website-products/').status_code, 403)

    def test_privacy_policy_and_account_deletion_endpoints(self):
        client = DjangoClient()
        pp = client.get('/privacy-policy/')
        self.assertEqual(pp.status_code, 200)
        self.assertContains(pp, 'Privacy Policy')
        self.assertContains(pp, '/delete-account/')

        da = client.get('/delete-account/')
        self.assertEqual(da.status_code, 200)
        self.assertContains(da, 'Delete Account')

        # API self-delete works for client user, blocked for admin
        self.api_client.force_authenticate(user=self.admin)
        self.assertEqual(self.api_client.post('/api/auth/account/delete/').status_code, 400)

        self.api_client.force_authenticate(user=self.client_user)
        del_res = self.api_client.post('/api/auth/account/delete/')
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(User.objects.filter(id=self.client_user.id).exists())





