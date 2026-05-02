from django.contrib import admin

from .models import (
    DeviceToken,
    Notification,
    PushDelivery,
    WhatsAppDelivery,
    WhatsAppTemplate,
)


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'user',
        'notification_type',
        'is_read',
        'created_at',
    )
    search_fields = ('title', 'message', 'user__username', 'dedupe_key')
    list_filter = ('notification_type', 'is_read', 'created_at')


@admin.register(DeviceToken)
class DeviceTokenAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'platform',
        'device_name',
        'app_version',
        'is_active',
        'last_seen_at',
    )
    search_fields = ('user__username', 'token', 'device_name', 'app_version')
    list_filter = ('platform', 'is_active', 'created_at', 'last_seen_at')


@admin.register(PushDelivery)
class PushDeliveryAdmin(admin.ModelAdmin):
    list_display = (
        'notification',
        'device',
        'status',
        'external_message_id',
        'sent_at',
        'attempted_at',
    )
    search_fields = (
        'notification__title',
        'notification__user__username',
        'device__token',
        'external_message_id',
    )
    list_filter = ('status', 'provider', 'created_at', 'sent_at')


@admin.register(WhatsAppDelivery)
class WhatsAppDeliveryAdmin(admin.ModelAdmin):
    list_display = (
        'notification',
        'status',
        'recipient_phone',
        'template_name',
        'sent_at',
        'attempted_at',
    )
    search_fields = (
        'notification__title',
        'notification__user__username',
        'recipient_phone',
        'external_message_id',
    )
    list_filter = ('status', 'provider', 'created_at', 'sent_at')


@admin.register(WhatsAppTemplate)
class WhatsAppTemplateAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'language',
        'category',
        'status',
        'external_template_id',
        'synced_at',
    )
    search_fields = ('name', 'language', 'external_template_id')
    list_filter = ('category', 'status', 'synced_at')
