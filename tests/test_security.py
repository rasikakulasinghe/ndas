"""
Comprehensive security tests for NDAS application.

Tests CSRF protection, security headers, authentication security,
rate limiting, and input sanitization.
"""

from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core.cache import cache
from unittest.mock import patch
import time
from institution.models import Institution

User = get_user_model()


class CSRFProtectionTestCase(TestCase):
    """Test CSRF protection on critical endpoints."""

    def setUp(self):
        """Set up test client and user."""
        self.client = Client(enforce_csrf_checks=True)
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            institution=self.institution
        )

    def test_login_requires_csrf_token(self):
        """Test that login endpoint requires CSRF token."""
        # Attempt login without CSRF token should fail
        response = self.client.post(
            reverse('user-login'),
            {'username': 'testuser', 'password': 'testpass123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        # Should get 403 Forbidden due to missing CSRF token
        self.assertEqual(response.status_code, 403)

    def test_login_with_csrf_token_succeeds(self):
        """Test that login with CSRF token works."""
        User.objects.filter(pk=self.user.pk).update(is_staff=True)  # needs no verified email address
        # Get CSRF token first
        response = self.client.get(reverse('user-login'))
        csrf_token = response.cookies['csrftoken'].value

        # Login with CSRF token should succeed
        response = self.client.post(
            reverse('user-login'),
            {
                'username': 'testuser',
                'password': 'testpass123',
                'csrfmiddlewaretoken': csrf_token
            },
            HTTP_X_CSRFTOKEN=csrf_token
        )
        # A refused login shows the form again with status 200
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))

    def test_patient_add_requires_csrf(self):
        """Test that patient add endpoint requires CSRF token."""
        # Login first
        self.client.force_login(self.user)

        # Attempt to add patient without CSRF token should fail
        response = self.client.post(
            reverse('add-patient'),
            {'baby_name': 'Test Baby', 'mother_name': 'Test Mother'},
        )
        # Should get 403 Forbidden due to missing CSRF token
        self.assertEqual(response.status_code, 403)


@override_settings(DEBUG=False)
class SecurityHeadersTestCase(TestCase):
    """Test security headers are present in responses."""

    def setUp(self):
        """Set up test client."""
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            institution=self.institution
        )

    def test_csp_headers_in_production(self):
        """Test CSP headers are present in production mode."""
        self.client.force_login(self.user)
        response = self.client.get(reverse('home'))

        # Check CSP header exists
        self.assertIn('Content-Security-Policy', response.headers)

    def test_no_unsafe_inline_in_production_csp(self):
        """Test production CSP does not allow unsafe-inline or unsafe-eval."""
        self.client.force_login(self.user)
        response = self.client.get(reverse('home'))

        csp_header = response.headers.get('Content-Security-Policy', '')

        # script-src must not allow unsafe-inline/unsafe-eval. style-src may
        # keep 'unsafe-inline' (AdminLTE inline styles), so check script-src only.
        directives = {
            d.strip().split(None, 1)[0]: d.strip()
            for d in csp_header.split(';') if d.strip()
        }
        script_src = directives.get('script-src', '')
        self.assertTrue(script_src, 'script-src directive missing')
        self.assertNotIn("'unsafe-inline'", script_src)
        self.assertNotIn("'unsafe-eval'", script_src)

    def test_x_frame_options_deny(self):
        """Test X-Frame-Options header is set to DENY."""
        self.client.force_login(self.user)
        response = self.client.get(reverse('home'))

        # Check X-Frame-Options header
        x_frame_options = response.headers.get('X-Frame-Options', '')
        self.assertIn(x_frame_options.upper(), ['DENY', 'SAMEORIGIN'])

    def test_x_content_type_options_nosniff(self):
        """Test X-Content-Type-Options header is set to nosniff."""
        self.client.force_login(self.user)
        response = self.client.get(reverse('home'))

        # Check X-Content-Type-Options header
        self.assertEqual(
            response.headers.get('X-Content-Type-Options', '').lower(),
            'nosniff'
        )

    def test_referrer_policy_header(self):
        """Test Referrer-Policy header is present."""
        self.client.force_login(self.user)
        response = self.client.get(reverse('home'))

        # Check Referrer-Policy header
        self.assertIn('Referrer-Policy', response.headers)

    def test_cross_origin_opener_policy_header(self):
        """Test Cross-Origin-Opener-Policy header is present."""
        self.client.force_login(self.user)
        response = self.client.get(reverse('home'))

        # Check Cross-Origin-Opener-Policy header
        self.assertIn('Cross-Origin-Opener-Policy', response.headers)


class AuthenticationSecurityTestCase(TestCase):
    """Test authentication security features."""

    def setUp(self):
        """Set up test client and user."""
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            institution=self.institution
        )

    def test_no_username_enumeration_timing_attack(self):
        """Test that login timing does not reveal username existence."""
        # This is a basic test - full timing attack testing requires statistical analysis

        # Attempt login with non-existent user
        start_time = time.time()
        response1 = self.client.post(
            reverse('user-login'),
            {'username': 'nonexistent_user_12345', 'password': 'wrongpass'},
        )
        time1 = time.time() - start_time

        # Attempt login with existing user but wrong password
        start_time = time.time()
        response2 = self.client.post(
            reverse('user-login'),
            {'username': 'testuser', 'password': 'wrongpass'},
        )
        time2 = time.time() - start_time

        # Both should return similar generic error messages
        # (Actual timing analysis would require multiple runs and statistical tests)
        self.assertIn('Invalid username or password', str(response1.content))
        self.assertIn('Invalid username or password', str(response2.content))

        # Times should be relatively similar (within 1 second difference)
        # Note: This is a basic check, not a rigorous timing attack test
        time_diff = abs(time1 - time2)
        self.assertLess(time_diff, 1.0,
            f"Timing difference {time_diff}s suggests potential username enumeration")

    def test_generic_error_messages(self):
        """Test that authentication errors are generic."""
        # Test with non-existent username
        response = self.client.post(
            reverse('user-login'),
            {'username': 'nonexistent', 'password': 'password'},
        )
        self.assertIn('Invalid username or password', str(response.content))
        # The message must not reveal whether the account exists
        self.assertNotIn('does not exist', str(response.content).lower())
        self.assertNotIn('no such user', str(response.content).lower())

        # Test with existing username but wrong password
        response = self.client.post(
            reverse('user-login'),
            {'username': 'testuser', 'password': 'wrongpassword'},
        )
        self.assertIn('Invalid username or password', str(response.content))
        self.assertNotIn('password is incorrect', str(response.content).lower())


# One fixed window: the limiter counts per clock minute, which can end in mid-test.
@patch('django_ratelimit.core._get_window', new=lambda value, period: 0)
class RateLimitingTestCase(TestCase):
    """Test rate limiting on authentication endpoints."""

    def setUp(self):
        """Set up test client."""
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            institution=self.institution
        )

    @override_settings(RATELIMIT_ENABLE=True)
    def test_login_rate_limiting(self):
        """Three attempts a minute from one address, then 429."""
        cache.clear()
        self.addCleanup(cache.clear)
        statuses = [
            self.client.post(
                reverse('user-login'), {'username': 'testuser', 'password': 'wrongpass'},
            ).status_code
            for _ in range(4)
        ]
        self.assertEqual(statuses, [200, 200, 200, 429])


class InputSanitizationTestCase(TestCase):
    """Test input sanitization across the application."""

    def setUp(self):
        """Set up test client and user."""
        self.client = Client()
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            is_superuser=True  # Need admin access to create patients
        )
        self.client.force_login(self.user)

    def test_xss_in_patient_name(self):
        """Test that XSS attempts in patient names are sanitized."""
        from ndas.custom_codes.sanitization import sanitize_plain_text

        # Test XSS payload
        xss_payload = '<script>alert("XSS")</script>John Doe'

        # Sanitize the input
        sanitized = sanitize_plain_text(xss_payload)

        # Script tags should be removed
        self.assertNotIn('<script>', sanitized)
        self.assertNotIn('</script>', sanitized)
        # Should still contain the legitimate text
        self.assertIn('John Doe', sanitized)

    def test_script_tag_removal_in_html_fields(self):
        """Test that script tags are removed from HTML fields."""
        from ndas.custom_codes.sanitization import sanitize_html

        # Test various XSS payloads
        xss_payloads = [
            '<script>alert("XSS")</script>',
            '<img src=x onerror="alert(\'XSS\')">',
            '<div onload="alert(\'XSS\')">Content</div>',
            '<iframe src="javascript:alert(\'XSS\')"></iframe>',
        ]

        for payload in xss_payloads:
            sanitized = sanitize_html(payload, strip=True)

            # Dangerous tags and attributes should be removed
            self.assertNotIn('<script>', sanitized.lower())
            self.assertNotIn('onerror', sanitized.lower())
            self.assertNotIn('onload', sanitized.lower())
            self.assertNotIn('javascript:', sanitized.lower())
            self.assertNotIn('<iframe>', sanitized.lower())

    def test_safe_html_tags_preserved(self):
        """Test that safe HTML tags are preserved."""
        from ndas.custom_codes.sanitization import sanitize_html

        # Safe HTML content
        safe_html = '<p>Paragraph</p><strong>Bold</strong><em>Italic</em>'

        sanitized = sanitize_html(safe_html, strip=True)

        # Safe tags should be preserved
        self.assertIn('<p>', sanitized)
        self.assertIn('<strong>', sanitized)
        self.assertIn('<em>', sanitized)

    def test_filename_sanitization(self):
        """Test that filenames are sanitized to prevent directory traversal."""
        from ndas.custom_codes.validators import sanitize_filename

        # Test directory traversal attempts
        dangerous_filenames = [
            '../../../etc/passwd',
            '..\\..\\..\\windows\\system32\\config\\sam',
            'test<script>.pdf',
            'file:///etc/passwd',
        ]

        for filename in dangerous_filenames:
            sanitized = sanitize_filename(filename)

            # Should not contain directory traversal patterns
            self.assertNotIn('..', sanitized)
            self.assertNotIn('/', sanitized)
            self.assertNotIn('\\', sanitized)
            self.assertNotIn('<', sanitized)
            self.assertNotIn('>', sanitized)
            self.assertNotIn(':', sanitized)

    def test_filename_keeps_only_harmless_characters(self):
        from ndas.custom_codes.validators import sanitize_filename

        for filename, expected in (
            ('My scan (2024).PDF', 'My_scan_2024.pdf'),
            ('a#b%20c&d.pdf', 'a_b_20c_d.pdf'),
            ("x'y;$(z).mov", 'x_y_z.mov'),
            ('a\u202egnp.exe.pdf', 'a_gnp.exe.pdf'),
            ('a..b.mp4', 'ab.mp4'),
            ('.hidden.pdf', 'hidden.pdf'),
            ('???.pdf', 'unnamed_file.pdf'),
            ('', 'unnamed_file'),
            (None, 'unnamed_file'),
        ):
            with self.subTest(filename):
                self.assertEqual(sanitize_filename(filename), expected)

        shortened = sanitize_filename('x' * 300 + '.mp4', max_length=50)
        self.assertEqual(shortened, 'x' * 46 + '.mp4')


class MiddlewareSecurityTestCase(TestCase):
    """Test custom middleware security features."""

    def setUp(self):
        """Set up test client and user."""
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            institution=self.institution
        )

    def test_user_activity_middleware_tracks_requests(self):
        """Test that UserActivityMiddleware tracks user activity."""
        self.client.force_login(self.user)

        # Make a request
        response = self.client.get(reverse('home'))

        # Should succeed
        self.assertEqual(response.status_code, 200)

    @override_settings(DEBUG=False)
    def test_security_headers_middleware_adds_headers(self):
        """Test that AdditionalSecurityHeadersMiddleware adds security headers."""
        self.client.force_login(self.user)
        response = self.client.get(reverse('home'))

        # Check additional security headers
        self.assertIn('X-Permitted-Cross-Domain-Policies', response.headers)
        self.assertEqual(
            response.headers.get('X-Permitted-Cross-Domain-Policies'),
            'none'
        )
