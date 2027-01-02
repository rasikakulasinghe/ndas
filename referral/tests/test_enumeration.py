"""
referral/tests/test_enumeration.py
Tests for T18: clinician enumeration endpoint restrictions and inbox pagination.
"""
import re
import uuid
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse

from institution.models import Institution
from ndas.custom_codes.choice import UserType, SubscriptionStatus
from referral.models import ReferralSent
from referral.tests.test_inbox import InboxTestBase, STATIC_OVERRIDE, User

RATELIMIT_ON = override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    RATELIMIT_ENABLE=True,
    STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
)

PLACEHOLDER = '— Select clinician —'


class EnumerationBase(InboxTestBase):
    def setUp(self):
        super().setUp()
        self.url = reverse('referral:get-institution-clinicians')
        self.client.force_login(self.clinician_a)

    def _get(self, inst_id):
        return self.client.get(self.url, {'to_institution': inst_id})

    def _make_clinicians(self, institution, count, prefix='bulk'):
        base = User.objects.filter(institution=institution).count() + 100
        for i in range(count):
            User.objects.create_user(
                username=f'{prefix}_{institution.pk}_{i:03d}', password='Testpass1!',
                first_name='Bulk', last_name=f'{prefix}{i:03d}',
                position='Medical Officer', mobile_primary=f'077{base + i:07d}',
                user_type=UserType.USER, institution=institution,
            )


@STATIC_OVERRIDE
class ClinicianEndpointTest(EnumerationBase):
    def test_c1_active_institution_lists_clinicians(self):
        resp = self._get(self.inst_b.pk)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn(PLACEHOLDER, html)
        self.assertIn(f'value="{self.clinician_b.pk}"', html)
        self.assertIn('Beta Clinician', html)

    def test_c2_inactive_institution_returns_placeholder_only(self):
        Institution.objects.filter(pk=self.inst_b.pk).update(is_active=False)
        html = self._get(self.inst_b.pk).content.decode()
        self.assertIn(PLACEHOLDER, html)
        self.assertNotIn('Beta Clinician', html)
        self.assertEqual(html.count('<option'), 1)

    def test_c3_unknown_institution_returns_placeholder_only(self):
        html = self._get(999999).content.decode()
        self.assertIn(PLACEHOLDER, html)
        self.assertEqual(html.count('<option'), 1)

    def test_c4_own_institution_rejected(self):
        html = self._get(self.inst_a.pk).content.decode()
        self.assertIn('Self-referral not permitted', html)
        self.assertNotIn('Alpha Clinician', html)

    def test_c6_large_institution_capped_at_100(self):
        self._make_clinicians(self.inst_b, 105)
        html = self._get(self.inst_b.pk).content.decode()
        # placeholder + notice + 100 clinicians
        self.assertEqual(html.count('<option'), 102)
        self.assertIn('<option value="" disabled>Showing first 100</option>', html)
        self.assertEqual(len(re.findall(r'<option value="\d+"', html)), 100)

    def test_c6_exactly_100_has_no_notice(self):
        # inst_b already has clinician_b
        self._make_clinicians(self.inst_b, 99)
        html = self._get(self.inst_b.pk).content.decode()
        self.assertNotIn('Showing first', html)
        self.assertEqual(len(re.findall(r'<option value="\d+"', html)), 100)

    def test_labels_are_escaped(self):
        User.objects.filter(pk=self.clinician_b.pk).update(first_name='<script>x</script>')
        html = self._get(self.inst_b.pk).content.decode()
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)


@RATELIMIT_ON
# One fixed window: the limiter counts per clock minute, which can end in mid-test.
@patch('django_ratelimit.core._get_window', new=lambda value, period: 0)
class ClinicianRateLimitTest(EnumerationBase):
    def setUp(self):
        cache.clear()
        super().setUp()

    def tearDown(self):
        cache.clear()

    def test_c5_rate_limit_returns_429(self):
        for _ in range(30):
            self.assertEqual(self._get(self.inst_b.pk).status_code, 200)
        self.assertEqual(self._get(self.inst_b.pk).status_code, 429)


@STATIC_OVERRIDE
class InboxPaginationTest(InboxTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.clinician_a)
        for i in range(30):
            ReferralSent.objects.create(
                from_institution=self.inst_a, to_institution=self.inst_b,
                institution=self.inst_a, patient=None,
                from_clinician=self.clinician_a, to_clinician=self.clinician_b,
                referral_uuid=uuid.uuid4(), initial_message='Bulk.',
                snapshot_data={'schema_version': 1, 'demographics': {'baby_name': f'Bulk {i:02d}'}},
                added_by=self.clinician_a, last_edit_by=self.clinician_a,
            )

    def test_i1_first_page_has_25_newest_and_total_count(self):
        resp = self.client.get(self.inbox_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context['threads']), 25)
        self.assertEqual(resp.context['thread_count'], 30)
        created = [t['created_at'] for t in resp.context['threads']]
        self.assertEqual(created, sorted(created, reverse=True))
        self.assertContains(resp, 'Next')
        self.assertContains(resp, '30 thread')

    def test_i1_second_page_has_remainder(self):
        resp = self.client.get(self.inbox_url, {'page': 2})
        self.assertEqual(len(resp.context['threads']), 5)
        self.assertEqual(resp.context['thread_count'], 30)
        first = self.client.get(self.inbox_url).context['threads']
        page1_uuids = {t['referral_uuid'] for t in first}
        page2_uuids = {t['referral_uuid'] for t in resp.context['threads']}
        self.assertFalse(page1_uuids & page2_uuids)

    def test_i2_bad_page_values_do_not_error(self):
        first_uuids = [t['referral_uuid'] for t in self.client.get(self.inbox_url).context['threads']]
        resp = self.client.get(self.inbox_url, {'page': 'abc'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([t['referral_uuid'] for t in resp.context['threads']], first_uuids)
        resp = self.client.get(self.inbox_url, {'page': 999})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['threads'].number, 2)
        self.assertEqual(len(resp.context['threads']), 5)

    def test_single_page_has_no_controls(self):
        ReferralSent.objects.all().delete()
        resp = self.client.get(self.inbox_url)
        self.assertNotContains(resp, 'Thread pages')
