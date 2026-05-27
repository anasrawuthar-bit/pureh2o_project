import logging

from django.conf import settings
from django.db import OperationalError, ProgrammingError

from .models import (
    DEFAULT_WHATSAPP_ASSIGNMENT_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS,
    DEFAULT_WHATSAPP_REMINDER_MESSAGE_TEMPLATE,
    DEFAULT_WHATSAPP_REPLACEMENT_MESSAGE_TEMPLATE,
    SupportSettings,
)

logger = logging.getLogger(__name__)

WHATSAPP_MESSAGE_TEMPLATE_FIELDS = {
    'assignment': (
        'whatsapp_assignment_message_template',
        DEFAULT_WHATSAPP_ASSIGNMENT_MESSAGE_TEMPLATE,
    ),
    'reminder': (
        'whatsapp_reminder_message_template',
        DEFAULT_WHATSAPP_REMINDER_MESSAGE_TEMPLATE,
    ),
    'replacement': (
        'whatsapp_replacement_message_template',
        DEFAULT_WHATSAPP_REPLACEMENT_MESSAGE_TEMPLATE,
    ),
}
WHATSAPP_MESSAGE_ENABLED_FIELDS = {
    'assignment': 'whatsapp_assignment_messages_enabled',
    'reminder': 'whatsapp_spare_reminder_messages_enabled',
    'replacement': 'whatsapp_replacement_messages_enabled',
}
WHATSAPP_MESSAGE_PLACEHOLDERS = {
    'assignment': (
        '{client_name}',
        '{company_name}',
        '{product_name}',
        '{web_login_url}',
        '{android_app_url}',
        '{client_dashboard_url}',
        '{support_phone}',
    ),
    'reminder': (
        '{client_name}',
        '{company_name}',
        '{spare_name}',
        '{product_name}',
        '{reminder_status}',
        '{due_date}',
        '{support_phone}',
    ),
    'replacement': (
        '{client_name}',
        '{company_name}',
        '{spare_name}',
        '{product_name}',
        '{replacement_date}',
        '{next_due_date}',
        '{support_phone}',
    ),
}


class _SafeTemplateValues(dict):
    def __missing__(self, key):
        return '{' + key + '}'


def _get_support_settings():
    try:
        return SupportSettings.objects.order_by('id').first()
    except (OperationalError, ProgrammingError):
        return None


def get_whatsapp_message_template(message_type):
    field_name, default_template = WHATSAPP_MESSAGE_TEMPLATE_FIELDS[message_type]
    support_settings = _get_support_settings()
    if support_settings is None:
        return default_template

    return (
        (getattr(support_settings, field_name, '') or '').strip()
        or default_template
    )


def get_whatsapp_reminder_message_template():
    return get_whatsapp_message_template('reminder')


def is_whatsapp_message_enabled(message_type):
    if message_type not in WHATSAPP_MESSAGE_ENABLED_FIELDS:
        return False

    support_settings = _get_support_settings()
    if support_settings is None:
        if getattr(settings, 'RUNNING_TESTS', False):
            return False
        return True

    if not getattr(support_settings, 'whatsapp_messages_enabled', False):
        return False

    enabled_field = WHATSAPP_MESSAGE_ENABLED_FIELDS[message_type]
    return bool(getattr(support_settings, enabled_field, False))


def get_whatsapp_reminder_lead_days():
    support_settings = _get_support_settings()
    if support_settings is None:
        return DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS

    try:
        lead_days = int(getattr(support_settings, 'whatsapp_reminder_lead_days', 0))
    except (TypeError, ValueError):
        return DEFAULT_WHATSAPP_REMINDER_LEAD_DAYS

    return max(0, min(365, lead_days))


def _render_message(message_type, values):
    template = get_whatsapp_message_template(message_type)
    _, default_template = WHATSAPP_MESSAGE_TEMPLATE_FIELDS[message_type]
    safe_values = _SafeTemplateValues(
        {
            key: str(value or '').strip()
            for key, value in values.items()
        }
    )
    try:
        return template.format_map(safe_values).strip()
    except (KeyError, ValueError):
        return default_template.format_map(safe_values).strip()


def render_whatsapp_assignment_message(
    *,
    client_name,
    company_name,
    product_name,
    web_login_url='',
    android_app_url='',
    client_dashboard_url='',
    support_phone='',
):
    return _render_message(
        'assignment',
        {
            'client_name': client_name or 'Customer',
            'company_name': company_name or 'Pure H2O',
            'product_name': product_name or 'Product',
            'web_login_url': web_login_url,
            'android_app_url': android_app_url,
            'client_dashboard_url': client_dashboard_url,
            'support_phone': support_phone,
        },
    )


def render_whatsapp_reminder_message(
    *,
    client_name,
    company_name,
    spare_name,
    product_name,
    reminder_status,
    due_date='',
    support_phone='',
):
    return _render_message(
        'reminder',
        {
            'client_name': client_name or 'Customer',
            'company_name': company_name or 'Pure H2O',
            'spare_name': spare_name or 'Spare',
            'product_name': product_name or 'Product',
            'reminder_status': reminder_status,
            'due_date': due_date,
            'support_phone': support_phone,
        },
    )


def render_whatsapp_replacement_message(
    *,
    client_name,
    company_name,
    spare_name,
    product_name,
    replacement_date='',
    next_due_date='',
    support_phone='',
):
    return _render_message(
        'replacement',
        {
            'client_name': client_name or 'Customer',
            'company_name': company_name or 'Pure H2O',
            'spare_name': spare_name or 'Spare',
            'product_name': product_name or 'Product',
            'replacement_date': replacement_date,
            'next_due_date': next_due_date,
            'support_phone': support_phone,
        },
    )


def send_whatsapp_message_if_enabled(*, phone, message_type, message):
    if not phone:
        return {'sent': False, 'reason': 'missing_phone'}
    if not message:
        return {'sent': False, 'reason': 'missing_message'}
    if not is_whatsapp_message_enabled(message_type):
        return {'sent': False, 'reason': 'disabled'}

    from . import whatsapp_bridge as whatsapp_bridge_client

    try:
        result = whatsapp_bridge_client.send_text_message(
            to=phone,
            message=message,
        )
    except whatsapp_bridge_client.WhatsAppBridgeError as exc:
        logger.warning(
            'WhatsApp %s message failed for %s: %s',
            message_type,
            phone,
            exc,
        )
        return {'sent': False, 'reason': 'bridge_error', 'error': str(exc)}

    return {'sent': True, 'result': result}
