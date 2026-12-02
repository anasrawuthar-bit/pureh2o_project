from rest_framework import status, viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import DeviceToken, Notification
from .push import firebase_status
from .serializers import DeviceTokenSerializer, NotificationSerializer
from .services import sync_spare_notifications_for_user

class NotificationViewSet(viewsets.ModelViewSet):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        # Avoid re-blasting FCM push notifications while the user is actively viewing/polling the API.
        sync_spare_notifications_for_user(self.request.user, dispatch_push=False)
        return Notification.objects.filter(user=self.request.user).order_by('-created_at')

    @action(detail=True, methods=['post'])
    def mark_read(self, request, pk=None):
        notification = self.get_object()
        notification.is_read = True
        notification.save()
        return Response(
            {
                'status': 'marked as read',
                'redirect_url': notification.redirect_url,
            }
        )

    @action(detail=False, methods=['post'])
    def mark_all_read(self, request):
        self.get_queryset().update(is_read=True)
        return Response({'status': 'all notifications marked as read'})

    @action(detail=False, methods=['delete'], url_path='clear_all')
    def clear_all(self, request):
        deleted_count, _ = self.get_queryset().delete()
        return Response({'status': 'all notifications deleted', 'deleted': deleted_count})


class DeviceTokenViewSet(viewsets.GenericViewSet):
    serializer_class = DeviceTokenSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return DeviceToken.objects.filter(user=self.request.user)

    @action(detail=False, methods=['post'], url_path='register')
    def register(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data['token']
        defaults = {
            'user': request.user,
            'platform': serializer.validated_data.get(
                'platform',
                DeviceToken.PLATFORM_ANDROID,
            ),
            'device_name': serializer.validated_data.get('device_name', ''),
            'app_version': serializer.validated_data.get('app_version', ''),
            'is_active': True,
        }
        device, created = DeviceToken.objects.update_or_create(
            token=token,
            defaults=defaults,
        )
        return Response(
            {
                'message': 'Device token registered.',
                'created': created,
                'device': self.get_serializer(device).data,
                'firebase': firebase_status(),
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='unregister')
    def unregister(self, request):
        token = (request.data.get('token') or '').strip()
        if not token:
            return Response(
                {'token': ['Device token is required.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        updated = self.get_queryset().filter(token=token).update(is_active=False)
        return Response({'message': 'Device token unregistered.', 'updated': updated})
