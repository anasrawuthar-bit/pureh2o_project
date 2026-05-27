from django.contrib import admin
from .models import (
    ClientProduct,
    ClientSpareSchedule,
    Product,
    ProductVariant,
    Spare,
    SpareHistory,
    SpareTemplate,
)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'created_at')
    search_fields = ('name',)


@admin.register(ProductVariant)
class ProductVariantAdmin(admin.ModelAdmin):
    list_display = ('product', 'name', 'color_code', 'sku', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('product__name', 'name', 'sku')


@admin.register(Spare)
class SpareAdmin(admin.ModelAdmin):
    list_display = ('name', 'product', 'template', 'duration', 'duration_days')
    list_filter = ('duration',)
    search_fields = ('name', 'product__name', 'template__name')


@admin.register(SpareTemplate)
class SpareTemplateAdmin(admin.ModelAdmin):
    list_display = ('name', 'duration', 'duration_days', 'created_at')
    list_filter = ('duration',)
    search_fields = ('name',)


@admin.register(ClientProduct)
class ClientProductAdmin(admin.ModelAdmin):
    list_display = (
        'client',
        'product',
        'variant',
        'installation_label',
        'serial_number',
        'assigned_date',
        'has_warranty',
        'warranty_end_date',
        'is_active',
    )
    list_filter = ('is_active', 'assigned_date', 'warranty_period_unit')
    search_fields = (
        'client__username',
        'product__name',
        'variant__name',
        'installation_label',
        'serial_number',
    )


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
