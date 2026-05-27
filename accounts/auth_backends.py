from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q

from .phone_utils import find_user_by_phone_digits, phone_digits_only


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
            digits = phone_digits_only(identifier)
            if digits:
                candidate = find_user_by_phone_digits(UserModel, digits)

        if candidate is None:
            # Keep timing consistent with successful lookup paths.
            UserModel().set_password(password)
            return None

        if candidate.check_password(password) and self.user_can_authenticate(candidate):
            return candidate
        return None
