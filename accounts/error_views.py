from django.http import HttpResponseServerError, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils.http import url_has_allowed_host_and_scheme


def _wants_json(request):
    return (
        request.path.startswith('/api/')
        or 'application/json' in request.headers.get('Accept', '')
    )


def bad_request(request, exception=None):
    if _wants_json(request):
        return JsonResponse(
            {'error': 'Bad Request', 'detail': 'Invalid request syntax or parameters.'},
            status=400,
        )
    return render(request, 'errors/400.html', status=400)


def permission_denied(request, exception=None):
    if _wants_json(request):
        return JsonResponse(
            {'error': 'Permission Denied', 'detail': 'You do not have permission to access this resource.'},
            status=403,
        )
    return render(request, 'errors/403.html', status=403)


def csrf_failure(request, reason=''):
    detail = 'The form could not be verified. Reopen the page and try again.'
    if _wants_json(request):
        return JsonResponse({'error': 'csrf_failed', 'detail': detail}, status=403)
    retry_path = request.get_full_path()
    if not retry_path.startswith('/') or not url_has_allowed_host_and_scheme(retry_path, allowed_hosts=set()):
        retry_path = '/'
    return render(request, 'errors/csrf.html', {'retry_path': retry_path}, status=403)


def page_not_found(request, exception=None):
    if _wants_json(request):
        return JsonResponse(
            {'error': 'Not Found', 'detail': f'The endpoint {request.path} was not found on this server.'},
            status=404,
        )
    return render(
        request,
        'errors/404.html',
        {'requested_path': request.path},
        status=404,
    )


def server_error(request):
    if _wants_json(request):
        return JsonResponse(
            {'error': 'Server Error', 'detail': 'An internal server error occurred. Please try again later.'},
            status=500,
        )
    return HttpResponseServerError(render_to_string('errors/500.html'))

