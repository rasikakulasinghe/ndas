"""
Security middleware for additional security headers.

ndas/tests/test_shared_code_fixes.py checks that a page has all its security headers.
"""

from django.conf import settings
from django.utils.deprecation import MiddlewareMixin


class AdditionalSecurityHeadersMiddleware(MiddlewareMixin):
    """
    Middleware to add additional security headers to all HTTP responses.

    Adds the following headers:
    - Referrer-Policy: Controls referrer information sent with requests
    - Cross-Origin-Opener-Policy: Prevents window.opener access from cross-origin
    - X-Permitted-Cross-Domain-Policies: Restricts Flash/PDF cross-domain policies
    - Permissions-Policy: Turns off browser features that NDAS does not use

    Note: Other security headers are handled by Django's SecurityMiddleware:
    - X-Content-Type-Options (SECURE_CONTENT_TYPE_NOSNIFF)
    - X-Frame-Options (handled by XFrameOptionsMiddleware)
    - Strict-Transport-Security (SECURE_HSTS_SECONDS)
    """

    def process_response(self, request, response):
        """
        Add security headers to the response.

        Args:
            request: HttpRequest object
            response: HttpResponse object

        Returns:
            HttpResponse with additional security headers
        """
        # Referrer-Policy - already set in settings.py via SECURE_REFERRER_POLICY
        # but we ensure it's present on all responses
        if 'Referrer-Policy' not in response:
            response['Referrer-Policy'] = getattr(
                settings,
                'SECURE_REFERRER_POLICY',
                'strict-origin-when-cross-origin'
            )

        # Cross-Origin-Opener-Policy - already set in settings.py via SECURE_CROSS_ORIGIN_OPENER_POLICY
        # but we ensure it's present on all responses
        if 'Cross-Origin-Opener-Policy' not in response:
            response['Cross-Origin-Opener-Policy'] = getattr(
                settings,
                'SECURE_CROSS_ORIGIN_OPENER_POLICY',
                'same-origin'
            )

        # X-Permitted-Cross-Domain-Policies - restrict cross-domain policy files
        # Prevents Flash and PDF files from loading data from this domain
        if 'X-Permitted-Cross-Domain-Policies' not in response:
            response['X-Permitted-Cross-Domain-Policies'] = 'none'

        # Permissions-Policy - restrict browser features
        # Replaces Feature-Policy (deprecated)
        if 'Permissions-Policy' not in response:
            # Disable potentially dangerous features
            response['Permissions-Policy'] = (
                'geolocation=(), '
                'microphone=(), '
                'camera=(), '
                'payment=(), '
                'usb=(), '
                'magnetometer=(), '
                'gyroscope=(), '
                'accelerometer=(), '
                'display-capture=(), '
                'fullscreen=(self)'
            )

        return response
