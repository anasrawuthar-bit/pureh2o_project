from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register(r'products', views.ProductViewSet)
router.register(r'spare-templates', views.SpareTemplateViewSet, basename='sparetemplate')
router.register(r'client-products', views.ClientProductViewSet, basename='clientproduct')
router.register(r'technicians', views.TechnicianViewSet, basename='technician')
router.register(r'services', views.ServiceRecordViewSet, basename='servicerecord')
router.register(r'service-types', views.ServiceTypeViewSet, basename='servicetype')

urlpatterns = [
    path('', include(router.urls)),
]