from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.db.models import Q

from .phone_utils import find_user_by_phone_digits, phone_digits_only


def _find_user_by_identifier(identifier):
    user_model = get_user_model()
    cleaned_identifier = (identifier or '').strip()
    if not cleaned_identifier:
        return None

    candidate = (
        user_model._default_manager.filter(
            Q(username__iexact=cleaned_identifier)
            | Q(email__iexact=cleaned_identifier)
            | Q(phone=cleaned_identifier)
        )
        .order_by('id')
        .first()
    )
    if candidate is not None:
        return candidate

    digits = phone_digits_only(cleaned_identifier)
    if not digits:
        return None

    return find_user_by_phone_digits(user_model, digits)


class DetailedAuthenticationForm(AuthenticationForm):
    """
    Provide explicit login feedback for this app's identifier model:
    username/email/phone.
    """

    username = forms.CharField(
        label='Username',
        max_length=150,
    )

    def clean(self):
        identifier = (self.cleaned_data.get('username') or '').strip()
        password = self.cleaned_data.get('password') or ''

        if not identifier:
            self.add_error(
                'username',
                'Enter your username, email, or mobile number.',
            )
        if not password:
            self.add_error('password', 'Enter your password.')

        if self.errors:
            return self.cleaned_data

        candidate = _find_user_by_identifier(identifier)
        if candidate is None:
            self.add_error(
                'username',
                'Username, email, or mobile number was not found.',
            )
            return self.cleaned_data

        if not candidate.check_password(password):
            self.add_error('password', 'Password is incorrect.')
            return self.cleaned_data

        if not candidate.is_active:
            self.add_error(None, 'This account is inactive.')
            return self.cleaned_data

        self.user_cache = authenticate(
            self.request,
            username=candidate.username,
            password=password,
        )
        if self.user_cache is None:
            self.add_error(None, 'Unable to sign in right now.')
            return self.cleaned_data

        self.confirm_login_allowed(self.user_cache)
        return self.cleaned_data
