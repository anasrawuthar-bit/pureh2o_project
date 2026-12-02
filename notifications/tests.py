from datetime import timedelta
from unittest.mock import Mock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import SupportSettings, User
from products.models import ClientProduct, ClientSpareSchedule, Product, Spare

from .models import DeviceToken, Notification, PushDelivery, WhatsAppMessageDelivery
from .push import deliver_pending_push_notifications, prepare_notification_push_delivery
from .services import sync_spare_notifications_for_user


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
        self.admin_user = User.objects.create_user(
            username='push_delivery_admin',
            email='push_delivery_admin@example.com',
            password='testpass123',
            role='admin',
            phone='5551004000',
            address='Admin street',
        )
        self.device = DeviceToken.objects.create(
            user=self.client_user,
            token='fcm-token-' + ('c' * 40),
            platform=DeviceToken.PLATFORM_ANDROID,
        )
        self.admin_device = DeviceToken.objects.create(
            user=self.admin_user,
            token='fcm-token-' + ('d' * 40),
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

    def test_notification_create_prepares_push_delivery_for_admin_device(self):
        notification = Notification.objects.create(
            user=self.admin_user,
            title='Client Request',
            message='Client marked a spare as replaced.',
            notification_type='spare_change',
            redirect_url='/app/admin-dashboard/',
        )

        delivery = PushDelivery.objects.get(
            notification=notification,
            device=self.admin_device,
        )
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


    @patch('notifications.push._get_firebase_messaging')
    @patch('notifications.signals.send_push_for_notification')
    def test_maintenance_command_retries_failed_push_without_new_reminders(self, mock_signal, mock_messaging):
        mock_messaging.return_value.send.return_value = 'projects/pureh2o/messages/retry'
        notification = Notification.objects.create(
            user=self.client_user,
            title='Filter reminder',
            message='Replace your filter.',
            notification_type='spare_change',
        )
        delivery = PushDelivery.objects.create(
            notification=notification, device=self.device, status=PushDelivery.STATUS_FAILED,
        )

        call_command('check_maintenance')

        delivery.refresh_from_db()
        self.assertEqual(delivery.status, PushDelivery.STATUS_SENT)
        mock_messaging.return_value.send.assert_called_once()


class WhatsAppReminderDeliveryTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user(
            username='whatsapp_reminder_client',
            email='whatsapp_reminder_client@example.com',
            password='testpass123',
            role='client',
            phone='+919876543210',
            address='Client street',
            spare_alert_lead_days=30,
        )
        SupportSettings.objects.create(
            id=1,
            company_name='Pure H2O',
            support_phone='+919000000000',
            whatsapp_messages_enabled=True,
            whatsapp_spare_reminder_messages_enabled=True,
            whatsapp_reminder_lead_days=3,
        )
        image = SimpleUploadedFile(
            'reminder-product.jpg',
            b'reminder-product-image',
            content_type='image/jpeg',
        )
        self.product = Product.objects.create(
            name='Reminder Purifier',
            description='Reminder test purifier',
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
        ClientSpareSchedule.objects.create(
            client_product=self.assignment,
            spare=self.spare,
            next_due_date=timezone.now().date() + timedelta(days=3),
        )

    def _bridge_response(self, payload):
        response = Mock()
        response.ok = True
        response.json.return_value = payload
        response.text = ''
        return response

    @override_settings(WHATSAPP_BRIDGE_URL='http://bridge.test')
    @patch('accounts.whatsapp_bridge.requests.request')
    def test_sync_sends_whatsapp_reminder_once_per_due_date(self, mock_request):
        mock_request.return_value = self._bridge_response({'messageId': 'wa-message-1'})

        sync_spare_notifications_for_user(self.client_user)
        sync_spare_notifications_for_user(self.client_user)

        mock_request.assert_called_once()
        self.assertEqual(mock_request.call_args.args[0], 'POST')
        self.assertEqual(
            mock_request.call_args.args[1],
            'http://bridge.test/api/messages/send',
        )
        delivery = WhatsAppMessageDelivery.objects.get(
            message_type=WhatsAppMessageDelivery.TYPE_REMINDER,
        )
        self.assertEqual(delivery.status, WhatsAppMessageDelivery.STATUS_SENT)
        self.assertEqual(delivery.bridge_message_id, 'wa-message-1')
        self.assertIn('due in 3 day(s)', delivery.message_text)

    @override_settings(WHATSAPP_BRIDGE_URL='http://bridge.test')
    @patch('accounts.whatsapp_bridge.requests.request')
    def test_sync_respects_whatsapp_reminder_lead_days(self, mock_request):
        ClientSpareSchedule.objects.filter(
            client_product=self.assignment,
            spare=self.spare,
        ).update(next_due_date=timezone.now().date() + timedelta(days=4))

        sync_spare_notifications_for_user(self.client_user)

        mock_request.assert_not_called()
        self.assertFalse(WhatsAppMessageDelivery.objects.exists())
