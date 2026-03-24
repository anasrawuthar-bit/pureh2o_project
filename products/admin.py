from django.contrib import admin
from .models import ClientProduct, ClientSpareSchedule, Product, Spare, SpareHistory


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'created_at')
    search_fields = ('name',)


@admin.register(Spare)
class SpareAdmin(admin.ModelAdmin):
    list_display = ('name', 'product', 'duration', 'duration_days')
    list_filter = ('duration',)
    search_fields = ('name', 'product__name')


@admin.register(ClientProduct)
class ClientProductAdmin(admin.ModelAdmin):
    list_display = ('client', 'product', 'assigned_date', 'is_active')
    list_filter = ('is_active', 'assigned_date')
    search_fields = ('client__username', 'product__name')


@admin.register(ClientSpareSchedule)
class ClientSpareScheduleAdmin(admin.ModelAdmin):
    list_display = (
        'client_product',
        'spare',
        'custom_duration_days',
        'next_due_date',
        'client_response',
        'responded_at',
        'updated_at',
    )
    list_filter = ('client_response', 'updated_at')
    search_fields = ('client_product__client__username', 'spare__name')


@admin.register(SpareHistory)
class SpareHistoryAdmin(admin.ModelAdmin):
    list_display = (
        'client_product',
        'spare',
        'action',
        'actor',
        'created_at',
    )
    list_filter = ('action', 'created_at')
    search_fields = ('client_product__client__username', 'spare__name', 'note')
