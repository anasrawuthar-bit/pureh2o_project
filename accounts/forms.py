from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.db.models import Q, Value
from django.db.models.functions import Replace


def _digits_only(value):
    return ''.join(char for char in (value or '') if char.isdigit())


def _normalized_phone_annotation():
    return Replace(
        Replace(
            Replace(
                Replace(
                    Replace(
                        Replace(
                            Replace('phone', Value(' '), Value('')),
                            Value('.'),
                            Value(''),
                        ),
                        Value('/'),
                        Value(''),
                    ),
                    Value('-'),
                    Value(''),
                ),
                Value('('),
                Value(''),
            ),
            Value(')'),
            Value(''),
        ),
        Value('+'),
        Value(''),
    )


def _find_user_by_phone_digits(user_model, digits):
    if not digits:
        return None

    annotated_qs = user_model._default_manager.annotate(
        normalized_phone=_normalized_phone_annotation()
    )
    exact_candidate = annotated_qs.filter(normalized_phone=digits).order_by('id').first()
    if exact_candidate is not None:
        return exact_candidate

    if len(digits) < 7:
        return None

    matches = []
    for candidate in annotated_qs.exclude(phone__isnull=True).exclude(phone='').order_by('id'):
        normalized = _digits_only(getattr(candidate, 'phone', ''))
        if not normalized:
            continue
        if normalized.endswith(digits) or digits.endswith(normalized):
            matches.append((len(normalized), candidate))

    if not matches:
        return None

    max_length = max(item[0] for item in matches)
    best_matches = [item[1] for item in matches if item[0] == max_length]
    if len(best_matches) == 1:
        return best_matches[0]
    return None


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

    digits = _digits_only(cleaned_identifier)
    if not digits:
        return None

    return _find_user_by_phone_digits(user_model, digits)


class DetailedAuthenticationForm(AuthenticationForm):
    """
    Provide explicit login feedback for this app's identifier model:
    username/email/phone.
    """

    username = forms.CharField(
        label='Username / Email / Mobile Number',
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
