from django.db.models import Value
from django.db.models.functions import Replace


DEFAULT_PHONE_COUNTRY_CODE = '+91'
MIN_INTERNATIONAL_DIGITS = 8
MAX_INTERNATIONAL_DIGITS = 15
KNOWN_COUNTRY_CODES = (
    '971',
    '966',
    '965',
    '974',
    '973',
    '968',
    '880',
    '966',
    '91',
    '92',
    '44',
    '1',
)


class PhoneNumberFormatError(ValueError):
    pass


def phone_digits_only(value):
    return ''.join(char for char in (value or '') if char.isdigit())


def normalize_country_code(value, default_country_code=DEFAULT_PHONE_COUNTRY_CODE):
    digits = phone_digits_only(value or default_country_code)
    if not digits:
        digits = phone_digits_only(default_country_code)
    return f'+{digits}'


def normalize_phone_number(value, default_country_code=DEFAULT_PHONE_COUNTRY_CODE):
    raw = (value or '').strip()
    if not raw:
        return ''

    digits = phone_digits_only(raw)
    if not digits:
        raise PhoneNumberFormatError(
            'Enter a valid phone number with country code, for example +919048253862.'
        )

    default_digits = phone_digits_only(default_country_code or DEFAULT_PHONE_COUNTRY_CODE)
    stripped = raw.lstrip()
    if stripped.startswith('00') and digits.startswith('00'):
        international_digits = digits[2:]
    elif stripped.startswith('+'):
        international_digits = digits
    elif len(digits) == 10:
        international_digits = f'{default_digits}{digits}'
    else:
        matching_code = next(
            (
                code
                for code in sorted(KNOWN_COUNTRY_CODES, key=len, reverse=True)
                if digits.startswith(code) and len(digits) > len(code) + 5
            ),
            None,
        )
        international_digits = digits if matching_code else f'{default_digits}{digits}'

    if not (
        MIN_INTERNATIONAL_DIGITS
        <= len(international_digits)
        <= MAX_INTERNATIONAL_DIGITS
    ):
        raise PhoneNumberFormatError(
            'Enter a valid phone number with country code, for example +919048253862.'
        )

    return f'+{international_digits}'


def compose_phone_with_country_code(country_code, local_number):
    local_digits = phone_digits_only(local_number)
    if not local_digits:
        return ''
    return normalize_phone_number(
        f'{normalize_country_code(country_code)}{local_digits}',
        default_country_code=country_code,
    )


def split_phone_country_code_and_local(
    phone_value,
    *,
    country_code_options=None,
    default_country_code=DEFAULT_PHONE_COUNTRY_CODE,
):
    digits = phone_digits_only(phone_value)
    if not digits:
        return normalize_country_code(default_country_code), ''

    options = country_code_options or [f'+{code}' for code in KNOWN_COUNTRY_CODES]
    for code in sorted(options, key=len, reverse=True):
        code_digits = phone_digits_only(code)
        if digits.startswith(code_digits) and len(digits) > len(code_digits):
            return f'+{code_digits}', digits[len(code_digits):]

    default_digits = phone_digits_only(default_country_code)
    if digits.startswith(default_digits) and len(digits) > len(default_digits):
        return f'+{default_digits}', digits[len(default_digits):]
    return normalize_country_code(default_country_code), digits


def normalized_phone_annotation():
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


def find_user_by_phone_digits(user_model, digits, *, exclude_id=None):
    if not digits:
        return None

    queryset = user_model.objects.annotate(
        normalized_phone=normalized_phone_annotation()
    ).exclude(phone__isnull=True).exclude(phone='')
    if exclude_id is not None:
        queryset = queryset.exclude(id=exclude_id)

    exact_candidate = queryset.filter(normalized_phone=digits).order_by('id').first()
    if exact_candidate is not None:
        return exact_candidate

    if len(digits) < 7:
        return None

    matches = []
    local_digits = digits[-10:] if len(digits) >= 10 else digits
    for candidate in queryset.order_by('id'):
        normalized = phone_digits_only(getattr(candidate, 'phone', ''))
        if not normalized:
            continue
        if (
            normalized.endswith(local_digits)
            or digits.endswith(normalized)
            or normalized.endswith(digits)
        ):
            matches.append((len(normalized), candidate))

    if not matches:
        return None

    max_length = max(item[0] for item in matches)
    best_matches = [item[1] for item in matches if item[0] == max_length]
    if len(best_matches) == 1:
        return best_matches[0]
    return None


def find_user_by_phone_number(
    user_model,
    phone,
    *,
    exclude_id=None,
    default_country_code=DEFAULT_PHONE_COUNTRY_CODE,
):
    normalized = normalize_phone_number(
        phone,
        default_country_code=default_country_code,
    )
    return find_user_by_phone_digits(
        user_model,
        phone_digits_only(normalized),
        exclude_id=exclude_id,
    )
