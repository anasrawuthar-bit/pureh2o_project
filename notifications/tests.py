from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import SupportSettings, User
from products.models import ClientProduct, Product, Spare

from .models import (
    DeviceToken,
    Notification,
    PushDelivery,
    WhatsAppDelivery,
    WhatsAppTemplate,
)
from .push import deliver_pending_push_notifications, prepare_notification_push_delivery
from .services import sync_spare_notifications_for_user
from .whatsapp_admin import (
    WhatsAppAdminError,
    create_spare_template,
    import_whatsapp_templates,
    test_whatsapp_connection,
)
from .whatsapp import (
    backfill_recent_spare_whatsapp_deliveries,
    build_spare_whatsapp_payload,
    build_template_text_payload,
    build_assignment_whatsapp_notification,
    create_assignment_whatsapp_notification,
    create_replacement_whatsapp_notification,
    deliver_pending_spare_whatsapp_notifications,
    send_test_whatsapp_message,
)


class PushNotificationApiTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            username='push_client',
            email='push_client@example.com',
            password='testpass123',
            role='client',
            phone='5551002000',
            address='Push street',
        )
        from rest_framework.authtoken.models import Token
        from rest_framework.test import APIClient

        self.token = Token.objects.create(user=self.client_user)
        self.api_client = APIClient()
        self.api_client.credentials(HTTP_AUTHORIZATION=f'Token {self.token.key}')

    def test_client_can_register_and_update_fcm_device_token(self):
        token = 'fcm-token-' + ('a' * 40)
        response = self.api_client.post(
            '/api/devices/register/',
            {
                'token': token,
                'platform': 'android',
                'device_name': 'Pixel 8',
                'app_version': '1.0.0',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 201)
        device = DeviceToken.objects.get(token=token)
        self.assertEqual(device.user, self.client_user)
        self.assertEqual(device.platform, DeviceToken.PLATFORM_ANDROID)
        self.assertTrue(device.is_active)

        response = self.api_client.post(
            '/api/devices/register/',
            {
                'token': token,
                'platform': 'android',
                'device_name': 'Pixel 8 Pro',
                'app_version': '1.0.1',
            },
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(DeviceToken.objects.filter(token=token).count(), 1)
        device.refresh_from_db()
        self.assertEqual(device.device_name, 'Pixel 8 Pro')
        self.assertEqual(device.app_version, '1.0.1')

    def test_client_can_unregister_fcm_device_token(self):
        device = DeviceToken.objects.create(
            user=self.client_user,
            token='fcm-token-' + ('b' * 40),
            platform=DeviceToken.PLATFORM_ANDROID,
        )

        response = self.api_client.post(
            '/api/devices/unregister/',
            {'token': device.token},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        device.refresh_from_db()
        self.assertFalse(device.is_active)

    def test_client_can_clear_all_notifications(self):
        Notification.objects.create(
            user=self.client_user,
            title='First',
            message='First message',
            notification_type='support',
        )
        Notification.objects.create(
            user=self.client_user,
            title='Second',
            message='Second message',
            notification_type='support',
        )

        response = self.api_client.delete('/api/notifications/clear_all/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['deleted'], 2)
        self.assertFalse(Notification.objects.filter(user=self.client_user).exists())


class PushNotificationDeliveryTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            username='push_delivery_client',
            email='push_delivery_client@example.com',
            password='testpass123',
            role='client',
            phone='5551003000',
            address='Push delivery street',
        )
        self.device = DeviceToken.objects.create(
            user=self.client_user,
            token='fcm-token-' + ('c' * 40),
            platform=DeviceToken.PLATFORM_ANDROID,
        )

    def test_notification_create_prepares_push_delivery_for_client_device(self):
        notification = Notification.objects.create(
            user=self.client_user,
            title='Product Assigned',
            message='RO Purifier assigned.',
            notification_type='maintenance',
            redirect_url='/products/detail/1/',
        )

        delivery = PushDelivery.objects.get(notification=notification, device=self.device)
        self.assertEqual(delivery.status, PushDelivery.STATUS_PENDING)

    @override_settings(
        FCM_ENABLED=True,
        FIREBASE_SERVICE_ACCOUNT_JSON='{"project_id":"pureh2o-test"}',
    )
    @patch('notifications.push._get_firebase_messaging')
    @patch('notifications.signals.send_push_for_notification')
    def test_deliver_pending_push_notifications_marks_delivery_sent(
        self,
        mock_signal_send,
        mock_messaging,
    ):
        messaging = Mock()
        messaging.Notification.side_effect = lambda **kwargs: {'notification': kwargs}
        messaging.AndroidNotification.side_effect = lambda **kwargs: {'android_notification': kwargs}
        messaging.AndroidConfig.side_effect = lambda **kwargs: {'android': kwargs}
        messaging.Message.side_effect = lambda **kwargs: {'message': kwargs}
        messaging.send.return_value = 'projects/pureh2o/messages/123'
        mock_messaging.return_value = messaging

        notification = Notification.objects.create(
            user=self.client_user,
            title='Spare Due Soon',
            message='Sediment Filter is due soon.',
            notification_type='spare_change',
            redirect_url='/products/detail/1/',
        )
        prepare_notification_push_delivery(notification)

        summary = deliver_pending_push_notifications()

        self.assertEqual(summary['sent'], 1)
        delivery = PushDelivery.objects.get(notification=notification, device=self.device)
        self.assertEqual(delivery.status, PushDelivery.STATUS_SENT)
        self.assertEqual(delivery.external_message_id, 'projects/pureh2o/messages/123')


class SpareWhatsAppDeliveryTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            username='wa_client',
            email='wa_client@example.com',
            password='testpass123',
            role='client',
            phone='+971501234567',
            address='Client street 1',
            spare_alert_lead_days=30,
        )
        self.admin_user = User.objects.create_user(
            username='wa_admin',
            email='wa_admin@example.com',
            password='testpass123',
            role='admin',
        )
        image = SimpleUploadedFile(
            'wa-product.jpg',
            b'fake-image-content',
            content_type='image/jpeg',
        )
        self.product = Product.objects.create(
            name='RO Purifier',
            description='WhatsApp reminder test purifier',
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

    def _enable_spare_whatsapp(self, **overrides):
        defaults = {
            'id': 1,
            'company_name': 'Pure H2O',
            'support_phone': '+971500000111',
            'support_email': 'support@example.com',
            'support_address': 'Support HQ',
            'spare_whatsapp_notifications_enabled': True,
            'spare_whatsapp_assignment_enabled': True,
            'spare_whatsapp_assignment_template_name': 'product_assigned_alert',
            'spare_whatsapp_assignment_template_language': 'en_US',
            'spare_whatsapp_replacement_enabled': True,
            'spare_whatsapp_replacement_template_name': 'spare_replaced_alert',
            'spare_whatsapp_replacement_template_language': 'en_US',
            'spare_whatsapp_template_name': 'spare_expiry_alert',
            'spare_whatsapp_template_language': 'en_US',
        }
        defaults.update(overrides)
        return SupportSettings.objects.create(**defaults)

    def test_sync_creates_pending_whatsapp_delivery_for_client_spare_alert(self):
        self._enable_spare_whatsapp()
        sync_spare_notifications_for_user(self.client_user)

        notification = Notification.objects.get(
            user=self.client_user,
            notification_type='spare_change',
        )
        self.assertTrue(notification.dedupe_key.startswith('spare:'))

        delivery = WhatsAppDelivery.objects.get(notification=notification)
        self.assertEqual(delivery.status, WhatsAppDelivery.STATUS_PENDING)
        self.assertEqual(delivery.recipient_phone, '+971501234567')

    def test_backfill_creates_delivery_for_recent_existing_spare_notification(self):
        self._enable_spare_whatsapp()
        notification = Notification.objects.create(
            user=self.client_user,
            title='Spare Replacement Due Today',
            message='Carbon Filter for RO Purifier is due today.',
            notification_type='spare_change',
            dedupe_key='spare:1:1:2026-04-24:due_today:pending',
        )

        created_count = backfill_recent_spare_whatsapp_deliveries()

        self.assertEqual(created_count, 1)
        self.assertTrue(
            WhatsAppDelivery.objects.filter(notification=notification).exists()
        )

    def test_assignment_message_points_to_dashboard_schedule(self):
        self._enable_spare_whatsapp()

        notification = create_assignment_whatsapp_notification(self.assignment)

        self.assertIn('RO Purifier has been assigned', notification.message)
        self.assertIn('View your dashboard for the full spare schedule.', notification.message)
        self.assertNotIn('Carbon Filter: next due', notification.message)
        self.assertTrue(
            WhatsAppDelivery.objects.filter(notification=notification).exists()
        )

    @override_settings(
        WHATSAPP_BUSINESS_ACCOUNT_ID='9988776655',
        WHATSAPP_PHONE_NUMBER_ID='1234567890',
        WHATSAPP_ACCESS_TOKEN='meta-token',
        WHATSAPP_CLOUD_API_VERSION='v25.0',
    )
    @patch('notifications.whatsapp.requests.post')
    def test_assignment_notification_sends_whatsapp_immediately(self, mock_post):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {'messages': [{'id': 'wamid.assignment'}]}
        mock_post.return_value = mock_response
        self._enable_spare_whatsapp(
            spare_whatsapp_assignment_enabled=True,
            spare_whatsapp_assignment_template_name='product_assigned_alert',
            spare_whatsapp_assignment_template_language='en_US',
        )

        notification = create_assignment_whatsapp_notification(self.assignment)

        delivery = WhatsAppDelivery.objects.get(notification=notification)
        self.assertEqual(delivery.status, WhatsAppDelivery.STATUS_SENT)
        self.assertEqual(delivery.external_message_id, 'wamid.assignment')
        mock_post.assert_called_once()

    def test_replacement_message_can_be_disabled(self):
        self._enable_spare_whatsapp(spare_whatsapp_replacement_enabled=False)

        notification = create_replacement_whatsapp_notification(
            client_product=self.assignment,
            spare=self.spare,
            next_due_date=timezone.now().date() + timedelta(days=30),
        )

        self.assertIn('has been marked as replaced', notification.message)
        self.assertFalse(
            WhatsAppDelivery.objects.filter(notification=notification).exists()
        )

    @override_settings(
        WHATSAPP_BUSINESS_ACCOUNT_ID='9988776655',
        WHATSAPP_PHONE_NUMBER_ID='1234567890',
        WHATSAPP_ACCESS_TOKEN='meta-token',
        WHATSAPP_CLOUD_API_VERSION='v25.0',
    )
    @patch('notifications.whatsapp.requests.post')
    def test_replacement_notification_sends_whatsapp_immediately(self, mock_post):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {'messages': [{'id': 'wamid.replacement'}]}
        mock_post.return_value = mock_response
        self._enable_spare_whatsapp(
            spare_whatsapp_replacement_enabled=True,
            spare_whatsapp_replacement_template_name='spare_replaced_alert',
            spare_whatsapp_replacement_template_language='en_US',
        )

        notification = create_replacement_whatsapp_notification(
            client_product=self.assignment,
            spare=self.spare,
            next_due_date=timezone.now().date() + timedelta(days=30),
        )

        delivery = WhatsAppDelivery.objects.get(notification=notification)
        self.assertEqual(delivery.status, WhatsAppDelivery.STATUS_SENT)
        self.assertEqual(delivery.external_message_id, 'wamid.replacement')
        mock_post.assert_called_once()

    @override_settings(
        WHATSAPP_BUSINESS_ACCOUNT_ID='9988776655',
        WHATSAPP_PHONE_NUMBER_ID='1234567890',
        WHATSAPP_ACCESS_TOKEN='meta-token',
        WHATSAPP_CLOUD_API_VERSION='v23.0',
    )
    @patch('notifications.whatsapp.requests.post')
    def test_delivery_posts_meta_template_message_and_marks_sent(self, mock_post):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {
            'messages': [
                {
                    'id': 'wamid.HBgLMjM0NTY3ODkwFQIAERgSODQxRjE2N0Y0',
                }
            ]
        }
        mock_post.return_value = mock_response
        self._enable_spare_whatsapp(
            company_name='Pure H2O',
            support_phone='+971500000111',
            support_email='support@example.com',
            support_address='Support HQ',
            spare_whatsapp_notifications_enabled=True,
            spare_whatsapp_template_name='spare_expiry_alert',
            spare_whatsapp_template_language='en_US',
        )
        sync_spare_notifications_for_user(self.client_user)

        delivery = WhatsAppDelivery.objects.get()
        self.assertEqual(delivery.status, WhatsAppDelivery.STATUS_SENT)
        self.assertEqual(delivery.template_name, 'spare_expiry_alert')
        self.assertEqual(delivery.template_language, 'en_US')
        self.assertTrue(delivery.external_message_id.startswith('wamid.'))
        self.assertIsNotNone(delivery.sent_at)

        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        self.assertEqual(
            args[0],
            'https://graph.facebook.com/v23.0/1234567890/messages',
        )
        payload = kwargs['json']
        self.assertEqual(payload['messaging_product'], 'whatsapp')
        self.assertEqual(payload['type'], 'template')
        self.assertEqual(payload['template']['name'], 'spare_expiry_alert')
        self.assertEqual(payload['template']['language']['code'], 'en_US')
        self.assertEqual(payload['to'], '+971501234567')
        body_parameters = payload['template']['components'][0]['parameters']
        self.assertEqual(body_parameters[0]['type'], 'text')
        self.assertIn('Carbon Filter', body_parameters[0]['text'])

    @override_settings(
        WHATSAPP_BUSINESS_ACCOUNT_ID='9988776655',
        WHATSAPP_PHONE_NUMBER_ID='1234567890',
        WHATSAPP_ACCESS_TOKEN='meta-token',
        WHATSAPP_CLOUD_API_VERSION='v23.0',
    )
    def test_delivery_marks_failed_when_client_phone_is_missing(self):
        self.client_user.phone = ''
        self.client_user.save(update_fields=['phone'])
        self._enable_spare_whatsapp(
            company_name='Pure H2O',
            support_phone='+971500000111',
            support_email='support@example.com',
            support_address='Support HQ',
            spare_whatsapp_notifications_enabled=True,
            spare_whatsapp_template_name='spare_expiry_alert',
            spare_whatsapp_template_language='en_US',
        )
        notification = Notification.objects.create(
            user=self.client_user,
            title='Spare Replacement Due Soon',
            message='Carbon Filter for RO Purifier is due in 3 day(s).',
            notification_type='spare_change',
            dedupe_key='spare:1:1:2026-04-27:due_soon:pending',
        )
        backfill_recent_spare_whatsapp_deliveries()

        summary = deliver_pending_spare_whatsapp_notifications()

        self.assertEqual(summary['attempted'], 1)
        self.assertEqual(summary['sent'], 0)
        self.assertEqual(summary['failed'], 1)
        delivery = WhatsAppDelivery.objects.get(notification=notification)
        self.assertEqual(delivery.status, WhatsAppDelivery.STATUS_FAILED)
        self.assertIn('missing or invalid', delivery.last_error.lower())


class WhatsAppAdminApiTests(TestCase):
    def setUp(self):
        SupportSettings.objects.create(
            id=1,
            company_name='Pure H2O',
            support_phone='+971500000111',
            support_email='support@example.com',
            support_address='Support HQ',
            whatsapp_business_account_id='waba-123',
            whatsapp_phone_number_id='phone-456',
            whatsapp_access_token='secret-token',
        )

    def _response(self, payload, ok=True):
        response = Mock()
        response.ok = ok
        response.json.return_value = payload
        return response

    @patch('notifications.whatsapp_admin.requests.request')
    def test_connection_reads_account_templates_and_phone_numbers(self, mock_request):
        mock_request.side_effect = [
            self._response({'id': 'waba-123', 'name': 'Pure H2O WABA'}),
            self._response(
                {
                    'data': [
                        {'id': 'tpl-1', 'name': 'spare_expiry_alert', 'language': 'en_US'}
                    ]
                }
            ),
            self._response(
                {
                    'data': [
                        {'id': 'phone-456', 'display_phone_number': '+971500000111'}
                    ]
                }
            ),
        ]

        result = test_whatsapp_connection()

        self.assertEqual(result['account']['id'], 'waba-123')
        self.assertEqual(result['template_count_preview'], 1)
        self.assertEqual(result['phone_numbers_count'], 1)
        self.assertTrue(result['linked_phone_found'])
        self.assertEqual(mock_request.call_count, 3)
        self.assertEqual(mock_request.call_args_list[0].kwargs['params']['fields'], 'id')

    @patch('notifications.whatsapp_admin.requests.request')
    def test_create_spare_template_normalizes_name_and_saves_template(self, mock_request):
        mock_request.return_value = self._response(
            {
                'id': 'tpl-001',
                'status': 'PENDING',
                'category': 'UTILITY',
            }
        )

        result = create_spare_template(
            template_name='Spare Expiry Alert 2026',
            language='en_US',
            example_text='Filter replacement due soon.',
        )

        template = result['template']
        self.assertEqual(template.name, 'spare_expiry_alert_2026')
        self.assertEqual(template.language, 'en_US')
        self.assertTrue(
            WhatsAppTemplate.objects.filter(
                name='spare_expiry_alert_2026',
                language='en_US',
            ).exists()
        )

        request_payload = mock_request.call_args.kwargs['json']
        self.assertEqual(request_payload['name'], 'spare_expiry_alert_2026')
        self.assertEqual(request_payload['category'], 'UTILITY')
        self.assertEqual(request_payload['components'][0]['text'], '{{1}}')

    @patch('notifications.whatsapp_admin.requests.request')
    def test_import_whatsapp_templates_saves_records_from_meta(self, mock_request):
        mock_request.return_value = self._response(
            {
                'data': [
                    {
                        'id': 'tpl-1',
                        'name': 'spare_expiry_alert',
                        'language': 'en_US',
                        'category': 'UTILITY',
                        'status': 'APPROVED',
                    },
                    {
                        'id': 'tpl-2',
                        'name': 'service_reminder',
                        'language': 'en',
                        'category': 'UTILITY',
                        'status': 'PENDING',
                    },
                ]
            }
        )

        result = import_whatsapp_templates()

        self.assertEqual(result['imported'], 2)
        self.assertEqual(result['seen'], 2)
        self.assertEqual(WhatsAppTemplate.objects.count(), 2)
        self.assertTrue(
            WhatsAppTemplate.objects.filter(
                name='spare_expiry_alert',
                language='en_US',
                status='APPROVED',
            ).exists()
        )

    @patch('notifications.whatsapp_admin.requests.request')
    def test_import_whatsapp_templates_retries_with_waba_from_phone_number(self, mock_request):
        mock_request.side_effect = [
            self._response(
                {
                    'error': {
                        'message': '(#100) Tried accessing nonexisting field (message_templates)',
                        'code': 100,
                    }
                },
                ok=False,
            ),
            self._response(
                {
                    'id': 'phone-456',
                    'whatsapp_business_account': {'id': 'real-waba-999'},
                }
            ),
            self._response(
                {
                    'data': [
                        {
                            'id': 'tpl-1',
                            'name': 'fallback_template',
                            'language': 'en_US',
                            'category': 'UTILITY',
                            'status': 'APPROVED',
                        }
                    ]
                }
            ),
        ]

        result = import_whatsapp_templates()

        self.assertEqual(result['imported'], 1)
        self.assertTrue(
            WhatsAppTemplate.objects.filter(
                name='fallback_template',
                language='en_US',
            ).exists()
        )
        self.assertIn('/real-waba-999/message_templates', mock_request.call_args_list[2].kwargs['url'])

    @patch('notifications.whatsapp_admin.requests.request')
    def test_import_whatsapp_templates_gives_clear_error_for_wrong_id(self, mock_request):
        mock_request.side_effect = [
            self._response(
                {
                    'error': {
                        'message': '(#100) Tried accessing nonexisting field (message_templates)',
                        'code': 100,
                    }
                },
                ok=False,
            ),
            self._response({'id': 'phone-456'}),
        ]

        with self.assertRaisesMessage(WhatsAppAdminError, 'Use the WhatsApp Business Account ID'):
            import_whatsapp_templates()


class WhatsAppTestMessagePayloadTests(TestCase):
    def test_hello_world_template_payload_matches_meta_sample(self):
        payload = build_template_text_payload(
            message_text='This text is ignored by hello_world.',
            config={
                'template_name': 'hello_world',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )

        self.assertEqual(
            payload,
            {
                'messaging_product': 'whatsapp',
                'recipient_type': 'individual',
                'to': '919048253862',
                'type': 'template',
                'template': {
                    'name': 'hello_world',
                    'language': {'code': 'en_US'},
                },
            },
        )

    def test_custom_test_template_keeps_single_body_parameter(self):
        payload = build_template_text_payload(
            message_text='Pure H2O test message.',
            config={
                'template_name': 'spare_expiry_alert',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )

        self.assertEqual(
            payload['template']['components'][0]['parameters'][0]['text'],
            'Pure H2O test message.',
        )

    def test_imported_template_uses_its_placeholder_count(self):
        WhatsAppTemplate.objects.create(
            name='job_created_update',
            language='en',
            category='UTILITY',
            status='APPROVED',
            raw_payload={
                'components': [
                    {
                        'type': 'BODY',
                        'text': (
                            'Hello {{1}}, your ticket {{2}} has been created.\n'
                            'Device: {{3}}\nIssue: {{4}}\nStatus: {{5}}'
                        ),
                    }
                ]
            },
        )

        payload = build_template_text_payload(
            message_text='Pure H2O test message.',
            config={
                'template_name': 'job_created_update',
                'template_language': 'en',
            },
            recipient_phone='919048253862',
        )

        parameters = payload['template']['components'][0]['parameters']
        self.assertEqual(len(parameters), 5)
        self.assertEqual(parameters[0]['text'], 'Pure H2O test message.')
        self.assertEqual(parameters[4]['text'], 'Pure H2O test message.')

    def test_manual_spare_reminder_uses_spare_expiry_template_variables(self):
        SupportSettings.objects.create(
            id=1,
            company_name='Pure H2O',
            support_phone='+919048253862',
        )
        product = Product.objects.create(
            name='LX2 Water Purifier',
            description='Manual reminder purifier',
            image=SimpleUploadedFile('manual-reminder.jpg', b'image', content_type='image/jpeg'),
        )
        spare = Spare.objects.create(
            product=product,
            name='Sediment Filter',
            duration='Monthly',
            duration_days=30,
        )
        user = User.objects.create_user(
            username='anas',
            email='anas@example.com',
            password='testpass123',
            role='client',
            phone='919048253862',
        )
        assignment = ClientProduct.objects.create(client=user, product=product)
        notification = Notification.objects.create(
            user=user,
            title='Spare Replacement Reminder',
            message='Sediment Filter for LX2 Water Purifier - Apr 29, 2026 (due today)',
            notification_type='spare_change',
            dedupe_key=(
                f'manual_spare_reminder:batch123:{user.id}:'
                f'{assignment.id}:{spare.id}:2026-04-29'
            ),
        )
        WhatsAppTemplate.objects.create(
            name='spare_expiry_alert',
            language='en_US',
            raw_payload={
                'components': [
                    {
                        'type': 'BODY',
                        'text': 'Hello {{1}}, {{2}} for {{3}} is due in {{4}} day(s) on {{5}}',
                    }
                ]
            },
        )

        payload = build_spare_whatsapp_payload(
            notification=notification,
            config={
                'template_name': 'spare_expiry_alert',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )

        values = [
            item['text']
            for item in payload['template']['components'][0]['parameters']
        ]
        self.assertEqual(values[0], 'anas')
        self.assertEqual(values[1], 'Sediment Filter')
        self.assertEqual(values[2], 'LX2 Water Purifier')
        self.assertTrue(values[3].lstrip('-').isdigit())
        self.assertTrue(values[4])

    @override_settings(PUBLIC_BASE_URL='https://pureh2o.test')
    def test_product_assignment_template_uses_product_and_dashboard_link_variables(self):
        product = Product.objects.create(
            name='RO Purifier',
            description='Template variable purifier',
            image=SimpleUploadedFile('tpl-product.jpg', b'image', content_type='image/jpeg'),
        )
        spare = Spare.objects.create(
            product=product,
            name='Carbon Filter',
            duration='Monthly',
            duration_days=30,
        )
        user = User.objects.create_user(
            username='anas',
            email='anas@example.com',
            password='testpass123',
            role='client',
            phone='919048253862',
        )
        assignment = ClientProduct.objects.create(client=user, product=product)
        ClientProduct.objects.filter(id=assignment.id).update(
            assigned_date=timezone.make_aware(datetime(2026, 4, 27, 12, 0, 0))
        )
        assignment.refresh_from_db()
        WhatsAppTemplate.objects.create(
            name='product_assigned_alert',
            language='en_US',
            raw_payload={
                'components': [
                    {
                        'type': 'BODY',
                        'text': 'Hello {{1}}, product {{2}}, dashboard {{3}}',
                    }
                ]
            },
        )
        notification = build_assignment_whatsapp_notification(assignment)
        notification.save()

        payload = build_spare_whatsapp_payload(
            notification=notification,
            config={
                'template_name': 'product_assigned_alert',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )

        values = [
            item['text']
            for item in payload['template']['components'][0]['parameters']
        ]
        self.assertEqual(
            values,
            ['anas', 'RO Purifier', 'https://pureh2o.test/app/client-dashboard/'],
        )

    def test_replacement_and_reminder_templates_use_numbered_variables(self):
        product = Product.objects.create(
            name='RO Purifier',
            description='Template variable purifier',
            image=SimpleUploadedFile('tpl-replace.jpg', b'image', content_type='image/jpeg'),
        )
        spare = Spare.objects.create(
            product=product,
            name='Carbon Filter',
            duration='Monthly',
            duration_days=30,
        )
        user = User.objects.create_user(
            username='anas2',
            email='anas2@example.com',
            password='testpass123',
            role='client',
            phone='919048253862',
        )
        assignment = ClientProduct.objects.create(client=user, product=product)
        ClientProduct.objects.filter(id=assignment.id).update(
            assigned_date=timezone.make_aware(datetime(2026, 4, 27, 12, 0, 0))
        )
        assignment.refresh_from_db()
        WhatsAppTemplate.objects.create(
            name='spare_replaced_alert',
            language='en_US',
            raw_payload={
                'components': [
                    {
                        'type': 'BODY',
                        'text': 'Spare {{1}}, product {{2}}, due {{3}}',
                    }
                ]
            },
        )
        WhatsAppTemplate.objects.create(
            name='spare_expiry_alert',
            language='en_US',
            raw_payload={
                'components': [
                    {
                        'type': 'BODY',
                        'text': 'Spare {{1}}, product {{2}}, days {{3}}, due {{4}}',
                    }
                ]
            },
        )
        replacement_notification = create_replacement_whatsapp_notification(
            client_product=assignment,
            spare=spare,
            next_due_date=timezone.datetime(2026, 5, 27).date(),
        )
        reminder_notification = Notification.objects.create(
            user=user,
            title='Spare Replacement Due Soon',
            message='Carbon Filter for RO Purifier is due in 3 day(s).',
            notification_type='spare_change',
            dedupe_key='spare:%s:%s:2026-05-27:due_soon:pending' % (
                assignment.id,
                spare.id,
            ),
        )

        replacement_payload = build_spare_whatsapp_payload(
            notification=replacement_notification,
            config={
                'template_name': 'spare_replaced_alert',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )
        reminder_payload = build_spare_whatsapp_payload(
            notification=reminder_notification,
            config={
                'template_name': 'spare_expiry_alert',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )

        replacement_values = [
            item['text']
            for item in replacement_payload['template']['components'][0]['parameters']
        ]
        reminder_values = [
            item['text']
            for item in reminder_payload['template']['components'][0]['parameters']
        ]
        expected_days_left = str(
            (timezone.datetime(2026, 5, 27).date() - timezone.now().date()).days
        )
        self.assertEqual(replacement_values, ['Carbon Filter', 'RO Purifier', 'May 27, 2026'])
        self.assertEqual(
            reminder_values,
            ['Carbon Filter', 'RO Purifier', expected_days_left, 'May 27, 2026'],
        )

    @override_settings(PUBLIC_BASE_URL='https://pureh2o.test')
    def test_custom_assignment_template_uses_clean_assignment_variables(self):
        product = Product.objects.create(
            name='LX3 Water Purifier',
            description='Template variable purifier',
            image=SimpleUploadedFile('custom-assignment.jpg', b'image', content_type='image/jpeg'),
        )
        spare = Spare.objects.create(
            product=product,
            name='Sediment Filter',
            duration='Monthly',
            duration_days=30,
        )
        user = User.objects.create_user(
            username='anas',
            email='custom-assignment@example.com',
            password='testpass123',
            role='client',
            phone='919048253862',
        )
        assignment = ClientProduct.objects.create(client=user, product=product)
        ClientProduct.objects.filter(id=assignment.id).update(
            assigned_date=timezone.make_aware(datetime(2026, 9, 25, 12, 0, 0))
        )
        assignment.refresh_from_db()
        WhatsAppTemplate.objects.create(
            name='my_custom_assignment_template',
            language='en_US',
            raw_payload={
                'components': [
                    {
                        'type': 'BODY',
                        'text': 'Hello {{1}}, {{2}} assigned. Dashboard: {{3}}',
                    }
                ]
            },
        )
        notification = build_assignment_whatsapp_notification(assignment)
        notification.save()

        payload = build_spare_whatsapp_payload(
            notification=notification,
            config={
                'template_name': 'my_custom_assignment_template',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )

        values = [
            item['text']
            for item in payload['template']['components'][0]['parameters']
        ]
        self.assertEqual(
            values,
            ['anas', 'LX3 Water Purifier', 'https://pureh2o.test/app/client-dashboard/'],
        )
        self.assertNotIn('PH2O-', values)
        self.assertNotIn('Product Assigned', values)
        self.assertNotIn('Sediment Filter', values)
        self.assertNotIn('Oct 25, 2026', values)
        self.assertTrue(all('Hello anas' not in value for value in values))

    def test_custom_replacement_template_uses_clean_replacement_variables(self):
        product = Product.objects.create(
            name='LX2 Water Purifier',
            description='Template variable purifier',
            image=SimpleUploadedFile('custom-replacement.jpg', b'image', content_type='image/jpeg'),
        )
        spare = Spare.objects.create(
            product=product,
            name='Test Filter',
            duration='Monthly',
            duration_days=30,
        )
        user = User.objects.create_user(
            username='anas',
            email='custom-replacement@example.com',
            password='testpass123',
            role='client',
            phone='919048253862',
        )
        assignment = ClientProduct.objects.create(client=user, product=product)
        ClientProduct.objects.filter(id=assignment.id).update(
            assigned_date=timezone.make_aware(datetime(2026, 3, 30, 12, 0, 0))
        )
        assignment.refresh_from_db()
        WhatsAppTemplate.objects.create(
            name='my_custom_replacement_template',
            language='en_US',
            raw_payload={
                'components': [
                    {
                        'type': 'BODY',
                        'text': 'Hello {{1}}, {{2}} for {{3}} replaced. Due {{4}}',
                    }
                ]
            },
        )
        notification = create_replacement_whatsapp_notification(
            client_product=assignment,
            spare=spare,
            next_due_date=timezone.datetime(2026, 4, 29).date(),
            note='Technician/Company: 1',
        )

        payload = build_spare_whatsapp_payload(
            notification=notification,
            config={
                'template_name': 'my_custom_replacement_template',
                'template_language': 'en_US',
            },
            recipient_phone='919048253862',
        )

        values = [
            item['text']
            for item in payload['template']['components'][0]['parameters']
        ]
        self.assertEqual(
            values,
            ['anas', 'Test Filter', 'LX2 Water Purifier', 'Apr 29, 2026'],
        )
        self.assertNotIn('PH2O-', values)
        self.assertNotIn('Spare Replacement Completed', values)
        self.assertTrue(all('Hello anas' not in value for value in values))

    @override_settings(
        WHATSAPP_CLOUD_API_VERSION='v25.0',
        WHATSAPP_PHONE_NUMBER_ID='1137540786102208',
        WHATSAPP_ACCESS_TOKEN='meta-token',
    )
    @patch('notifications.whatsapp.requests.post')
    def test_send_test_message_defaults_to_meta_hello_world_template(self, mock_post):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {'messages': [{'id': 'wamid.test'}]}
        mock_post.return_value = mock_response

        result = send_test_whatsapp_message(
            recipient_phone='919048253862',
            message_target='reminder',
            message_text='Pure H2O test message.',
        )

        self.assertTrue(result['sent'])
        self.assertEqual(result['template_name'], 'hello_world')
        self.assertEqual(result['template_language'], 'en_US')
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        self.assertEqual(
            args[0],
            'https://graph.facebook.com/v25.0/1137540786102208/messages',
        )
        self.assertEqual(
            kwargs['json']['template'],
            {
                'name': 'hello_world',
                'language': {'code': 'en_US'},
            },
        )
