from django.urls import path
from django.views.generic import RedirectView
from . import views

urlpatterns = [
    path('register/', views.register, name='register'),
    path('signup/', views.register, name='signup'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('client-dashboard/', views.client_dashboard, name='client_dashboard'),
    path('android-app/download/', views.android_app_download, name='android_app_download'),
    path('admin-dashboard/', views.admin_dashboard, name='admin_dashboard'),
    # Canonical Clients page (replaces Manage Users)
    path('clients/', views.manage_users, name='manage_users'),
    # Keep old URL working — redirect to the new canonical path
    path('manage-users/', RedirectView.as_view(pattern_name='manage_users', permanent=True)),
    path('pending-approvals/', views.pending_approvals, name='pending_approvals'),
    path('assigned-clients/', views.assigned_clients, name='assigned_clients'),
    path('edit-client/<int:client_id>/', views.edit_client, name='edit_client'),
    path('toggle-user/<int:user_id>/', views.toggle_user_status, name='toggle_user_status'),
    path('notifications/', views.notifications_list, name='notifications_list'),
    path('reports/', views.reports, name='reports'),
    path('support-settings/', views.support_settings, name='support_settings'),
    path('whatsapp-integration/', views.whatsapp_integration, name='whatsapp_integration'),
    path(
        'whatsapp-integration/status/',
        views.whatsapp_bridge_status,
        name='whatsapp_bridge_status',
    ),
    path(
        'whatsapp-integration/restart/',
        views.whatsapp_bridge_restart,
        name='whatsapp_bridge_restart',
    ),
    path(
        'whatsapp-integration/logout/',
        views.whatsapp_bridge_logout,
        name='whatsapp_bridge_logout',
    ),
    path(
        'whatsapp-integration/message-settings/',
        views.whatsapp_message_settings,
        name='whatsapp_message_settings',
    ),
    path(
        'whatsapp-integration/send-test/',
        views.whatsapp_bridge_send_test,
        name='whatsapp_bridge_send_test',
    ),
    path('support/call-action/', views.support_call_action, name='support_call_action'),
    path('profile/', views.profile, name='profile'),
    path('contact-us/', views.contact_us, name='contact_us'),
    path('notifications/mark-read/<int:notification_id>/', views.mark_notification_read, name='mark_notification_read'),
    path('notifications/mark-all-read/', views.mark_all_notifications_read, name='mark_all_notifications_read'),
]
