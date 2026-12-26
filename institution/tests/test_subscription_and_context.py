"""
Subscription limits, grace period and the active institution on /institution/ pages.
"""
import datetime
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from ndas.custom_codes.choice import SubscriptionStatus, UserType

User = get_user_model()

PAGE_SETTINGS = override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)


def make_user(username, institution=None, user_type=UserType.USER, **extra):
    return User.objects.create_user(
        username=username, password='testpass123', email=f'{username}@test.com',
        first_name='Test', last_name='User', position='Medical Officer',
        mobile_primary='0771234567', user_type=user_type, institution=institution, **extra,
    )


class InstitutionPagesBase(TestCase):
    def setUp(self):
        cache.clear()  # rate limits
        self.hospital = Institution.objects.create(name='City Hospital', slug='city')
        self.other = Institution.objects.create(name='Lake Clinic', slug='lake')
        self.admin = make_user('admin1', self.hospital, UserType.ADMIN)
        self.superadmin = make_user('super1', None, UserType.SUPERADMIN, is_superuser=True)

    def set_subscription(self, status, grace_end=None):
        self.hospital.subscription_status = status
        self.hospital.grace_period_end = grace_end
        self.hospital.save()

    def view_as(self, institution):
        self.client.force_login(self.superadmin)
        session = self.client.session
        session['active_institution_id'] = institution.pk
        session.save()


@PAGE_SETTINGS
class SubscriptionOnInstitutionPagesTest(InstitutionPagesBase):
    NEW_CLINICIAN = {
        'first_name': 'New', 'last_name': 'Doctor', 'username': 'newdoc', 'email': 'n@test.com',
        'position': 'Medical Officer', 'mobile_primary': '0771234560',
        'password1': 'Str0ng!Pass#2026', 'password2': 'Str0ng!Pass#2026',
    }

    def test_active_admin_can_add_an_account(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('institution:institution-clinician-add'), self.NEW_CLINICIAN)
        self.assertTrue(User.objects.filter(username='newdoc').exists())

    def test_grace_admin_can_read_but_not_change(self):
        self.set_subscription(SubscriptionStatus.GRACE)
        clinician = make_user('clin1', self.hospital)
        self.client.force_login(self.admin)

        self.assertEqual(
            self.client.get(reverse('institution:institution-clinician-list')).status_code, 200)
        self.client.post(reverse('institution:institution-clinician-add'), self.NEW_CLINICIAN)
        self.client.post(
            reverse('institution:institution-clinician-toggle-status', args=[clinician.pk]))
        response = self.client.post(reverse('institution:institution-settings'), {'name': 'Renamed'})

        self.assertIn('grace period', ' '.join(str(m) for m in get_messages(response.wsgi_request)))
        self.assertFalse(User.objects.filter(username='newdoc').exists())
        clinician.refresh_from_db()
        self.assertTrue(clinician.is_active)
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.name, 'City Hospital')

    def test_expired_admin_is_logged_out(self):
        self.set_subscription(SubscriptionStatus.EXPIRED)
        for name in ('institution-admin-dashboard', 'institution-clinician-list', 'institution-settings'):
            with self.subTest(name):
                self.client.force_login(self.admin)
                response = self.client.get(reverse(f'institution:{name}'))
                self.assertRedirects(response, reverse('subscription-info'), fetch_redirect_response=False)
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_super_admin_can_still_manage_an_expired_institution(self):
        self.set_subscription(SubscriptionStatus.EXPIRED)
        self.view_as(self.hospital)
        response = self.client.get(
            reverse('institution:superadmin-institution-edit', args=[self.hospital.pk]))
        self.assertEqual(response.status_code, 200)


@PAGE_SETTINGS
class GracePeriodEndTest(InstitutionPagesBase):
    def test_grace_ends_the_day_after_its_last_day(self):
        today = timezone.localdate()
        for days, allowed in ((1, True), (0, True), (-1, False)):
            with self.subTest(days=days):
                self.set_subscription(SubscriptionStatus.GRACE, today + timedelta(days=days))
                self.client.force_login(self.admin)
                response = self.client.get(reverse('manage-patients'))
                if allowed:
                    self.assertEqual(response.status_code, 200)
                else:
                    self.assertRedirects(
                        response, reverse('subscription-info'), fetch_redirect_response=False)

    def test_last_day_is_judged_in_the_hospital_time_zone(self):
        # 20:00 UTC on 9 March is already 10 March in Asia/Colombo
        self.set_subscription(SubscriptionStatus.GRACE, datetime.date(2026, 3, 9))
        moment = datetime.datetime(2026, 3, 9, 20, 0, tzinfo=datetime.timezone.utc)
        with override_settings(TIME_ZONE='Asia/Colombo'), \
                mock.patch('django.utils.timezone.now', return_value=moment):
            self.assertEqual(self.hospital.current_subscription_status, SubscriptionStatus.EXPIRED)

    def test_no_date_means_no_end(self):
        self.set_subscription(SubscriptionStatus.GRACE)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('manage-patients')).status_code, 200)

    def test_date_does_not_affect_an_active_institution(self):
        self.set_subscription(SubscriptionStatus.ACTIVE, timezone.localdate() - timedelta(days=30))
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('manage-patients')).status_code, 200)

    def test_ended_grace_period_also_closes_referrals(self):
        self.set_subscription(SubscriptionStatus.GRACE, timezone.localdate() - timedelta(days=1))
        self.client.force_login(self.admin)
        response = self.client.post(reverse('referral:referral-inbox'))
        self.assertRedirects(response, reverse('subscription-info'), fetch_redirect_response=False)

    def test_super_admin_sees_and_edits_the_date(self):
        past = timezone.localdate() - timedelta(days=1)
        self.set_subscription(SubscriptionStatus.GRACE, past)
        self.client.force_login(self.superadmin)
        url = reverse('institution:superadmin-institution-edit', args=[self.hospital.pk])
        self.assertContains(self.client.get(url), f'value="{past.isoformat()}"')

        later = timezone.localdate() + timedelta(days=30)
        self.client.post(url, {
            'name': 'City Hospital', 'short_name': 'CH', 'is_active': 'on',
            'subscription_status': 'GRACE', 'grace_period_end': later.isoformat(),
        })
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.grace_period_end, later)

    def test_network_page_shows_an_ended_grace_period_as_expired(self):
        self.set_subscription(SubscriptionStatus.GRACE, timezone.localdate() - timedelta(days=1))
        self.client.force_login(self.superadmin)
        for name in ('institution-selector', 'superadmin-dashboard'):
            with self.subTest(name):
                response = self.client.get(reverse(f'institution:{name}'))
                self.assertContains(response, 'EXPIRED')


@PAGE_SETTINGS
class ActiveInstitutionOnInstitutionPagesTest(InstitutionPagesBase):
    def test_admin_dashboard_names_the_hospital_and_links_its_pages(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('institution:institution-admin-dashboard'))
        self.assertEqual(response.context['active_institution'], self.hospital)
        self.assertNotContains(response, 'NDAS Network')
        self.assertContains(response, 'id="notification-bell-count"')
        for name, label in (('institution-clinician-list', 'Manage Clinicians'),
                            ('institution-settings', 'Institution Settings')):
            self.assertRegex(
                response.content.decode(),
                rf'<a href="{reverse(f"institution:{name}")}" class="btn[^>]*>\s*<i[^>]*></i>{label}',
            )

    def test_super_admin_keeps_the_viewing_as_banner(self):
        self.view_as(self.hospital)
        for name in ('superadmin-dashboard', 'superadmin-reports', 'institution-add'):
            with self.subTest(name):
                self.assertContains(
                    self.client.get(reverse(f'institution:{name}')), 'id="superadmin-context-banner"')

    def test_super_admin_settings_page_edits_the_viewed_institution(self):
        self.view_as(self.other)
        response = self.client.get(reverse('institution:institution-settings'))
        self.assertEqual(response.context['institution'], self.other)

    def test_selector_leaves_the_institution(self):
        self.view_as(self.hospital)
        response = self.client.get(reverse('institution:institution-selector'))
        self.assertNotContains(response, 'id="superadmin-context-banner"')
        self.assertNotIn('active_institution_id', self.client.session)

    def test_deactivated_active_institution_does_not_block_these_pages(self):
        self.view_as(self.hospital)
        Institution.objects.filter(pk=self.hospital.pk).update(is_active=False)
        response = self.client.get(
            reverse('institution:superadmin-institution-edit', args=[self.hospital.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="superadmin-context-banner"')

    def test_restore_of_another_institution_still_blocks_a_super_admin(self):
        """Viewing as one hospital, a super admin can still change any other here."""
        self.view_as(self.hospital)
        url = reverse('institution:superadmin-institution-edit', args=[self.other.pk])

        def running(institution):
            return institution is None or institution == self.other

        with mock.patch('backup.middleware.full_restore_running', side_effect=running):
            response = self.client.post(url, {'name': 'Changed', 'subscription_status': 'ACTIVE'})
        self.assertEqual(response.status_code, 503)
        self.other.refresh_from_db()
        self.assertEqual(self.other.name, 'Lake Clinic')
