from django.contrib.messages import get_messages
from django.test import Client, TestCase, RequestFactory, override_settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.urls import reverse
from institution.models import Institution
from institution.middleware import (
    DEACTIVATED_INSTITUTION_MESSAGE,
    NO_INSTITUTION_MESSAGE,
    InstitutionContextMiddleware,
)
from institution.context_processors import institution_context
from ndas.custom_codes.choice import UserType, SubscriptionStatus

User = get_user_model()


def _make_clinician(username, institution=None, user_type=UserType.USER):
    return User.objects.create_user(
        username=username, password='testpass123',
        first_name='Test', last_name='User',
        position='Medical Officer', mobile_primary='0771234567',
        user_type=user_type,
        institution=institution,
    )


def _make_request(factory, path='/', method='GET'):
    if method == 'POST':
        request = factory.post(path)
    else:
        request = factory.get(path)
    # Attach session and messages (required by middleware)
    request.session = SessionStore()
    messages_storage = FallbackStorage(request)
    request._messages = messages_storage
    return request


@override_settings(MULTI_INSTITUTION_ENABLED=True)
class InstitutionContextMiddlewareTest(TestCase):

    def setUp(self):
        self.factory = RequestFactory()
        self.middleware = InstitutionContextMiddleware(get_response=lambda r: None)
        self.institution = Institution.objects.create(
            name='Test Hospital',
            slug='test-hospital',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        self.institution_grace = Institution.objects.create(
            name='Grace Hospital',
            slug='grace-hospital',
            subscription_status=SubscriptionStatus.GRACE,
        )
        self.institution_expired = Institution.objects.create(
            name='Expired Hospital',
            slug='expired-hospital',
            subscription_status=SubscriptionStatus.EXPIRED,
        )

    def test_clinician_request_sets_institution_on_request(self):
        """AC #1: ADMIN/USER request sets request.institution from user FK."""
        user = _make_clinician('clinician1', self.institution)
        request = _make_request(self.factory)
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNone(response)  # No redirect
        self.assertEqual(request.institution, self.institution)

    def test_grace_institution_get_allowed(self):
        """AC #4: GRACE + GET request passes through (no redirect)."""
        user = _make_clinician('clinician2', self.institution_grace)
        request = _make_request(self.factory, path='/', method='GET')
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNone(response)  # GET allowed in grace period

    def test_grace_institution_post_blocked(self):
        """AC #4: GRACE + POST (non-referral) returns redirect."""
        user = _make_clinician('clinician3', self.institution_grace)
        request = _make_request(self.factory, path='/patient/add/', method='POST')
        request.META['HTTP_REFERER'] = '/patient/'
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNotNone(response)  # Should redirect back
        self.assertEqual(response.status_code, 302)

    def test_grace_institution_post_blocked_external_referer_redirects_home(self):
        """Security: GRACE + POST with an off-site Referer must never redirect off-site."""
        user = _make_clinician('clinician3b', self.institution_grace)
        request = _make_request(self.factory, path='/patient/add/', method='POST')
        request.META['HTTP_REFERER'] = 'https://evil.example/phish'
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNotNone(response)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/')

    def test_grace_institution_post_blocked_protocol_relative_referer_redirects_home(self):
        """
        Security: a protocol-relative Referer (//evil.example/phish) is a classic
        open-redirect bypass for naive validation — url_has_allowed_host_and_scheme
        must reject it too, not just absolute https:// URLs.
        """
        user = _make_clinician('clinician3c', self.institution_grace)
        request = _make_request(self.factory, path='/patient/add/', method='POST')
        request.META['HTTP_REFERER'] = '//evil.example/phish'
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNotNone(response)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/')

    def test_grace_institution_post_blocked_no_referer_defaults_home(self):
        """The no-Referer-header default path ('/') must remain a safe, unmolested redirect."""
        user = _make_clinician('clinician3d', self.institution_grace)
        request = _make_request(self.factory, path='/patient/add/', method='POST')
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNotNone(response)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/')

    def test_grace_institution_referral_post_allowed(self):
        """AC #4: GRACE + POST to /referral/ is exempt and passes through."""
        user = _make_clinician('clinician4', self.institution_grace)
        request = _make_request(self.factory, path='/referral/reply/', method='POST')
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNone(response)  # Referral POSTs exempt from grace block

    def test_superadmin_with_session_sets_institution(self):
        """AC #2: SUPERADMIN with active_institution_id in session gets institution set."""
        superadmin = _make_clinician('superadmin1', user_type=UserType.SUPERADMIN)
        request = _make_request(self.factory)
        request.user = superadmin
        request.session['active_institution_id'] = self.institution.pk
        response = self.middleware.process_request(request)
        self.assertIsNone(response)
        self.assertEqual(request.institution, self.institution)

    def test_superadmin_without_session_redirects_to_selector(self):
        """AC #3: SUPERADMIN with no session active_institution_id redirects."""
        superadmin = _make_clinician('superadmin2', user_type=UserType.SUPERADMIN)
        request = _make_request(self.factory)
        request.user = superadmin
        # No active_institution_id in session
        response = self.middleware.process_request(request)
        self.assertIsNotNone(response)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/institution/', response['Location'])

    def test_expired_institution_redirects_to_subscription_info(self):
        """AC #5: EXPIRED institution — middleware redirects to subscription-info."""
        user = _make_clinician('clinician_exp', self.institution_expired)
        request = _make_request(self.factory)
        request.user = user
        response = self.middleware.process_request(request)
        self.assertIsNotNone(response)
        self.assertEqual(response.status_code, 302)
        self.assertIn('subscription', response['Location'])

    def test_expired_institution_keeps_username_after_logout(self):
        """T15: logout() flushes the session, so the username must be stored after it."""
        user = _make_clinician('clinician_exp2', self.institution_expired)
        request = _make_request(self.factory)
        request.user = user
        self.middleware.process_request(request)
        self.assertEqual(request.session.get('expired_username'), 'clinician_exp2')

    @override_settings(
        STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
    )
    def test_subscription_info_shows_and_clears_expired_username(self):
        """T15: the expired page names the user once, then forgets it."""
        client = Client()
        session = client.session
        session['expired_username'] = 'clinician_exp3'
        session.save()
        url = reverse('subscription-info')
        self.assertContains(client.get(url), 'clinician_exp3')
        self.assertNotContains(client.get(url), 'clinician_exp3')

    def test_unauthenticated_request_passes_through(self):
        """Unauthenticated requests are not processed (no institution resolution)."""
        request = _make_request(self.factory)
        request.user = AnonymousUser()
        response = self.middleware.process_request(request)
        self.assertIsNone(response)


class ContextProcessorTest(TestCase):

    def setUp(self):
        self.factory = RequestFactory()
        self.institution = Institution.objects.create(
            name='Test Hospital',
            slug='test-hospital',
        )

    def test_anonymous_request_returns_empty_dict(self):
        """AC #6: Anonymous requests return {}."""
        request = self.factory.get('/')
        request.user = AnonymousUser()
        result = institution_context(request)
        self.assertEqual(result, {})

    def test_authenticated_request_injects_variables(self):
        """AC #6: Authenticated requests get active_institution, user_type, is_superadmin."""
        request = self.factory.get('/')
        user = _make_clinician('cp_clinician', self.institution)
        request.user = user
        request.institution = self.institution
        result = institution_context(request)
        self.assertIn('active_institution', result)
        self.assertIn('user_type', result)
        self.assertIn('is_superadmin', result)
        self.assertEqual(result['active_institution'], self.institution)
        self.assertEqual(result['user_type'], UserType.USER)
        self.assertFalse(result['is_superadmin'])

    def test_superadmin_flag_is_true_for_superadmin_user(self):
        """AC #6: is_superadmin is True for SUPERADMIN user_type."""
        request = self.factory.get('/')
        user = _make_clinician('cp_superadmin', user_type=UserType.SUPERADMIN)
        request.user = user
        request.institution = None
        result = institution_context(request)
        self.assertTrue(result['is_superadmin'])
        self.assertEqual(result['user_type'], UserType.SUPERADMIN)


# ─────────────────────────────────────────────────────────────────────────────
# Story 1.7: ADMIN/USER/SUPERADMIN context resolution + subscription gate
# These extend the Story 1.3 middleware unit tests with Client-based assertions.
# ─────────────────────────────────────────────────────────────────────────────

_NO_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    STORAGES=_NO_STATIC,
    RATELIMIT_ENABLE=False,
)
class MiddlewareContextResolutionClientTest(TestCase):
    """Test that middleware sets request.institution correctly for ADMIN and USER types."""

    def setUp(self):
        from institution.models import Institution
        self.institution_a = Institution.objects.create(
            name='Resolution Hospital A',
            slug='res-hospital-a',
            subscription_status=SubscriptionStatus.ACTIVE,
            is_active=True,
        )

    def test_admin_user_gets_institution_context(self):
        """ADMIN user → institution context resolves, patient list loads."""
        from django.test import Client
        from django.urls import reverse
        admin = _make_clinician('admin_ctx', self.institution_a, UserType.ADMIN)
        client = Client()
        client.force_login(admin)
        response = client.get(reverse('manage-patients'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.institution, self.institution_a)

    def test_regular_user_gets_institution_context(self):
        """USER → institution context resolves, patient list loads."""
        from django.test import Client
        from django.urls import reverse
        user = _make_clinician('user_ctx', self.institution_a, UserType.USER)
        client = Client()
        client.force_login(user)
        response = client.get(reverse('manage-patients'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.institution, self.institution_a)


@override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    STORAGES=_NO_STATIC,
    RATELIMIT_ENABLE=False,
)
class SubscriptionGateClientTest(TestCase):
    """Test GRACE subscription allows GET but blocks POST."""

    def setUp(self):
        from datetime import date, timedelta
        from institution.models import Institution
        self.grace_institution = Institution.objects.create(
            name='Grace Hospital',
            slug='grace-hosp-17',
            subscription_status=SubscriptionStatus.GRACE,
            grace_period_end=date.today() + timedelta(days=3),
            is_active=True,
        )
        self.grace_user = _make_clinician('grace_user_17', self.grace_institution, UserType.USER)

    def test_grace_institution_allows_get(self):
        """GRACE subscription: GET requests are allowed (read-only mode)."""
        from django.test import Client
        from django.urls import reverse
        client = Client()
        client.force_login(self.grace_user)
        response = client.get(reverse('manage-patients'))
        self.assertEqual(response.status_code, 200)

    def test_grace_institution_blocks_post(self):
        """GRACE subscription: POST requests are blocked (read-only mode)."""
        from django.test import Client
        from django.urls import reverse
        client = Client()
        client.force_login(self.grace_user)
        response = client.post(reverse('add-patient'), data={})
        # Sent back before the view, which would show the empty form again (200)
        self.assertRedirects(response, '/', fetch_redirect_response=False)
        self.assertIn('grace period', str(list(get_messages(response.wsgi_request))[0]))


# ─────────────────────────────────────────────────────────────────────────────
# T13: users of a deactivated or missing institution are logged out
# ─────────────────────────────────────────────────────────────────────────────

@override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    STORAGES=_NO_STATIC,
    RATELIMIT_ENABLE=False,
)
class InstitutionAccessDenialTest(TestCase):
    """Plan T13 I/O matrix rows E1, E2 and E4-E7 (E3, media, is in test_file_storage)."""

    LOGGER = 'institution.middleware'

    def setUp(self):
        self.active = Institution.objects.create(
            name='Active Hospital', slug='active-hospital',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        self.deactivated = Institution.objects.create(
            name='Closed Hospital', slug='closed-hospital',
            subscription_status=SubscriptionStatus.ACTIVE, is_active=False,
        )

    def _assert_denied(self, user, message, path, method='get'):
        """The request logs `user` out and the login page shows only `message`."""
        self.client.force_login(user)
        with self.assertLogs(self.LOGGER, 'WARNING') as logs:
            response = getattr(self.client, method)(path)
        self.assertRedirects(response, reverse('user-login'), fetch_redirect_response=False)
        self.assertIn(user.username, logs.output[0])
        self.assertNotIn('_auth_user_id', self.client.session)
        login_page = self.client.get(reverse('user-login'))
        self.assertEqual(login_page.status_code, 200)
        self.assertEqual([str(m) for m in login_page.context['messages']], [message])
        self.assertContains(login_page, message)

    def _assert_denied_everywhere(self, institution, message):
        for user_type in (UserType.USER, UserType.ADMIN):
            user = _make_clinician(f'denied_{user_type}', institution, user_type)
            for path in (
                reverse('manage-patients'),
                reverse('add-patient'),
                reverse('institution:institution-selector'),
                reverse('institution:institution-admin-dashboard'),
                reverse('institution:institution-clinician-add'),
                reverse('institution:institution-settings'),
            ):
                for method in ('get', 'post'):
                    with self.subTest(user_type=user_type, path=path, method=method):
                        self._assert_denied(user, message, path, method)

    def test_active_institution_unchanged(self):
        """E1."""
        pages = {
            UserType.USER: ['manage-patients'],
            UserType.ADMIN: ['manage-patients', 'institution:institution-clinician-list'],
        }
        for user_type, names in pages.items():
            self.client.force_login(_make_clinician(f'active_{user_type}', self.active, user_type))
            for name in names:
                with self.subTest(user_type=user_type, page=name):
                    self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_deactivated_institution_logged_out(self):
        """E2."""
        self._assert_denied_everywhere(self.deactivated, DEACTIVATED_INSTITUTION_MESSAGE)

    def test_deactivation_applies_to_an_open_session(self):
        """E2: denied on the next request, not only at login."""
        self.client.force_login(_make_clinician('open_session', self.active))
        self.assertEqual(self.client.get(reverse('manage-patients')).status_code, 200)
        self.active.is_active = False
        self.active.save()
        self.assertRedirects(
            self.client.get(reverse('manage-patients')), reverse('user-login'),
            fetch_redirect_response=False,
        )
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_superuser_without_institution_unchanged(self):
        """E4."""
        superadmin = _make_clinician('no_inst_super', user_type=UserType.SUPERADMIN)
        # update() bypasses the save() that syncs is_superuser and user_type.
        User.objects.filter(pk=superadmin.pk).update(is_superuser=True)
        self.client.force_login(superadmin)
        self.assertEqual(
            self.client.get(reverse('institution:institution-selector')).status_code, 200,
        )
        self.assertRedirects(
            self.client.get(reverse('manage-patients')),
            reverse('institution:institution-selector'),
            fetch_redirect_response=False,
        )

    def test_either_superuser_flag_is_enough(self):
        """E4: is_superuser and SUPERADMIN can be out of sync."""
        only_superadmin = _make_clinician('only_superadmin', user_type=UserType.SUPERADMIN)
        only_superuser = _make_clinician('only_superuser')
        User.objects.filter(pk=only_superuser.pk).update(is_superuser=True)
        only_superuser.refresh_from_db()
        self.assertFalse(only_superadmin.is_superuser)
        self.assertEqual(only_superuser.user_type, UserType.USER)
        for user in (only_superadmin, only_superuser):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.client.get(reverse('institution:institution-selector'))
                self.client.get(reverse('manage-patients'))
                self.assertIn('_auth_user_id', self.client.session)

    @override_settings(MULTI_INSTITUTION_ENABLED=False)
    def test_phase1_unchanged(self):
        """E5."""
        for username, institution in (('p1_none', None), ('p1_closed', self.deactivated)):
            with self.subTest(user=username):
                self.client.force_login(_make_clinician(username, institution, UserType.ADMIN))
                self.client.get(reverse('institution:institution-clinician-list'))
                self.client.get(reverse('manage-patients'))
                self.assertIn('_auth_user_id', self.client.session)

    def test_deactivated_wins_over_expired(self):
        """E6."""
        self.deactivated.subscription_status = SubscriptionStatus.EXPIRED
        self.deactivated.save()
        self._assert_denied(
            _make_clinician('closed_expired', self.deactivated),
            DEACTIVATED_INSTITUTION_MESSAGE, reverse('manage-patients'),
        )

    def test_missing_institution_logged_out(self):
        """E7."""
        self._assert_denied_everywhere(None, NO_INSTITUTION_MESSAGE)

    def test_deleting_an_institution_blocks_its_users(self):
        """E7: CustomUser.institution is SET_NULL."""
        user = _make_clinician('orphaned', self.active)
        self.active.delete()
        user.refresh_from_db()
        self._assert_denied(user, NO_INSTITUTION_MESSAGE, reverse('manage-patients'))

    def test_login_logout_and_password_reset_stay_reachable(self):
        user = _make_clinician('still_reachable', self.deactivated)
        # Each page answers as its own view does, not as the middleware's
        # logout-and-redirect: login sends an authenticated user home, the reset
        # form renders, and logout ends the session itself.
        expected = {
            'user-login': (302, reverse('home')),
            'reset-password': (200, None),
            'user-logout': (302, reverse('user-login')),
        }
        for name, (status, location) in expected.items():
            with self.subTest(page=name):
                self.client.force_login(user)
                with self.assertNoLogs(self.LOGGER, 'WARNING'):
                    send = self.client.post if name == 'user-logout' else self.client.get
                    response = send(reverse(name))
                self.assertEqual(response.status_code, status)
                if location is not None:
                    self.assertEqual(response['Location'], location)
                if name != 'user-logout':
                    self.assertIn('_auth_user_id', self.client.session)

    def _login(self, username):
        """Log in through the form; return the page the user ends up on."""
        return self.client.post(
            reverse('user-login'), {'username': username, 'password': 'testpass123'}, follow=True,
        )

    def _assert_blocked_then_restored(self, username, message, restore):
        User.objects.filter(username=username).update(is_email_verified=True)
        response = self._login(username)
        self.assertEqual(response.redirect_chain[-1][0], reverse('user-login'))
        self.assertEqual([str(m) for m in response.context['messages']], [message])

        restore()

        response = self._login(username)
        self.assertNotEqual(response.redirect_chain[-1][0], reverse('user-login'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse('manage-patients')).status_code, 200)

    def _superadmin_client(self):
        superadmin = User.objects.create_superuser(
            username='restoring_admin', password='testpass123', email='restoring@test.com',
        )
        client = Client()
        client.force_login(superadmin)
        session = client.session
        session['active_institution_id'] = self.active.pk
        session.save()
        return client

    def test_reactivating_the_institution_restores_access(self):
        """Acceptance: no step beyond the superadmin's reactivation is needed."""
        _make_clinician('reactivated', self.deactivated)

        def reactivate():
            response = self._superadmin_client().post(
                reverse('institution:superadmin-institution-edit', args=[self.deactivated.pk]),
                {
                    'name': self.deactivated.name, 'short_name': self.deactivated.short_name or '',
                    'is_active': 'on', 'subscription_status': SubscriptionStatus.ACTIVE,
                },
            )
            self.assertEqual(response.status_code, 302)

        self._assert_blocked_then_restored(
            'reactivated', DEACTIVATED_INSTITUTION_MESSAGE, reactivate,
        )

    def test_assigning_an_institution_restores_access(self):
        """Acceptance: no step beyond the superadmin's assignment is needed."""
        user = _make_clinician('assigned', None)
        User.objects.filter(pk=user.pk).update(email='assigned@test.com')

        def assign():
            response = self._superadmin_client().post(
                reverse('admin-user-edit', args=[user.pk]),
                {
                    'username': user.username, 'email': 'assigned@test.com',
                    'first_name': user.first_name, 'last_name': user.last_name,
                    'position': user.position, 'mobile_primary': user.mobile_primary,
                    'is_active': 'on', 'is_email_verified': 'on', 'institution': self.active.pk,
                },
            )
            self.assertEqual(response.status_code, 302)

        self._assert_blocked_then_restored('assigned', NO_INSTITUTION_MESSAGE, assign)
