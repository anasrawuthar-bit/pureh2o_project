from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import api_views

router = DefaultRouter()
router.register(r'notifications', api_views.NotificationViewSet, basename='notification')
router.register(r'devices', api_views.DeviceTokenViewSet, basename='device-token')

urlpatterns = [
    path('', include(router.urls)),
]
