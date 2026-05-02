from django.urls import path
from django.views.generic import RedirectView
from . import views

urlpatterns = [
    path('register/', views.register, name='register'),
    path('signup/', views.register, name='signup'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('client-dashboard/', views.client_dashboard, name='client_dashboard'),
    path('admin-dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path(
        'admin-dashboard/spare-reminders/send/',
        views.send_dashboard_spare_reminders,
        name='send_dashboard_spare_reminders',
    ),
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
    path('support/call-action/', views.support_call_action, name='support_call_action'),
    path('profile/', views.profile, name='profile'),
    path(
        'whatsapp-integration/',
        views.whatsapp_integration,
        name='whatsapp_integration',
    ),
    path(
        'whatsapp-integration/test-connection/',
        views.whatsapp_test_connection,
        name='whatsapp_test_connection',
    ),
    path(
        'whatsapp-integration/send-test-message/',
        views.whatsapp_send_test_message,
        name='whatsapp_send_test_message',
    ),
    path(
        'whatsapp-integration/import-templates/',
        views.whatsapp_import_templates_view,
        name='whatsapp_import_templates',
    ),
    path(
        'whatsapp-integration/create-template/',
        views.whatsapp_create_template_view,
        name='whatsapp_create_template',
    ),
    path(
        'whatsapp-integration/use-template/<int:template_id>/',
        views.whatsapp_use_template_view,
        name='whatsapp_use_template',
    ),
    path('contact-us/', views.contact_us, name='contact_us'),
    path('notifications/mark-read/<int:notification_id>/', views.mark_notification_read, name='mark_notification_read'),
    path('notifications/mark-all-read/', views.mark_all_notifications_read, name='mark_all_notifications_read'),
]
