import time

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse


class NoCacheForAuthenticatedPagesMiddleware:
    """
    Adds Cache-Control: no-store headers to all responses for authenticated
    users.  This prevents the browser from caching protected pages, so that
    pressing the back button after logout shows the login page instead of a
    stale cached version of an authenticated page.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.user.is_authenticated:
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'
        return response


class LoginRateLimitMiddleware:
    """
    Basic brute-force protection for login endpoints.
    Rate-limits failed POST attempts by client IP.
    """

    WEB_LOGIN_PATH = '/login/'
    ADMIN_LOGIN_PATH = '/admin-login/'
    API_LOGIN_PATH = '/api/auth/login/'

    def __init__(self, get_response):
        self.get_response = get_response
        self.enabled = bool(getattr(settings, 'LOGIN_RATE_LIMIT_ENABLED', False))
        self.max_attempts = max(1, int(getattr(settings, 'LOGIN_RATE_LIMIT_ATTEMPTS', 8)))
        self.window_seconds = max(
            30,
            int(getattr(settings, 'LOGIN_RATE_LIMIT_WINDOW_SECONDS', 300)),
        )
        self.lockout_seconds = max(
            30,
            int(getattr(settings, 'LOGIN_RATE_LIMIT_LOCKOUT_SECONDS', 900)),
        )

    def __call__(self, request):
        if not self.enabled or not self._is_login_post(request):
            return self.get_response(request)

        client_ip = self._get_client_ip(request)
        path = request.path
        lock_until = self._get_lock_until(client_ip, path)
        if lock_until and lock_until > time.time():
            return self._locked_response(path, int(lock_until - time.time()))

        response = self.get_response(request)

        if self._is_login_success(path, response):
            self._clear_attempts(client_ip, path)
            return response

        if self._should_count_failure(path, response):
            self._record_failure(client_ip, path)

        return response

    def _is_login_post(self, request):
        return request.method == 'POST' and request.path in {
            self.WEB_LOGIN_PATH,
            self.ADMIN_LOGIN_PATH,
            self.API_LOGIN_PATH,
        }

    def _get_client_ip(self, request):
        if getattr(settings, 'USE_X_FORWARDED_HOST', False) or hasattr(settings, 'SECURE_PROXY_SSL_HEADER'):
            forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
            if forwarded_for:
                # Use the last IP added by a trusted proxy, not the first (spoofable)
                parts = [p.strip() for p in forwarded_for.split(',') if p.strip()]
                if parts:
                    return parts[-1]
        return request.META.get('REMOTE_ADDR', 'unknown')

    def _cache_key(self, prefix, client_ip, path):
        return f'loginrl:{prefix}:{path}:{client_ip}'

    def _fail_key(self, client_ip, path):
        return self._cache_key('fail', client_ip, path)

    def _lock_key(self, client_ip, path):
        return self._cache_key('lock', client_ip, path)

    def _get_lock_until(self, client_ip, path):
        return cache.get(self._lock_key(client_ip, path))

    def _clear_attempts(self, client_ip, path):
        cache.delete(self._fail_key(client_ip, path))
        cache.delete(self._lock_key(client_ip, path))

    def _record_failure(self, client_ip, path):
        fail_key = self._fail_key(client_ip, path)
        lock_key = self._lock_key(client_ip, path)

        current = cache.get(fail_key, 0)
        attempts = int(current) + 1
        cache.set(fail_key, attempts, timeout=self.window_seconds)

        if attempts >= self.max_attempts:
            lock_until = time.time() + self.lockout_seconds
            cache.set(lock_key, lock_until, timeout=self.lockout_seconds)
            cache.delete(fail_key)

    def _is_login_success(self, path, response):
        if path == self.API_LOGIN_PATH:
            return response.status_code == 200
        if path == self.WEB_LOGIN_PATH:
            return 300 <= response.status_code < 400
        return False

    def _should_count_failure(self, path, response):
        if path == self.API_LOGIN_PATH:
            return response.status_code in {400, 401, 403}
        if path == self.WEB_LOGIN_PATH:
            return response.status_code in {200, 400, 403}
        return False

    def _locked_response(self, path, seconds_remaining):
        detail = (
            'Too many login attempts. '
            f'Try again in about {max(1, seconds_remaining)} seconds.'
        )
        if path == self.API_LOGIN_PATH:
            return JsonResponse({'detail': detail}, status=429)
        return HttpResponse(detail, status=429)
