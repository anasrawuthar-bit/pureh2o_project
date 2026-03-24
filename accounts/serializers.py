from rest_framework import serializers
from django.contrib.auth import authenticate
from django.db.models import Q, Value
from django.db.models.functions import Replace
from .models import ProfileChangeHistory, User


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


def _find_user_by_phone_digits(digits):
    if not digits:
        return None

    annotated_qs = User.objects.annotate(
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


def _find_user_for_login(identifier):
    cleaned_identifier = (identifier or '').strip()
    if not cleaned_identifier:
        return None

    candidate = (
        User.objects.filter(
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

    return _find_user_by_phone_digits(digits)

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'phone',
            'address',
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
        queryset = User.objects.filter(phone=phone)
        if user_id is not None:
            queryset = queryset.exclude(id=user_id)
        if queryset.exists():
            raise serializers.ValidationError('Phone number is already in use.')
        return phone

class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    login = serializers.CharField(required=False, allow_blank=True)
    password = serializers.CharField()

    def validate(self, data):
        username = (data.get('username') or '').strip()
        email = (data.get('email') or '').strip()
        login = (data.get('login') or '').strip()
        password = data.get('password')
        identifier = username or email or login

        if not identifier or not password:
            raise serializers.ValidationError(
                'Must include username/email/mobile and password.'
            )

        matched_user = _find_user_for_login(identifier)
        if matched_user is None:
            raise serializers.ValidationError(
                {'login': ['Username, email, or mobile number was not found.']}
            )

        if not matched_user.check_password(password):
            raise serializers.ValidationError({'password': ['Password is incorrect.']})

        if not matched_user.is_active:
            raise serializers.ValidationError('User account is disabled.')

        user = authenticate(username=matched_user.username, password=password)

        data['user'] = user or matched_user
        return data

class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = ['username', 'email', 'password', 'phone', 'address']

    def validate_phone(self, value):
        phone = (value or '').strip()
        if not phone:
            return phone
        if User.objects.filter(phone=phone).exists():
            raise serializers.ValidationError('Phone number is already in use.')
        return phone

    def create(self, validated_data):
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            password=validated_data['password'],
            phone=(validated_data.get('phone') or '').strip(),
            address=(validated_data.get('address') or '').strip(),
        )
        return user


class AdminClientSerializer(serializers.ModelSerializer):
    active_assignment = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'phone',
            'address',
            'is_approved',
            'is_active',
            'created_at',
            'active_assignment',
        ]

    def get_active_assignment(self, obj):
        assignment = (
            obj.clientproduct_set.filter(is_active=True)
            .select_related('product')
            .first()
        )
        if not assignment:
            return None

        return {
            'client_product_id': assignment.id,
            'product_id': assignment.product_id,
            'product_name': assignment.product.name,
            'assigned_date': assignment.assigned_date,
        }


class ProfileChangeHistorySerializer(serializers.ModelSerializer):
    changed_by_username = serializers.CharField(source='changed_by.username', read_only=True)

    class Meta:
        model = ProfileChangeHistory
        fields = [
            'id',
            'field_name',
            'old_value',
            'new_value',
            'changed_by_username',
            'created_at',
        ]
        read_only_fields = fields
