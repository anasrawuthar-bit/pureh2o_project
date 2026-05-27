from django.urls import path
from . import api_views

urlpatterns = [
    path('login/', api_views.login_api, name='api_login'),
    path('register/', api_views.register_api, name='api_register'),
    path('dashboard/', api_views.dashboard_api, name='api_dashboard'),
    path('profile/', api_views.profile_api, name='api_profile'),
    path('profile/update/', api_views.update_profile_api, name='api_update_profile'),
    path('profile/photo/', api_views.update_profile_photo_api, name='api_update_profile_photo'),
    path('support/contact/', api_views.support_contact_api, name='api_support_contact'),
    path('support/call/', api_views.support_call_api, name='api_support_call'),
    path('admin/clients/', api_views.admin_clients_api, name='api_admin_clients'),
    path('admin/clients/create/', api_views.create_admin_client_api, name='api_create_admin_client'),
    path('admin/reports/', api_views.admin_reports_api, name='api_admin_reports'),
    path(
        'admin/clients/<int:client_id>/assign-product/',
        api_views.assign_product_api,
        name='api_assign_product',
    ),
    path(
        'admin/clients/<int:client_id>/remove-assignment/',
        api_views.remove_assignment_api,
        name='api_remove_assignment',
    ),
    path(
        'admin/clients/<int:client_id>/update/',
        api_views.update_admin_client_api,
        name='api_update_admin_client',
    ),
    path(
        'admin/clients/<int:client_id>/toggle-status/',
        api_views.toggle_client_status_api,
        name='api_toggle_client_status',
    ),
]
