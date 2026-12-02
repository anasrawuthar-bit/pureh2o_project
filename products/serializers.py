from rest_framework import serializers

from .models import (
    ClientProduct,
    ClientProductWarrantyItem,
    ClientSpareSchedule,
    Product,
    ProductVariant,
    ProductWarrantyComponent,
    Spare,
    SpareHistory,
    SpareTemplate,
    Technician,
    ServiceRecord,
    ServiceType,
)

class SpareSerializer(serializers.ModelSerializer):
    template_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Spare
        fields = ['id', 'template_id', 'name', 'duration', 'duration_days']
        read_only_fields = ['id']

    def validate_duration(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError('Duration label is required.')
        return cleaned

    def validate_duration_days(self, value):
        if value <= 0:
            raise serializers.ValidationError('Duration days must be greater than 0.')
        return value


class SpareTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = SpareTemplate
        fields = ['id', 'name', 'duration', 'duration_days', 'created_at']
        read_only_fields = ['id', 'created_at']

    def validate_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError('Spare name is required.')
        return cleaned

    def validate_duration(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError('Duration label is required.')
        return cleaned

    def validate_duration_days(self, value):
        if value <= 0:
            raise serializers.ValidationError('Duration days must be greater than 0.')
        return value

    def validate(self, attrs):
        name = attrs.get('name', getattr(self.instance, 'name', ''))
        duration = attrs.get('duration', getattr(self.instance, 'duration', ''))
        duration_days = attrs.get(
            'duration_days',
            getattr(self.instance, 'duration_days', None),
        )
        if name and duration and duration_days:
            queryset = SpareTemplate.objects.filter(
                name__iexact=name.strip(),
                duration__iexact=duration.strip(),
                duration_days=duration_days,
            )
            if self.instance is not None:
                queryset = queryset.exclude(id=self.instance.id)
            if queryset.exists():
                raise serializers.ValidationError(
                    'This spare already exists in the library.'
                )
        return attrs


class ProductWarrantyComponentSerializer(serializers.ModelSerializer):
    warranty_period_label = serializers.CharField(read_only=True)

    class Meta:
        model = ProductWarrantyComponent
        fields = [
            'id',
            'name',
            'warranty_period_value',
            'warranty_period_unit',
            'warranty_period_label',
            'include_by_default',
        ]
        read_only_fields = ['id', 'warranty_period_label']


class ProductVariantSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = ProductVariant
        fields = [
            'id',
            'name',
            'display_name',
            'color_code',
            'sku',
            'image',
            'is_active',
        ]
        read_only_fields = ['id', 'display_name']


class ProductSerializer(serializers.ModelSerializer):
    spares = SpareSerializer(many=True, required=False)
    variants = ProductVariantSerializer(many=True, read_only=True)
    warranty_components = ProductWarrantyComponentSerializer(many=True, read_only=True)
    primary_image_url = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            'id',
            'name',
            'description',
            'image',
            'primary_image_url',
            'created_at',
            'spares',
            'variants',
            'warranty_components',
        ]
        read_only_fields = ['id', 'created_at', 'primary_image_url']

    def get_primary_image_url(self, obj):
        primary = obj.primary_image
        return primary.url if primary else None

    def create(self, validated_data):
        spares_data = validated_data.pop('spares', [])
        product = Product.objects.create(**validated_data)

        for spare_data in spares_data:
            Spare.objects.create(product=product, **spare_data)

        return product

    def update(self, instance, validated_data):
        spares_data = validated_data.pop('spares', None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if spares_data is not None:
            instance.spares.all().delete()
            for spare_data in spares_data:
                Spare.objects.create(product=instance, **spare_data)

        return instance


class ClientProductWarrantyItemSerializer(serializers.ModelSerializer):
    warranty_end_date = serializers.DateField(read_only=True)
    warranty_period_label = serializers.CharField(read_only=True)
    is_warranty_active = serializers.BooleanField(read_only=True)
    warranty_status_label = serializers.CharField(read_only=True)

    class Meta:
        model = ClientProductWarrantyItem
        fields = [
            'id',
            'name',
            'warranty_start_date',
            'warranty_period_value',
            'warranty_period_unit',
            'warranty_end_date',
            'warranty_period_label',
            'coverage_source',
            'is_current',
            'is_warranty_active',
            'warranty_status_label',
            'replaced_on',
        ]
        read_only_fields = fields


class ClientProductSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    variant = ProductVariantSerializer(read_only=True)
    client_name = serializers.CharField(source='client.username', read_only=True)
    product_display_name = serializers.CharField(read_only=True)
    assignment_display_name = serializers.CharField(read_only=True)
    has_warranty = serializers.BooleanField(read_only=True)
    is_warranty_active = serializers.BooleanField(read_only=True)
    warranty_end_date = serializers.DateField(read_only=True)
    warranty_period_label = serializers.CharField(read_only=True)
    warranty_status_label = serializers.CharField(read_only=True)
    warranty_component_summary = serializers.CharField(read_only=True)
    warranty_items = ClientProductWarrantyItemSerializer(many=True, read_only=True)
    
    class Meta:
        model = ClientProduct
        fields = [
            'id',
            'product',
            'variant',
            'product_display_name',
            'assignment_display_name',
            'client_name',
            'installation_label',
            'installation_address',
            'serial_number',
            'assigned_date',
            'is_active',
            'has_warranty',
            'is_warranty_active',
            'warranty_start_date',
            'warranty_period_value',
            'warranty_period_unit',
            'warranty_end_date',
            'warranty_period_label',
            'warranty_status_label',
            'warranty_component_summary',
            'warranty_items',
        ]


class ClientSpareScheduleSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClientSpareSchedule
        fields = [
            'id',
            'custom_duration_label',
            'custom_duration_days',
            'next_due_date',
            'client_response',
            'response_note',
            'responded_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'responded_at', 'updated_at']

    def validate_custom_duration_days(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Duration days must be greater than 0.')
        return value


class SpareHistorySerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source='actor.username', read_only=True)

    class Meta:
        model = SpareHistory
        fields = [
            'id',
            'action',
            'actor_username',
            'previous_due_date',
            'new_due_date',
            'previous_duration_days',
            'new_duration_days',
            'note',
            'created_at',
        ]
        read_only_fields = fields


class TechnicianSerializer(serializers.ModelSerializer):
    class Meta:
        model = Technician
        fields = ['id', 'name', 'phone', 'email', 'skills', 'is_active', 'notes', 'created_at']
        read_only_fields = ['id', 'created_at']


class ServiceTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceType
        fields = ['id', 'name']
        read_only_fields = ['id']


class ServiceRecordSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source='client.username', read_only=True)
    technician_name = serializers.CharField(source='technician.name', read_only=True)
    service_type_display = serializers.CharField(source='service_types_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    payment_method_display = serializers.CharField(source='get_payment_method_display', read_only=True)
    payment_status_display = serializers.CharField(source='get_payment_status_display', read_only=True)
    product_name = serializers.SerializerMethodField()

    class Meta:
        model = ServiceRecord
        fields = [
            'id', 'client', 'client_name', 'client_product', 'machine_name', 'product_name',
            'technician', 'technician_name', 'service_type', 'service_types', 'service_type_display',
            'status', 'status_display', 'amount', 'payment_method', 'payment_method_display',
            'payment_status', 'payment_status_display', 'work_notes', 'client_complaint',
            'scheduled_date', 'completed_at', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_product_name(self, obj):
        return obj.machine_display or None

