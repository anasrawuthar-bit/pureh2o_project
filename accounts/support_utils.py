from django.db.utils import OperationalError, ProgrammingError

from .models import SupportSettings, User

DEFAULT_SUPPORT_PHONE = '0000000000'
DEFAULT_SUPPORT_EMAIL = 'support@pureh2o.com'
DEFAULT_SUPPORT_ADDRESS = 'Address not available.'
DEFAULT_COMPANY_NAME = 'Pure H2O'
DEFAULT_COMPANY_LOGO = 'https://image.gihostings.com/i/9f90630640536383.png'


def get_support_contact_data():
    support_settings = None
    try:
        support_settings = SupportSettings.objects.order_by('id').first()
    except (OperationalError, ProgrammingError):
        support_settings = None

    support_admin = (
        User.objects.filter(role='admin', is_active=True)
        .exclude(phone__isnull=True)
        .exclude(phone='')
        .order_by('id')
        .first()
    )
    if support_admin is None:
        support_admin = User.objects.filter(role='admin', is_active=True).order_by('id').first()

    admin_phone = (
        support_admin.phone
        if support_admin and support_admin.phone
        else DEFAULT_SUPPORT_PHONE
    )
    settings_phone = (
        support_settings.support_phone
        if support_settings and support_settings.support_phone
        else ''
    )
    fallback_phone = settings_phone or admin_phone
    support_admin_username = (
        support_admin.username
        if support_admin and getattr(support_admin, 'username', '')
        else 'Admin Support'
    )
    support_admin_phone = fallback_phone
    fallback_email = (
        support_admin.email
        if support_admin and support_admin.email
        else DEFAULT_SUPPORT_EMAIL
    )
    fallback_address = (
        support_admin.address
        if support_admin and support_admin.address
        else DEFAULT_SUPPORT_ADDRESS
    )

    support_phone = (
        support_settings.support_phone
        if support_settings and support_settings.support_phone
        else fallback_phone
    )
    support_phone_optional = (
        support_settings.support_phone_optional
        if support_settings and support_settings.support_phone_optional
        else ''
    )
    support_email = (
        support_settings.support_email
        if support_settings and support_settings.support_email
        else fallback_email
    )
    support_address = (
        support_settings.support_address
        if support_settings and support_settings.support_address
        else fallback_address
    )
    company_logo = DEFAULT_COMPANY_LOGO
    if support_settings and support_settings.company_logo_file:
        company_logo = support_settings.company_logo_file.url
    elif support_settings and support_settings.company_logo_url:
        company_logo = support_settings.company_logo_url
    company_name = (
        support_settings.company_name
        if support_settings and support_settings.company_name
        else DEFAULT_COMPANY_NAME
    )

    return {
        'support_phone': support_phone,
        'support_phone_optional': support_phone_optional,
        'support_email': support_email,
        'support_address': support_address,
        'company_logo': company_logo,
        'company_name': company_name,
        'support_admin_username': support_admin_username,
        'support_admin_phone': support_admin_phone,
    }
