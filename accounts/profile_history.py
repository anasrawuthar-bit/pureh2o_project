from .models import ProfileChangeHistory


TRACKED_PROFILE_FIELDS = (
    'username',
    'email',
    'phone',
    'address',
    'location',
    'spare_alert_lead_days',
)


def record_profile_history(user, changed_by, old_values, new_values):
    history_entries = []
    for field_name in TRACKED_PROFILE_FIELDS:
        old_value = old_values.get(field_name)
        new_value = new_values.get(field_name)
        old_text = '' if old_value is None else str(old_value)
        new_text = '' if new_value is None else str(new_value)
        if old_text == new_text:
            continue
        history_entries.append(
            ProfileChangeHistory(
                user=user,
                changed_by=changed_by,
                field_name=field_name,
                old_value=old_text,
                new_value=new_text,
            )
        )

    if history_entries:
        ProfileChangeHistory.objects.bulk_create(history_entries)
