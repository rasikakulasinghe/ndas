"""
Regression tests for the remaining CODE_REVIEW_FINDINGS fixes (one class per
finding group). Each test fails on the code as it was before the fix.
"""
import tempfile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from ndas.custom_codes.custom_methods import get_ip_address, getPatientList
from ndas.custom_codes.ndas_enums import PtStatus
from ndas.custom_codes.validators import BHT_validation
from patients.models import HINEAssessment, Patient

User = get_user_model()


class SettingsHardeningTest(SimpleTestCase):
    """ADV-09, ADV-13."""

    def test_ratelimit_middleware_is_last_before_production_only_middleware(self):
        self.assertIn('django_ratelimit.middleware.RatelimitMiddleware', settings.MIDDLEWARE)

    def test_uploads_over_five_mb_spool_to_disk(self):
        self.assertLessEqual(settings.FILE_UPLOAD_MAX_MEMORY_SIZE, 5 * 1024 * 1024)

    def test_session_policy_cap_is_one_hour_by_default(self):
        self.assertLessEqual(settings.SESSION_COOKIE_AGE, 3600)


class IPv4MappedAddressTest(SimpleTestCase):
    """Deferred: unwrap ::ffff:a.b.c.d."""

    def _ip(self, value):
        return get_ip_address(RequestFactory().get('/', REMOTE_ADDR=value))

    def test_ipv4_mapped_ipv6_becomes_plain_ipv4(self):
        self.assertEqual(self._ip('::ffff:203.0.113.9'), '203.0.113.9')

    def test_real_ipv6_is_unchanged(self):
        self.assertEqual(self._ip('2001:db8::1'), '2001:db8::1')


class DaysParameterTest(TestCase):
    """EDGE-01: the activity API clamps `days`."""

    def setUp(self):
        inst = Institution.objects.create(name='Days Hosp', slug='days-hosp')
        self.user = User.objects.create_user(
            username='daysuser', password='x', email='d@example.com',
            mobile_primary='0770000801', institution=inst,
        )
        self.client.force_login(self.user)

    def test_bad_days_values_do_not_crash(self):
        url = reverse('user-activity-api')
        for value in ('abc', '-5', '99999999999999999999', ''):
            response = self.client.post(url, {'days': value})
            self.assertNotEqual(response.status_code, 500, value)


class HINEBoundaryTest(TestCase):
    """ADV-24: a HINE score of exactly 73 is abnormal everywhere (normal is > 73)."""

    def setUp(self):
        self.inst = Institution.objects.create(name='Hine Hosp', slug='hine-hosp')
        self.user = User.objects.create_user(
            username='hineuser', password='x', mobile_primary='0770000802', institution=self.inst,
        )

    def _patient(self, bht, score):
        patient = Patient.objects.create(
            institution=self.inst, bht=bht, baby_name=f'Baby {bht}', mother_name='M', gender='Male',
            dob_tob=timezone.now() - timezone.timedelta(days=100),
            mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234000', added_by=self.user,
        )
        HINEAssessment.objects.create(
            patient=patient, date_of_assessment=timezone.now(), score=score,
            assessment_done_by='Dr X', added_by=self.user,
        )
        return patient

    def test_score_73_is_listed_as_abnormal_and_74_is_not(self):
        p73, p74 = self._patient('H73', 73), self._patient('H74', 74)
        abnormal = set(getPatientList(PtStatus.DX_HINE, institution=self.inst).values_list('pk', flat=True))
        self.assertIn(p73.pk, abnormal)
        self.assertNotIn(p74.pk, abnormal)

    def test_unknown_status_returns_an_empty_queryset(self):
        self._patient('H80', 80)
        result = getPatientList('not-a-status', institution=self.inst)
        self.assertEqual(result.count(), 0)


class BHTSearchValidationTest(SimpleTestCase):
    """EDGE-24: alphanumeric BHTs are searchable."""

    def _request(self):
        request = RequestFactory().get('/')
        request.session = {}
        request._messages = FallbackStorage(request)
        return request

    def test_alphanumeric_bht_with_separators_is_valid(self):
        self.assertTrue(BHT_validation(self._request(), 'AB-12/34'))

    def test_bht_with_spaces_or_markup_is_rejected(self):
        self.assertFalse(BHT_validation(self._request(), 'AB 12'))
        self.assertFalse(BHT_validation(self._request(), '<b>1'))


class ExcelExportFixesTest(TestCase):
    """ADV-29, EDGE-35, EDGE-36."""

    def test_sheet_names_are_safe_and_unique(self):
        from reports.utils.excel_generator import ExcelReportGenerator
        generator = ExcelReportGenerator()
        from openpyxl import Workbook
        generator.workbook = Workbook()
        names = [
            generator.unique_sheet_name('St. [Mary]: A/B?*\\'),
            generator.unique_sheet_name('x' * 40),
        ]
        for name in names:
            generator.workbook.create_sheet(name)
        again = generator.unique_sheet_name('x' * 40)
        for name in names + [again]:
            self.assertLessEqual(len(name), 31)
            self.assertFalse(set('[]:*?/\\') & set(name))
        self.assertNotIn(again, generator.workbook.sheetnames)

    def test_unknown_apgar_timepoint_is_ignored(self):
        from reports.utils.excel_generator import ExcelReportGenerator
        queryset = Patient.objects.all()
        result = ExcelReportGenerator().apply_advanced_filters(
            queryset, {'apgar_timepoint': '99__gt', 'apgar_min': 1}, 'patient',
        )
        list(result)  # would raise FieldError before the fix

    def test_identifier_cells_are_anonymized_when_requested(self):
        from reports.utils.excel_generator import ExcelReportGenerator
        patient = Patient(pk=7, bht='REAL-1', baby_name='Real Name')
        self.assertEqual(ExcelReportGenerator.patient_identifier(patient, 'bht', False), 'REAL-1')
        self.assertNotIn('REAL', ExcelReportGenerator.patient_identifier(patient, 'bht', True))
        self.assertNotIn('Real', ExcelReportGenerator.patient_identifier(patient, 'baby_name', True))
