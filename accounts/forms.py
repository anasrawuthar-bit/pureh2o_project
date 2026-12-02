from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.db.models import Q
from .models import GalleryPhoto, WebsiteProduct

from .phone_utils import find_user_by_phone_digits, phone_digits_only


class WebsiteProductForm(forms.ModelForm):
    class Meta:
        model = WebsiteProduct
        fields = ['title', 'description', 'image', 'position', 'is_published']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'image': forms.FileInput(attrs={'class': 'form-control', 'accept': '.jpg,.jpeg,.png,.webp,.gif'}),
            'position': forms.NumberInput(attrs={'class': 'form-control'}),
            'is_published': forms.CheckboxInput(attrs={'class': 'form-check-input me-2'}),
        }


class GalleryPhotoForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['image'].required = not (self.instance.image or self.instance.bundled_image)

    class Meta:
        model = GalleryPhoto
        fields = ['title', 'image']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Kitchen RO installation in Pattambi'}),
            'image': forms.FileInput(attrs={'class': 'form-control', 'accept': '.jpg,.jpeg,.png,.webp,.gif'}),
        }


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


class CustomerPhoneAuthenticationForm(DetailedAuthenticationForm):
    """Customer entry point: registered mobile number only."""
    username = forms.CharField(label='Mobile number', max_length=32)
    password = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean(self):
        identifier = (self.cleaned_data.get('username') or '').strip()
        digits = phone_digits_only(identifier)
        if not digits:
            self.add_error('username', 'Please enter your registered mobile number.')
            return self.cleaned_data

        if len(digits) < 10:
            self.add_error('username', 'Please enter a valid 10-digit mobile number.')
            return self.cleaned_data

        candidate = _find_user_by_identifier(identifier)
        if candidate is None:
            self.add_error('username', 'Customer mobile number was not found. Please check your number or sign up.')
            return self.cleaned_data

        if candidate.role != 'client':
            self.add_error('username', 'This number is registered for an Admin account. Please use Admin Login.')
            return self.cleaned_data

        if not candidate.is_active:
            self.add_error(None, 'This account is currently inactive. Please contact support.')
            return self.cleaned_data

        # Customer access is phone-only. Admin accounts require a password.
        candidate.backend = 'django.contrib.auth.backends.ModelBackend'
        self.user_cache = candidate
        return self.cleaned_data


class AdminAuthenticationForm(DetailedAuthenticationForm):
    """Admin entry point: an admin username and password only."""
    username = forms.CharField(label='Admin username', max_length=150)
    password = forms.CharField(label='Password', widget=forms.PasswordInput)

    def clean(self):
        identifier = (self.cleaned_data.get('username') or '').strip()
        password = self.cleaned_data.get('password') or ''

        if not identifier:
            self.add_error('username', 'Please enter your admin username.')
        if not password:
            self.add_error('password', 'Please enter your password.')

        if self.errors:
            return self.cleaned_data

        user_model = get_user_model()
        candidate = user_model._default_manager.filter(username__iexact=identifier).first()
        if candidate is None or candidate.role != 'admin':
            self.add_error('username', 'Admin account not found. Please verify your username.')
            return self.cleaned_data

        if not candidate.check_password(password):
            self.add_error('password', 'Password is incorrect.')
            return self.cleaned_data

        if not candidate.is_active:
            self.add_error(None, 'This admin account is currently inactive.')
            return self.cleaned_data

        self.user_cache = authenticate(
            self.request,
            username=candidate.username,
            password=password,
        )
        if self.user_cache is None:
            self.add_error(None, 'Unable to sign in right now. Please try again.')
            return self.cleaned_data

        self.confirm_login_allowed(self.user_cache)
        return self.cleaned_data
