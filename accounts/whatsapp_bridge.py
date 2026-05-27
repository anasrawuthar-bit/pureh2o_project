import os
import socket
import subprocess
import time
from pathlib import Path
from threading import Lock
from urllib.parse import urlparse

import requests
from django.conf import settings


class WhatsAppBridgeError(Exception):
    pass


_bridge_start_lock = Lock()
_bridge_process = None
_bridge_log_handle = None


def get_bridge_base_url():
    return (
        getattr(settings, 'WHATSAPP_BRIDGE_URL', 'http://127.0.0.1:3001')
        or 'http://127.0.0.1:3001'
    ).rstrip('/')


def _is_local_bridge_url(base_url):
    parsed_url = urlparse(base_url)
    hostname = (parsed_url.hostname or '').lower()
    return parsed_url.scheme in {'http', 'https'} and hostname in {
        '127.0.0.1',
        'localhost',
        '::1',
    }


def _bridge_auto_start_enabled():
    return bool(
        getattr(settings, 'WHATSAPP_BRIDGE_AUTO_START', False)
        and _is_local_bridge_url(get_bridge_base_url())
    )


def _bridge_dir():
    configured_dir = getattr(settings, 'WHATSAPP_BRIDGE_DIR', None)
    if configured_dir:
        return Path(configured_dir)
    return Path(settings.BASE_DIR) / 'whatsapp_bridge'


def _bridge_port():
    parsed_url = urlparse(get_bridge_base_url())
    return parsed_url.port or 3001


def _bridge_health_responds():
    try:
        response = requests.get(
            f'{get_bridge_base_url()}/api/health',
            timeout=min(getattr(settings, 'WHATSAPP_BRIDGE_REQUEST_TIMEOUT', 4), 2),
        )
        return response.ok
    except requests.RequestException:
        return False


def _bridge_port_is_open():
    parsed_url = urlparse(get_bridge_base_url())
    host = parsed_url.hostname or '127.0.0.1'
    try:
        with socket.create_connection((host, _bridge_port()), timeout=1):
            return True
    except OSError:
        return False


def _start_bridge_process():
    global _bridge_log_handle
    global _bridge_process

    if not _bridge_auto_start_enabled():
        return False

    with _bridge_start_lock:
        if _bridge_process is not None and _bridge_process.poll() is None:
            return True

        bridge_dir = _bridge_dir()
        server_script = bridge_dir / 'server.js'
        if not server_script.exists():
            raise WhatsAppBridgeError(
                f'WhatsApp bridge server.js was not found at {server_script}.'
            )

        log_dir = bridge_dir / 'logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        if _bridge_log_handle is None or _bridge_log_handle.closed:
            _bridge_log_handle = open(log_dir / 'bridge.log', 'ab')

        env = os.environ.copy()
        env.setdefault('WA_BRIDGE_PORT', str(_bridge_port()))
        env.setdefault(
            'WA_HEADLESS',
            'true' if getattr(settings, 'WHATSAPP_BRIDGE_HEADLESS', True) else 'false',
        )

        creationflags = 0
        if os.name == 'nt':
            creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

        try:
            _bridge_process = subprocess.Popen(
                ['node', 'server.js'],
                cwd=str(bridge_dir),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=_bridge_log_handle,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise WhatsAppBridgeError(
                'Could not start the WhatsApp bridge. Make sure Node.js is installed '
                'and whatsapp_bridge dependencies are installed with npm install.'
            ) from exc

    return True


def ensure_bridge_running():
    if _bridge_health_responds():
        return True
    if _bridge_port_is_open():
        return False
    if not _start_bridge_process():
        return False

    for _attempt in range(12):
        if _bridge_health_responds():
            return True
        time.sleep(1)
    return False


def _request(method, path, payload=None, *, retry_autostart=True):
    base_url = get_bridge_base_url()
    timeout = getattr(settings, 'WHATSAPP_BRIDGE_REQUEST_TIMEOUT', 4)
    url = f'{base_url}/{path.lstrip("/")}'

    try:
        response = requests.request(
            method,
            url,
            json=payload,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        if retry_autostart and ensure_bridge_running():
            return _request(method, path, payload, retry_autostart=False)
        raise WhatsAppBridgeError(
            f'WhatsApp bridge is not reachable at {base_url}. '
            'Start it with "cd whatsapp_bridge" then "npm start". '
            f'Details: {exc}'
        ) from exc

    try:
        response_payload = response.json()
    except ValueError:
        response_payload = {}

    if not response.ok:
        message = ''
        if isinstance(response_payload, dict):
            message = (
                response_payload.get('message')
                or response_payload.get('lastError')
                or response_payload.get('detail')
                or ''
            )
        if not message:
            message = response.text[:300] or f'Bridge returned HTTP {response.status_code}.'
        raise WhatsAppBridgeError(message)

    if not isinstance(response_payload, dict):
        return {}
    response_payload.setdefault('ok', True)
    response_payload['bridgeUrl'] = base_url
    return response_payload


def _offline_status(error):
    return {
        'ok': False,
        'bridgeUrl': get_bridge_base_url(),
        'clientId': '',
        'mode': 'whatsapp-web.js',
        'connected': False,
        'initialized': False,
        'initializing': False,
        'status': 'offline',
        'qrAvailable': False,
        'qrDataUrl': '',
        'linkCode': '',
        'lastError': str(error),
    }


def get_session_status():
    try:
        return _request('GET', '/api/session/status')
    except WhatsAppBridgeError as exc:
        return _offline_status(exc)


def restart_session():
    return _request('POST', '/api/session/restart')


def logout_session():
    return _request('POST', '/api/session/logout')


def send_text_message(to, message):
    return _request(
        'POST',
        '/api/messages/send',
        {
            'to': to,
            'message': message,
        },
    )
