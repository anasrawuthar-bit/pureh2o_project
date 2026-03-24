from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q, Value
from django.db.models.functions import Replace


def _digits_only(value):
    return ''.join(char for char in (value or '') if char.isdigit())


class UsernameEmailPhoneBackend(ModelBackend):
    """
    Authenticate using a single identifier field:
    - username
    - email
    - phone number (supports formatted values by normalizing digits)
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        UserModel = get_user_model()
        identifier = kwargs.get(UserModel.USERNAME_FIELD, username)
        identifier = (identifier or '').strip()

        if not identifier or password is None:
            return None

        candidate = (
            UserModel._default_manager.filter(
                Q(username__iexact=identifier)
                | Q(email__iexact=identifier)
                | Q(phone=identifier)
            )
            .order_by('id')
            .first()
        )

        if candidate is None:
            digits = _digits_only(identifier)
            if digits:
                normalized_phone = Replace(
                    Replace(
                        Replace(
                            Replace(
                                Replace('phone', Value(' '), Value('')),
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
                candidate = (
                    UserModel._default_manager.annotate(
                        normalized_phone=normalized_phone
                    )
                    .filter(normalized_phone=digits)
                    .order_by('id')
                    .first()
                )

        if candidate is None:
            # Keep timing consistent with successful lookup paths.
            UserModel().set_password(password)
            return None

        if candidate.check_password(password) and self.user_can_authenticate(candidate):
            return candidate
        return None
