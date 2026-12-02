from django.urls import path
from . import api_views

urlpatterns = [
    path('login/', api_views.login_api, name='api_login'),
    path('customer-login/', api_views.customer_login_api, name='api_customer_login'),
    path('admin-login/', api_views.admin_login_api, name='api_admin_login'),
    path('app/version/', api_views.app_version_api, name='api_app_version'),
    path('register/', api_views.register_api, name='api_register'),
    path('dashboard/', api_views.dashboard_api, name='api_dashboard'),
    path('profile/', api_views.profile_api, name='api_profile'),
    path('profile/update/', api_views.update_profile_api, name='api_update_profile'),
    path('profile/photo/', api_views.update_profile_photo_api, name='api_update_profile_photo'),
    path('account/delete/', api_views.delete_my_account_api, name='api_delete_my_account'),
    path('support/contact/', api_views.support_contact_api, name='api_support_contact'),
    path('support/call/', api_views.support_call_api, name='api_support_call'),
    path('admin/clients/', api_views.admin_clients_api, name='api_admin_clients'),
    path('admin/clients/create/', api_views.create_admin_client_api, name='api_create_admin_client'),
    path('admin/reports/', api_views.admin_reports_api, name='api_admin_reports'),
    path('admin/reports/services/', api_views.admin_service_reports_api, name='api_admin_service_reports'),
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
        'admin/clients/<int:client_id>/reset-password/',
        api_views.admin_reset_client_password_api,
        name='api_admin_reset_client_password',
    ),
    path(
        'admin/clients/<int:client_id>/toggle-status/',
        api_views.toggle_client_status_api,
        name='api_toggle_client_status',
    ),
    path('admin/gallery/', api_views.admin_gallery_api, name='api_admin_gallery'),
    path('admin/gallery/<int:photo_id>/', api_views.admin_gallery_detail_api, name='api_admin_gallery_detail'),
    path('admin/website-products/', api_views.admin_website_products_api, name='api_admin_website_products'),
    path(
        'admin/website-products/<int:product_id>/',
        api_views.admin_website_product_detail_api,
        name='api_admin_website_product_detail',
    ),
    path('admin/app-releases/', api_views.admin_app_releases_api, name='api_admin_app_releases'),
    path(
        'admin/app-releases/<int:release_id>/toggle/',
        api_views.admin_app_release_toggle_api,
        name='api_admin_app_release_toggle',
    ),
    path(
        'admin/app-releases/<int:release_id>/',
        api_views.admin_app_release_delete_api,
        name='api_admin_app_release_delete',
    ),
    path('admin/whatsapp/status/', api_views.admin_whatsapp_status_api, name='api_admin_whatsapp_status'),
    path('admin/whatsapp/action/', api_views.admin_whatsapp_action_api, name='api_admin_whatsapp_action'),
    path('admin/whatsapp/chats/', api_views.admin_whatsapp_chats_api, name='api_admin_whatsapp_chats'),
    path(
        'admin/whatsapp/chats/<str:chat_id>/messages/',
        api_views.admin_whatsapp_chat_messages_api,
        name='api_admin_whatsapp_chat_messages',
    ),
    path('admin/support-settings/', api_views.admin_support_settings_api, name='api_admin_support_settings'),
]
