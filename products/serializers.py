from rest_framework import serializers

from .models import (
    ClientProduct,
    ClientSpareSchedule,
    Product,
    Spare,
    SpareHistory,
)

class SpareSerializer(serializers.ModelSerializer):
    class Meta:
        model = Spare
        fields = ['id', 'name', 'duration', 'duration_days']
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

class ProductSerializer(serializers.ModelSerializer):
    spares = SpareSerializer(many=True, required=False)
    
    class Meta:
        model = Product
        fields = ['id', 'name', 'description', 'image', 'created_at', 'spares']
        read_only_fields = ['id', 'created_at']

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

class ClientProductSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    client_name = serializers.CharField(source='client.username', read_only=True)
    has_warranty = serializers.BooleanField(read_only=True)
    warranty_end_date = serializers.DateField(read_only=True)
    warranty_period_label = serializers.CharField(read_only=True)
    
    class Meta:
        model = ClientProduct
        fields = [
            'id',
            'product',
            'client_name',
            'assigned_date',
            'is_active',
            'has_warranty',
            'warranty_start_date',
            'warranty_period_value',
            'warranty_period_unit',
            'warranty_end_date',
            'warranty_period_label',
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
