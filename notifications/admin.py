from django.contrib import admin

from .models import (
    DeviceToken,
    Notification,
    PushDelivery,
    WhatsAppMessageDelivery,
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


@admin.register(WhatsAppMessageDelivery)
class WhatsAppMessageDeliveryAdmin(admin.ModelAdmin):
    list_display = (
        'message_type',
        'client',
        'client_product',
        'spare',
        'due_date',
        'status',
        'attempted_at',
        'sent_at',
    )
    search_fields = (
        'client__username',
        'client__phone',
        'recipient_phone',
        'client_product__product__name',
        'spare__name',
        'bridge_message_id',
        'error',
    )
    list_filter = ('message_type', 'status', 'created_at', 'sent_at')
