from django.contrib import admin
from .models import ProfileChangeHistory, SupportCallLog, SupportSettings, User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = (
        'username',
        'email',
        'role',
        'is_active',
        'is_approved',
        'spare_alert_lead_days',
        'created_at',
    )
    list_filter = ('role', 'is_active', 'is_approved', 'spare_alert_lead_days')
    search_fields = ('username', 'email', 'phone')


@admin.register(SupportSettings)
class SupportSettingsAdmin(admin.ModelAdmin):
    list_display = (
        'company_name',
        'support_phone',
        'support_phone_optional',
        'support_email',
        'company_logo_url',
        'updated_at',
    )

    def has_add_permission(self, request):
        if SupportSettings.objects.exists():
            return False
        return super().has_add_permission(request)


@admin.register(ProfileChangeHistory)
class ProfileChangeHistoryAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'field_name',
        'old_value',
        'new_value',
        'changed_by',
        'created_at',
    )
    list_filter = ('field_name', 'created_at')
    search_fields = ('user__username', 'field_name', 'old_value', 'new_value')


@admin.register(SupportCallLog)
class SupportCallLogAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'action',
        'phone_number',
        'source_screen',
        'status',
        'handled_by',
        'created_at',
    )
    list_filter = ('action', 'status', 'created_at')
    search_fields = ('user__username', 'phone_number', 'source_screen', 'note')
