from rest_framework import serializers
from django.contrib.auth import authenticate
from django.db.models import Q, Value
from django.db.models.functions import Replace
from .models import User
from .phone_utils import (
    PhoneNumberFormatError,
    find_user_by_phone_digits,
    find_user_by_phone_number,
    normalize_phone_number,
    phone_digits_only,
    normalized_phone_annotation,
)


def _digits_only(value):
    return phone_digits_only(value)


def _normalized_phone_annotation():
    return normalized_phone_annotation()


def _find_user_by_phone_digits(digits):
    return find_user_by_phone_digits(User, digits)


def _find_user_for_login(username):
    cleaned_username = (username or '').strip()
    if not cleaned_username:
        return None

    direct_match = User.objects.filter(username__iexact=cleaned_username).order_by('id').first()
    if direct_match is not None:
        return direct_match
    digits = phone_digits_only(cleaned_username)
    return find_user_by_phone_digits(User, digits) if digits else None

class UserSerializer(serializers.ModelSerializer):
    google_maps_directions_url = serializers.CharField(read_only=True)

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'phone',
            'address',
            'location',
            'google_maps_directions_url',
            'role',
            'is_approved',
            'spare_alert_lead_days',
            'logo',
            'created_at',
        ]
        read_only_fields = ['id', 'role', 'is_approved', 'created_at']

    def validate_spare_alert_lead_days(self, value):
        if value <= 0:
            raise serializers.ValidationError('Lead days must be greater than 0.')
        if value > 365:
            raise serializers.ValidationError('Lead days cannot be greater than 365.')
        return value

    def validate_phone(self, value):
        phone = (value or '').strip()
        if not phone:
            return phone

        user_id = getattr(self.instance, 'id', None)
        try:
            normalized_phone = normalize_phone_number(phone)
        except PhoneNumberFormatError as exc:
            raise serializers.ValidationError(str(exc)) from exc

        if find_user_by_phone_number(User, normalized_phone, exclude_id=user_id):
            raise serializers.ValidationError('Phone number is already in use.')
        return normalized_phone

class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(required=False, allow_blank=True)
    login = serializers.CharField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    password = serializers.CharField(required=False, allow_blank=True, default='')
    account_type = serializers.ChoiceField(
        choices=['customer', 'admin'], required=False, write_only=True,
    )

    def validate(self, data):
        username = (data.get('username') or '').strip()
        login = (data.get('login') or '').strip()
        phone = (data.get('phone') or '').strip()
        password = (data.get('password') or '').strip()
        identifier = phone or username or login

        if not identifier:
            raise serializers.ValidationError(
                {'username': ['Must include mobile number or username.']}
            )

        matched_user = _find_user_for_login(identifier)
        if matched_user is None:
            is_phone_input = bool(data.get('phone')) or all(c.isdigit() or c in '+- ()' for c in identifier)
            if is_phone_input and len(phone_digits_only(identifier)) >= 7:
                raise serializers.ValidationError(
                    {'phone': ['Customer mobile number was not found.']}
                )
            raise serializers.ValidationError(
                {'username': ['Mobile number or username was not found.']}
            )

        if not matched_user.is_active:
            raise serializers.ValidationError({'non_field_errors': ['User account is disabled.']})

        account_type = data.get('account_type')

        # Customer accounts (client role) authenticate passwordless via mobile number
        if matched_user.role == 'client':
            if account_type == 'admin':
                raise serializers.ValidationError({'username': ['This is not an admin account.']})
            if password and matched_user.has_usable_password() and not matched_user.check_password(password):
                raise serializers.ValidationError({'password': ['Password is incorrect.']})
            data['user'] = matched_user
            return data

        # Admin and staff accounts require password
        if account_type == 'customer':
            raise serializers.ValidationError({'username': ['Use the customer mobile number to sign in.']})

        if not password:
            raise serializers.ValidationError({'password': ['Password is required for admin account.']})

        if not matched_user.check_password(password):
            raise serializers.ValidationError({'password': ['Password is incorrect.']})

        user = authenticate(username=matched_user.username, password=password)
        data['user'] = user or matched_user
        return data


class CustomerPhoneLoginSerializer(serializers.Serializer):
    phone = serializers.CharField(required=False, allow_blank=True)
    username = serializers.CharField(required=False, allow_blank=True)
    login = serializers.CharField(required=False, allow_blank=True)

    def validate(self, data):
        raw_phone = (data.get('phone') or data.get('username') or data.get('login') or '').strip()
        if not raw_phone:
            raise serializers.ValidationError({'phone': ['Please enter your registered mobile number.']})

        digits = phone_digits_only(raw_phone)
        user = None
        if digits:
            user = find_user_by_phone_digits(User, digits)
        if user is None and raw_phone:
            user = User.objects.filter(username__iexact=raw_phone, role='client').first()

        if user is None:
            if digits and len(digits) < 10:
                raise serializers.ValidationError({'phone': ['Please enter a valid 10-digit mobile number.']})
            raise serializers.ValidationError({'phone': ['Customer mobile number was not found. Please verify your number or register.']})

        if user.role != 'client':
            raise serializers.ValidationError({'phone': ['This number belongs to an admin account. Please use admin login.']})

        if not user.is_active:
            raise serializers.ValidationError({'phone': ['This account is currently inactive. Please contact support.']})

        data['user'] = user
        return data

class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, default='')
    email = serializers.EmailField(required=False, allow_blank=True)

    class Meta:
        model = User
        fields = ['username', 'email', 'password', 'phone', 'address', 'location']

    def validate_phone(self, value):
        phone = (value or '').strip()
        if not phone:
            return phone
        try:
            normalized_phone = normalize_phone_number(phone)
        except PhoneNumberFormatError as exc:
            raise serializers.ValidationError(str(exc)) from exc

        if find_user_by_phone_number(User, normalized_phone):
            raise serializers.ValidationError('Phone number is already in use.')
        return normalized_phone

    def create(self, validated_data):
        user = User.objects.create_user(
            username=validated_data['username'],
            email=(validated_data.get('email') or '').strip(),
            password=validated_data.get('password') or None,
            phone=(validated_data.get('phone') or '').strip(),
            address=(validated_data.get('address') or '').strip(),
            location=(validated_data.get('location') or '').strip(),
        )
        return user


class AdminClientSerializer(serializers.ModelSerializer):
    active_assignment = serializers.SerializerMethodField()
    active_assignments = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'phone',
            'address',
            'location',
            'google_maps_directions_url',
            'logo',
            'is_approved',
            'is_active',
            'created_at',
            'active_assignment',
            'active_assignments',
        ]

    def _assignment_payload(self, assignment):
        product = assignment.product
        return {
            'client_product_id': assignment.id,
            'product_id': assignment.product_id,
            'product_name': product.name,
            'variant_id': assignment.variant_id,
            'variant_name': assignment.variant.name if assignment.variant_id else '',
            'variant_color_code': assignment.variant.color_code if assignment.variant_id else '',
            'installation_label': assignment.installation_label,
            'installation_address': assignment.installation_address,
            'serial_number': assignment.serial_number,
            'product_display_name': assignment.product_display_name,
            'assignment_display_name': assignment.assignment_display_name,
            'product_description': product.description,
            'product_image': (
                assignment.variant.image.url
                if assignment.variant_id and assignment.variant.image
                else (product.primary_image.url if product.primary_image else '')
            ),
            'assigned_date': assignment.assigned_date,
            'has_warranty': assignment.has_warranty,
            'is_warranty_active': assignment.is_warranty_active,
            'warranty_start_date': assignment.warranty_start_date,
            'warranty_period_value': assignment.warranty_period_value,
            'warranty_period_unit': assignment.warranty_period_unit,
            'warranty_end_date': assignment.warranty_end_date,
            'warranty_period_label': assignment.warranty_period_label,
            'warranty_status_label': assignment.warranty_status_label,
            'warranty_component_summary': assignment.warranty_component_summary,
            'warranty_items': [
                {
                    'id': item.id,
                    'name': item.name,
                    'warranty_start_date': item.warranty_start_date,
                    'warranty_end_date': item.warranty_end_date,
                    'warranty_period_label': item.warranty_period_label,
                    'is_warranty_active': item.is_warranty_active,
                    'warranty_status_label': item.warranty_status_label,
                    'coverage_source': item.coverage_source,
                }
                for item in assignment.warranty_items.all()
                if item.is_current
            ],
            'spares': [
                {
                    'id': spare.id,
                    'name': spare.name,
                    'duration': spare.duration,
                    'duration_days': spare.duration_days,
                }
                for spare in product.spares.all()
            ],
        }

    def _active_assignments(self, obj):
        prefetched = getattr(obj, 'admin_active_assignments', None)
        if prefetched is not None:
            return list(prefetched)
        return list(
            obj.clientproduct_set.filter(is_active=True)
            .select_related('product', 'variant')
            .prefetch_related('product__spares')
            .order_by('-assigned_date')
        )

    def get_active_assignment(self, obj):
        assignments = self._active_assignments(obj)
        if not assignments:
            return None
        return self._assignment_payload(assignments[0])

    def get_active_assignments(self, obj):
        return [
            self._assignment_payload(assignment)
            for assignment in self._active_assignments(obj)
        ]
