from django.conf import settings
from django.test import Client as DjangoClient
from django.test import RequestFactory
from django.test import TestCase
from django.test import override_settings

from accounts import error_views
from pureh2o_project import urls


class ErrorPageTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @override_settings(DEBUG=True, ALLOWED_HOSTS=['pureh20.in'], CSRF_TRUSTED_ORIGINS=['https://pureh20.in'])
    def test_login_csrf_origin_and_error_responses(self):
        host = 'pureh20.in'
        client = DjangoClient(enforce_csrf_checks=True, HTTP_HOST=host)
        client.get('/login/')
        data = {'csrfmiddlewaretoken': client.cookies[settings.CSRF_COOKIE_NAME].value}

        trusted = client.post('/login/', data, HTTP_ORIGIN=f'https://{host}')
        self.assertEqual(trusted.status_code, 200)

        blocked = client.post('/login/?next=/dashboard/', data, HTTP_ORIGIN='https://other.example')
        self.assertContains(blocked, 'Please reopen the form', status_code=403)
        self.assertNotContains(blocked, 'Origin checking failed', status_code=403)

        api = client.post('/login/', data, HTTP_ORIGIN='https://other.example', HTTP_ACCEPT='application/json')
        self.assertEqual(api.status_code, 403)
        self.assertEqual(api.json()['error'], 'csrf_failed')

    def test_error_handlers_are_registered(self):
        self.assertEqual(urls.handler400, 'accounts.error_views.bad_request')
        self.assertEqual(urls.handler403, 'accounts.error_views.permission_denied')
        self.assertEqual(urls.handler404, 'accounts.error_views.page_not_found')
        self.assertEqual(urls.handler500, 'accounts.error_views.server_error')

    @override_settings(DEBUG=False, ALLOWED_HOSTS=['testserver'])
    def test_404_uses_custom_error_page(self):
        response = DjangoClient().get('/missing-page-for-test/')

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Page Not Found', status_code=404)
        self.assertContains(response, 'Requested path: /missing-page-for-test/', status_code=404)

    def test_400_error_page_renders(self):
        request = self.factory.get('/bad-request/')
        response = error_views.bad_request(request, Exception('bad request'))

        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'Bad Request', status_code=400)

    def test_403_error_page_renders(self):
        request = self.factory.get('/denied/')
        response = error_views.permission_denied(request, Exception('denied'))

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'Access Denied', status_code=403)

    def test_500_error_page_renders(self):
        request = self.factory.get('/server-error/')
        response = error_views.server_error(request)

        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'Server Error', status_code=500)
