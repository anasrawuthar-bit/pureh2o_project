from django.shortcuts import render, redirect
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required


def logout_view(request):
    if request.method == 'POST':
        logout(request)
        response = redirect('login')
        # Prevent the browser from caching authenticated pages.
        # Without these headers, pressing the back button after logout
        # can show a cached version of a protected page.
        response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response['Pragma'] = 'no-cache'
        response['Expires'] = '0'
        return response
    if not request.user.is_authenticated:
        return redirect('login')
    return render(request, 'registration/logout_confirm.html')