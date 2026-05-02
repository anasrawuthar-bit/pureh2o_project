import re

import requests
from django.conf import settings

from .models import WhatsAppTemplate
from .whatsapp import (
    _extract_whatsapp_error_message,
    get_whatsapp_admin_config,
)


class WhatsAppAdminError(Exception):
    pass


def _build_graph_url(config, path):
    return f"{config['api_base_url']}/{config['api_version']}{path}"


def _graph_request(method, path, config, params=None, payload=None):
    if not config.get('access_token'):
        raise WhatsAppAdminError('WhatsApp access token is not configured.')

    response = None
    try:
        response = requests.request(
            method=method,
            url=_build_graph_url(config, path),
            headers={
                'Authorization': f"Bearer {config['access_token']}",
                'Content-Type': 'application/json',
            },
            params=params,
            json=payload,
            timeout=settings.WHATSAPP_REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise WhatsAppAdminError(str(exc)) from exc

    try:
        response_payload = response.json()
    except ValueError:
        response_payload = {}

    if not response.ok:
        raise WhatsAppAdminError(_extract_whatsapp_error_message(response_payload))

    return response_payload


def _is_nonexisting_field_error(error, field_name):
    message = str(error).lower()
    return 'nonexisting field' in message and field_name.lower() in message


def _discover_waba_id_from_phone_number(config):
    phone_number_id = (config.get('phone_number_id') or '').strip()
    if not phone_number_id:
        return ''
    try:
        payload = _graph_request(
            'GET',
            f'/{phone_number_id}',
            config,
            params={'fields': 'id,whatsapp_business_account'},
        )
    except WhatsAppAdminError:
        return ''

    waba = payload.get('whatsapp_business_account') or {}
    if isinstance(waba, dict):
        return str(waba.get('id') or '').strip()
    return ''


def _template_owner_id(config):
    return (config.get('business_account_id') or '').strip()


def _request_waba_edge(config, edge, params=None, payload=None, method='GET'):
    owner_id = _template_owner_id(config)
    try:
        return _graph_request(
            method,
            f'/{owner_id}/{edge}',
            config,
            params=params,
            payload=payload,
        )
    except WhatsAppAdminError as exc:
        if not _is_nonexisting_field_error(exc, edge):
            raise
        discovered_waba_id = _discover_waba_id_from_phone_number(config)
        if discovered_waba_id and discovered_waba_id != owner_id:
            return _graph_request(
                method,
                f'/{discovered_waba_id}/{edge}',
                config,
                params=params,
                payload=payload,
            )
        raise WhatsAppAdminError(
            'Meta says this ID does not support WhatsApp template management. '
            'Use the WhatsApp Business Account ID (WABA ID), not the Phone Number ID '
            'or Business Portfolio ID.'
        ) from exc


def normalize_meta_template_name(raw_name):
    normalized = re.sub(r'[^a-z0-9_]+', '_', (raw_name or '').strip().lower())
    normalized = re.sub(r'_+', '_', normalized).strip('_')
    if not normalized:
        normalized = 'spare_expiry_alert'
    if normalized[0].isdigit():
        normalized = f'tpl_{normalized}'
    return normalized[:120]


def build_default_spare_template_components(example_text=None):
    sample_text = (
        (example_text or '').strip()
        or 'Hello Customer, your purifier spare is due soon. Please contact support.'
    )
    return [
        {
            'type': 'BODY',
            'text': '{{1}}',
            'example': {
                'body_text': [[sample_text]],
            },
        }
    ]


def upsert_whatsapp_template(template_payload):
    name = (template_payload.get('name') or '').strip()
    language = (template_payload.get('language') or '').strip()
    if not (name and language):
        raise WhatsAppAdminError('Template payload is missing name or language.')

    quality_score = ''
    quality_data = template_payload.get('quality_score')
    if isinstance(quality_data, dict):
        quality_score = (quality_data.get('score') or '').strip()
    elif isinstance(quality_data, str):
        quality_score = quality_data.strip()

    template, _ = WhatsAppTemplate.objects.update_or_create(
        name=name,
        language=language,
        defaults={
            'category': (template_payload.get('category') or '').strip(),
            'status': (template_payload.get('status') or '').strip(),
            'external_template_id': (str(template_payload.get('id') or '')).strip(),
            'quality_score': quality_score,
            'raw_payload': template_payload,
        },
    )
    return template


def test_whatsapp_connection():
    config = get_whatsapp_admin_config()
    if not config['is_ready_for_connection_test']:
        raise WhatsAppAdminError(
            'WhatsApp Business Account ID, Phone Number ID, and access token are required.'
        )

    account_payload = _graph_request(
        'GET',
        f"/{config['business_account_id']}",
        config,
        params={
            'fields': 'id',
        },
    )
    templates_payload = _request_waba_edge(
        config,
        'message_templates',
        params={'limit': 5},
    )
    phone_numbers_payload = _request_waba_edge(
        config,
        'phone_numbers',
        params={'limit': 50},
    )

    phone_numbers = phone_numbers_payload.get('data') or []
    linked_phone = None
    for item in phone_numbers:
        if str(item.get('id') or '').strip() == config['phone_number_id']:
            linked_phone = item
            break

    return {
        'account': account_payload,
        'template_count_preview': len(templates_payload.get('data') or []),
        'phone_numbers_count': len(phone_numbers),
        'linked_phone_found': linked_phone is not None,
        'linked_phone': linked_phone or {},
    }


def create_spare_template(template_name, language='en_US', example_text=None):
    config = get_whatsapp_admin_config()
    if not config['business_account_id'] or not config['access_token']:
        raise WhatsAppAdminError(
            'WhatsApp Business Account ID and access token are required to create templates.'
        )

    normalized_name = normalize_meta_template_name(template_name)
    payload = {
        'name': normalized_name,
        'language': (language or 'en_US').strip(),
        'category': 'UTILITY',
        'allow_category_change': True,
        'components': build_default_spare_template_components(example_text=example_text),
    }
    response_payload = _request_waba_edge(
        config,
        'message_templates',
        method='POST',
        payload=payload,
    )
    response_payload.setdefault('name', payload['name'])
    response_payload.setdefault('language', payload['language'])
    response_payload.setdefault('category', payload['category'])
    template = upsert_whatsapp_template(response_payload)
    return {
        'template': template,
        'response': response_payload,
    }


def import_whatsapp_templates():
    config = get_whatsapp_admin_config()
    if not config['business_account_id'] or not config['access_token']:
        raise WhatsAppAdminError(
            'WhatsApp Business Account ID and access token are required to import templates.'
        )

    imported = 0
    after_cursor = ''
    seen = 0

    while True:
        params = {'limit': 100}
        if after_cursor:
            params['after'] = after_cursor

        payload = _request_waba_edge(
            config,
            'message_templates',
            params=params,
        )
        items = payload.get('data') or []
        for item in items:
            upsert_whatsapp_template(item)
            imported += 1
        seen += len(items)

        after_cursor = (
            ((payload.get('paging') or {}).get('cursors') or {}).get('after') or ''
        ).strip()
        if not after_cursor or not items:
            break

    return {
        'imported': imported,
        'seen': seen,
    }
