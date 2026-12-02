from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views
from accounts.forms import AdminAuthenticationForm, CustomerPhoneAuthenticationForm
from accounts.views import (
    dashboard,
    password_reset_request,
    website_about,
    website_contact,
    website_delete_account,
    website_gallery,
    website_home,
    website_privacy_policy,
    website_products,
    website_solutions,
)
from accounts.logout_views import logout_view
from django.shortcuts import redirect

def redirect_to_login(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    return redirect('login')


def redirect_to_signup(request):
    return redirect('signup')


def admin_panel_entry(request, *args, **kwargs):
    if not request.user.is_authenticated:
        return redirect('/admin-login/?next=/admin/')
    if getattr(request.user, 'role', None) == 'admin' or request.user.is_superuser or request.user.is_staff:
        return redirect('admin_dashboard')
    return redirect('client_dashboard')


urlpatterns = [
    path('node/', admin.site.urls),
    path('admin/', admin_panel_entry, name='admin_panel'),
    path('admin/<path:subpath>', admin_panel_entry),
    path('', website_home, name='home'),
    path('about/', website_about, name='website_about'),
    path('our-products/', website_products, name='website_products'),
    path('solutions/', website_solutions, name='website_solutions'),
    path('gallery/', website_gallery, name='website_gallery'),
    path('contact/', website_contact, name='website_contact'),
    path('privacy-policy/', website_privacy_policy, name='website_privacy_policy'),
    path('delete-account/', website_delete_account, name='website_delete_account'),
    path('register/', redirect_to_signup),
    path('signup/', redirect_to_signup),
    path('app/', include('accounts.urls')),
    path('products/', include('products.urls')),
    path(
        'login/',
        auth_views.LoginView.as_view(
            template_name='accounts/login.html',
            redirect_authenticated_user=True,
            authentication_form=CustomerPhoneAuthenticationForm,
        ),
        name='login',
    ),
    path(
        'admin-login/',
        auth_views.LoginView.as_view(
            template_name='accounts/admin_login.html',
            redirect_authenticated_user=True,
            authentication_form=AdminAuthenticationForm,
        ),
        name='admin_login',
    ),
    path(
        'password-reset/',
        password_reset_request,
        name='password_reset',
    ),
    path(
        'password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='registration/password_reset_done.html'
        ),
        name='password_reset_done',
    ),
    path(
        'reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='registration/password_reset_confirm.html'
        ),
        name='password_reset_confirm',
    ),
    path(
        'reset/done/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='registration/password_reset_complete.html'
        ),
        name='password_reset_complete',
    ),
    path('logout/', logout_view, name='logout'),
    path('dashboard/', dashboard, name='dashboard'),
    
    # API URLs for Flutter
    path('api/auth/', include('accounts.api_urls')),
    path('api/', include('products.api_urls')),
    path('api/', include('notifications.api_urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler400 = 'accounts.error_views.bad_request'
handler403 = 'accounts.error_views.permission_denied'
handler404 = 'accounts.error_views.page_not_found'
handler500 = 'accounts.error_views.server_error'
