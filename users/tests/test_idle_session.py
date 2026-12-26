"""A session ends after SESSION_COOKIE_AGE without user activity, although open pages poll."""
import time

from django.test import TestCase, override_settings
from django.urls import reverse

from institution.models import Institution
from ndas.custom_codes.choice import SubscriptionStatus, UserType
from users.middleware import LAST_ACTIVITY_KEY
from users.models import CustomUser

HOUR = 3600


@override_settings(
    MULTI_INSTITUTION_ENABLED=True, RATELIMIT_ENABLE=False, SESSION_COOKIE_AGE=HOUR,
    STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
)
class IdleSessionBase(TestCase):
    def setUp(self):
        self.institution = Institution.objects.create(
            name='Idle', slug='idle', is_active=True, subscription_status=SubscriptionStatus.ACTIVE)
        self.user = CustomUser.objects.create_user(
            username='idle', password='Testpass1!', first_name='Idle', last_name='User',
            position='Nurse', mobile_primary='0771234567',
            user_type=UserType.ADMIN, institution=self.institution)
        self.client.force_login(self.user)
        self.page = reverse('referral:referral-inbox')
        self.poll = reverse('referral:notification-count')

    def set_idle(self, seconds):
        session = self.client.session
        session[LAST_ACTIVITY_KEY] = int(time.time()) - seconds
        session.save()


class IdleSessionTest(IdleSessionBase):
    def idle_time(self):
        return time.time() - self.client.session[LAST_ACTIVITY_KEY]

    def test_polls_do_not_count_as_activity(self):
        for url in (self.poll, reverse('backup:backup-status'), self.page + '?auto_refresh=1'):
            with self.subTest(url=url):
                self.set_idle(HOUR // 2)
                self.assertEqual(self.client.get(url, HTTP_HX_REQUEST='true').status_code, 200)
                self.assertGreater(self.idle_time(), HOUR // 2 - 5)

    def test_poll_after_the_timeout_sends_the_browser_to_login(self):
        self.set_idle(HOUR + 5)
        response = self.client.get(self.poll, HTTP_HX_REQUEST='true')
        self.assertEqual((response.status_code, response.content), (204, b''))
        self.assertEqual(response['HX-Redirect'], reverse('user-login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_page_after_the_timeout_goes_to_login(self):
        self.set_idle(HOUR + 5)
        response = self.client.get(self.page)
        self.assertRedirects(
            response, f"{reverse('user-login')}?next={self.page}", fetch_redirect_response=False)

    def test_opening_a_page_counts(self):
        self.set_idle(HOUR - 60)
        self.client.get(self.page)
        self.assertLess(self.idle_time(), 5)

    def test_poll_of_a_page_in_use_counts(self):
        """Somebody fills in a long form, or an upload is running."""
        self.set_idle(HOUR - 60)
        self.client.get(self.poll, HTTP_HX_REQUEST='true', HTTP_X_USER_ACTIVE='1')
        self.assertLess(self.idle_time(), 5)

    def test_activity_reported_too_late_does_not_revive_the_session(self):
        self.set_idle(HOUR + 5)
        self.client.get(self.poll, HTTP_HX_REQUEST='true', HTTP_X_USER_ACTIVE='1')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_first_poll_starts_the_clock(self):
        self.assertNotIn(LAST_ACTIVITY_KEY, self.client.session)
        self.client.get(self.poll)
        self.assertIn(LAST_ACTIVITY_KEY, self.client.session)


class FragmentRedirectTest(IdleSessionBase):
    def test_signed_out_fragment_request_does_not_swap_the_login_page(self):
        self.client.logout()
        for name in ('notification-count', 'notification-panel', 'referral-inbox'):
            with self.subTest(view=name):
                url = reverse(f'referral:{name}')
                response = self.client.get(url, HTTP_HX_REQUEST='true')
                self.assertEqual(response.status_code, 204)
                self.assertEqual(response['HX-Redirect'], reverse('user-login'))
                self.assertNotIn('Location', response)
                self.assertEqual(self.client.get(url).status_code, 302)

    def test_blocked_institution_sends_the_browser_away_too(self):
        Institution.objects.filter(pk=self.institution.pk).update(
            subscription_status=SubscriptionStatus.EXPIRED)
        response = self.client.get(self.poll, HTTP_HX_REQUEST='true')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response['HX-Redirect'], reverse('subscription-info'))
