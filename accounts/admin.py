from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import (
    UserChangeForm as DjangoUserChangeForm,
    UserCreationForm as DjangoUserCreationForm,
)
from django.urls import path
from django.utils.translation import gettext_lazy as _

from .models import ProfileChangeHistory, SupportCallLog, SupportSettings, User


class AdminUserCreationForm(DjangoUserCreationForm):
    class Meta(DjangoUserCreationForm.Meta):
        model = User
        fields = (
            'username',
            'email',
            'phone',
            'role',
            'is_approved',
            'spare_alert_lead_days',
        )


class AdminUserChangeForm(DjangoUserChangeForm):
    class Meta(DjangoUserChangeForm.Meta):
        model = User
        fields = '__all__'


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = AdminUserChangeForm
    add_form = AdminUserCreationForm
    list_display = (
        'username',
        'email',
        'phone',
        'location',
        'role',
        'is_active',
        'is_approved',
        'spare_alert_lead_days',
        'created_at',
    )
    list_filter = ('role', 'is_active', 'is_approved', 'spare_alert_lead_days')
    search_fields = ('username', 'email', 'phone', 'location', 'first_name', 'last_name')
    ordering = ('username',)
    filter_horizontal = ('groups', 'user_permissions')
    readonly_fields = ('created_at',)
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        (
            _('Personal info'),
            {'fields': ('first_name', 'last_name', 'email', 'phone', 'address', 'location', 'logo')},
        ),
        (
            _('Account details'),
            {'fields': ('role', 'is_approved', 'spare_alert_lead_days')},
        ),
        (
            _('Permissions'),
            {
                'fields': (
                    'is_active',
                    'is_staff',
                    'is_superuser',
                    'groups',
                    'user_permissions',
                ),
            },
        ),
        (
            _('Important dates'),
            {'fields': ('last_login', 'date_joined', 'created_at')},
        ),
    )
    add_fieldsets = (
        (
            None,
            {
                'classes': ('wide',),
                'fields': (
                    'username',
                    'email',
                    'phone',
                    'role',
                    'is_approved',
                    'spare_alert_lead_days',
                    'password1',
                    'password2',
                ),
            },
        ),
    )

    def get_urls(self):
        custom_urls = [
            path(
                '<id>/password/',
                self.admin_site.admin_view(self.user_change_password),
                name=f'{self.model._meta.app_label}_{self.model._meta.model_name}_password_change',
            ),
        ]
        return custom_urls + admin.ModelAdmin.get_urls(self)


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
