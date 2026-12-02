from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register(r'api/products', views.ProductViewSet)
router.register(r'api/spare-templates', views.SpareTemplateViewSet)
router.register(r'api/technicians', views.TechnicianViewSet, basename='api_technician')
router.register(r'api/services', views.ServiceRecordViewSet, basename='api_servicerecord')

urlpatterns = [
    # API Routes
    path('', include(router.urls)),
    
    # Web Routes
    path('add/', views.add_product, name='add_product'),
    path('all/', views.all_products, name='all_products'),
    path(
        'spares/delete/<int:template_id>/',
        views.delete_spare_template,
        name='delete_spare_template',
    ),
    path('edit/<int:product_id>/', views.edit_product, name='edit_product'),
    path('delete/<int:product_id>/', views.delete_product, name='delete_product'),
    path('assign/<int:client_id>/', views.assign_product, name='assign_product'),
    path('change/<int:client_id>/', views.change_client_product, name='change_client_product'),
    path('remove/<int:client_id>/', views.remove_client_assignment, name='remove_client_assignment'),
    path('detail/<int:product_id>/', views.product_detail, name='product_detail'),
    path(
        'client-product/<int:client_product_id>/spare/<int:spare_id>/schedule/',
        views.web_update_spare_schedule,
        name='web_update_spare_schedule',
    ),
    path(
        'client-product/<int:client_product_id>/spare/<int:spare_id>/respond/',
        views.web_respond_spare,
        name='web_respond_spare',
    ),
    path(
        'client-product/<int:client_product_id>/warranty/<int:item_id>/replace/',
        views.web_replace_warranty_item,
        name='web_replace_warranty_item',
    ),
]
