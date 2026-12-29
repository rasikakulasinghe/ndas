from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.conf import settings


def handler404(request, exception):
    """
    Custom 404 error handler that renders our professional 404 page
    """
    return render(request, '404.html', status=404)


def handler500(request):
    """
    Custom 500 error handler for server errors

    Rendered without the request: the context processors need the user and the
    database, and either may be what failed.
    """
    return render(None, '500.html', status=500)


def handler_rate_limited(request, exception=None):
    """
    Custom rate limit error handler
    Shows user-friendly message when rate limit is exceeded
    """
    return render(request, 'errors/rate_limited.html', status=429)
