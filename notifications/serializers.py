from rest_framework import serializers
from .models import DeviceToken, Notification

class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = [
            'id',
            'title',
            'message',
            'notification_type',
            'redirect_url',
            'is_read',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class DeviceTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceToken
        fields = [
            'id',
            'token',
            'platform',
            'device_name',
            'app_version',
            'is_active',
            'last_seen_at',
            'created_at',
        ]
        read_only_fields = ['id', 'last_seen_at', 'created_at']
        extra_kwargs = {
            'token': {'validators': []},
        }

    def validate_token(self, value):
        cleaned = (value or '').strip()
        if not cleaned:
            raise serializers.ValidationError('Device token is required.')
        if len(cleaned) < 20:
            raise serializers.ValidationError('Device token looks too short.')
        return cleaned

    def validate_platform(self, value):
        cleaned = (value or DeviceToken.PLATFORM_ANDROID).strip().lower()
        valid_platforms = {choice[0] for choice in DeviceToken.PLATFORM_CHOICES}
        if cleaned not in valid_platforms:
            raise serializers.ValidationError('Choose android, ios, or web.')
        return cleaned
