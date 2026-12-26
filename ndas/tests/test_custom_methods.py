"""
ndas/tests/test_custom_methods.py

Regression tests for getPatientList(PtStatus.DX_NORMAL) — part of
spec-fix-medical-data-correctness.

The DX_NORMAL branch previously combined three Q objects with Python's
`and` operator instead of the ORM's `|`. Since `and` short-circuits on
truthy Q objects, only the last Q object (developmental_assessments)
survived, so patients with an abnormal GMA or HINE result but a normal
(or absent) developmental assessment were wrongly classified as
DX_NORMAL. The fix combines the Q objects with `|` (excluding anyone
abnormal in *any* of GMA/HINE/DA, per De Morgan's law) — `&` would only
exclude patients abnormal in all three simultaneously.
"""
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from ndas.custom_codes.custom_methods import (
    escape_excel_formula, escape_excel_row, get_ip_address, getPatientList,
)
from ndas.custom_codes.ndas_enums import PtStatus
from patients.models import Patient, GMAssessment
from video.models import Video

User = get_user_model()


class GetIpAddressTest(SimpleTestCase):
    """T4 (ADV-11, EDGE-07): the client must not be able to choose its IP."""

    def _ip(self, **meta):
        return get_ip_address(RequestFactory().get('/', **meta))

    def test_forged_headers_ignored_by_default(self):
        self.assertEqual(
            self._ip(REMOTE_ADDR='203.0.113.9', HTTP_X_FORWARDED_FOR='6.6.6.6',
                     HTTP_X_REAL_IP='6.6.6.6'),
            '203.0.113.9',
        )

    @override_settings(CLIENT_IP_META_KEY='HTTP_X_REAL_IP')
    def test_trusted_header_is_used(self):
        self.assertEqual(
            self._ip(REMOTE_ADDR='203.0.113.9', HTTP_X_REAL_IP=' 198.51.100.7 '),
            '198.51.100.7',
        )

    @override_settings(CLIENT_IP_META_KEY='HTTP_X_REAL_IP')
    def test_missing_or_invalid_trusted_header_falls_back(self):
        self.assertEqual(self._ip(REMOTE_ADDR='203.0.113.9'), '203.0.113.9')
        for value in ('../x', ''):
            with self.subTest(value=value):
                self.assertEqual(
                    self._ip(REMOTE_ADDR='203.0.113.9', HTTP_X_REAL_IP=value),
                    '203.0.113.9',
                )

    @override_settings(CLIENT_IP_META_KEY='HTTP_X_FORWARDED_FOR')
    def test_list_in_trusted_header_falls_back(self):
        self.assertEqual(
            self._ip(REMOTE_ADDR='203.0.113.9', HTTP_X_FORWARDED_FOR='6.6.6.6, 1.2.3.4'),
            '203.0.113.9',
        )

    def test_no_usable_address_warns_and_returns_sentinel(self):
        with self.assertLogs('ndas.custom_codes.custom_methods', 'WARNING') as logs:
            self.assertEqual(self._ip(REMOTE_ADDR=''), '0.0.0.0')
        self.assertIn('CLIENT_IP_META_KEY', logs.output[0])

    def test_ipv6(self):
        self.assertEqual(self._ip(REMOTE_ADDR='2001:db8::1'), '2001:db8::1')


class EscapeExcelFormulaTest(TestCase):
    """
    Regression tests for escape_excel_formula/escape_excel_row — part of
    spec-fix-sanitization-xss-and-formula-injection.

    openpyxl marks any string cell starting with =, +, -, or @ as a live
    formula. Free-text fields exported to Excel (patient names, problem
    notes, etc.) are user-controlled, so without escaping, a value like
    '=HYPERLINK("http://evil/",A1)' becomes a live formula for whoever
    opens the exported file (formula/DDE injection).
    """

    def test_leading_equals_is_escaped(self):
        result = escape_excel_formula('=HYPERLINK("http://evil/",A1)')
        self.assertTrue(result.startswith("'="))

    def test_leading_plus_is_escaped(self):
        result = escape_excel_formula('+1+1')
        self.assertTrue(result.startswith("'+"))

    def test_leading_minus_is_escaped(self):
        result = escape_excel_formula('-1+1')
        self.assertTrue(result.startswith("'-"))

    def test_leading_at_is_escaped(self):
        result = escape_excel_formula('@SUM(1,1)')
        self.assertTrue(result.startswith("'@"))

    def test_leading_tab_is_escaped(self):
        result = escape_excel_formula('\t=1+1')
        self.assertTrue(result.startswith("'\t"))

    def test_leading_carriage_return_is_escaped(self):
        result = escape_excel_formula('\r=1+1')
        self.assertTrue(result.startswith("'\r"))

    def test_ordinary_string_is_unchanged(self):
        result = escape_excel_formula('Baby Alpha')
        self.assertEqual(result, 'Baby Alpha')

    def test_none_is_unchanged(self):
        self.assertIsNone(escape_excel_formula(None))

    def test_non_string_values_are_unchanged(self):
        self.assertEqual(escape_excel_formula(42), 42)
        self.assertEqual(escape_excel_formula(True), True)

    def test_escape_excel_row_escapes_only_dangerous_cells(self):
        row = ['=cmd|calc', 42, 'Normal Name', None, '@evil']
        result = escape_excel_row(row)
        self.assertEqual(result[0], "'=cmd|calc")
        self.assertEqual(result[1], 42)
        self.assertEqual(result[2], 'Normal Name')
        self.assertIsNone(result[3])
        self.assertEqual(result[4], "'@evil")


class GetPatientListDxNormalTest(TestCase):
    """Regression tests for the DX_NORMAL branch's Q-object short-circuit fix."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='cm_user',
            password='Testpass1!',
            email='cm_user@example.com',
            is_staff=True,
        )

    def _make_patient(self, bht):
        return Patient.objects.create(
            bht=bht,
            baby_name=f'Baby {bht}',
            mother_name='Test Mother',
            gender='Male',
            dob_tob=timezone.now() - timezone.timedelta(days=200),
            mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=34,
            tp_mobile='0771234567',
            added_by=self.user,
        )

    def test_abnormal_gma_with_normal_da_excluded_from_dx_normal(self):
        """
        A patient with an abnormal GMA diagnosis and an otherwise-normal
        developmental assessment must NOT appear in DX_NORMAL — the
        pre-fix short-circuit bug wrongly included such patients because
        only the (normal) DA condition was actually evaluated.
        """
        patient = self._make_patient('BHT-CM-001')
        video = Video.objects.create(
            patient=patient,
            title='CM Test Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        GMAssessment.objects.create(
            patient=patient,
            video_file=video,
            date_of_assessment=timezone.now(),
            diagnosis_conclusion='ABNORMAL',
            added_by=self.user,
        )
        # Otherwise-normal developmental assessment: no domain age ranges
        # set, so DevelopmentalAssessment.is_normal (and thus is_dx_normal,
        # auto-computed on save()) evaluates to True.
        patient.developmental_assessments.create(
            date_of_assessment=timezone.now(),
            assessment_done_by='Dr. Test',
            added_by=self.user,
        )

        result_ids = list(
            getPatientList(PtStatus.DX_NORMAL).values_list('id', flat=True)
        )

        self.assertNotIn(patient.id, result_ids)

    def test_abnormal_hine_with_normal_da_excluded_from_dx_normal(self):
        """
        A patient with an abnormal HINE score (and an otherwise-normal GMA/DA)
        must NOT appear in DX_NORMAL — covers the HINE-abnormal leg of the
        original `and`-short-circuit bug independently of the GMA-abnormal
        leg (the pre-fix bug only ever evaluated the DA condition, so either
        abnormal leg alone would have been wrongly included).
        """
        patient = self._make_patient('BHT-CM-003')
        Video.objects.create(
            patient=patient,
            title='CM HINE Test Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        patient.hine_assessments.create(
            date_of_assessment=timezone.now(),
            score=50,  # < 73: abnormal per HINEAssessment.is_normal
            assessment_done_by='Dr. Test',
            added_by=self.user,
        )
        patient.developmental_assessments.create(
            date_of_assessment=timezone.now(),
            assessment_done_by='Dr. Test',
            added_by=self.user,
        )

        result_ids = list(
            getPatientList(PtStatus.DX_NORMAL).values_list('id', flat=True)
        )

        self.assertNotIn(patient.id, result_ids)

    def test_video_alone_is_not_a_normal_diagnosis(self):
        """A video that nobody assessed says nothing; a normal GMA of it does."""
        patient = self._make_patient('BHT-CM-002')
        video = Video.objects.create(
            patient=patient,
            title='CM Normal Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        self.assertNotIn(patient, getPatientList(PtStatus.DX_NORMAL))

        GMAssessment.objects.create(
            patient=patient,
            video_file=video,
            date_of_assessment=timezone.now(),
            diagnosis_conclusion='NORMAL',
            added_by=self.user,
        )
        self.assertIn(patient, getPatientList(PtStatus.DX_NORMAL))


class CalculateAgeStringTest(SimpleTestCase):
    """T23: calendar-based months/years; never "12 months"."""

    def age(self, start, end, fmt="medical"):
        from datetime import date
        from ndas.custom_codes.custom_methods import calculate_age_string
        return calculate_age_string(date(*start), date(*end), fmt)

    def test_days_and_weeks_unchanged(self):
        self.assertEqual(self.age((2023, 1, 1), (2023, 1, 1)), "0 days")
        self.assertEqual(self.age((2023, 1, 1), (2023, 1, 5)), "4 days")
        self.assertEqual(self.age((2023, 1, 1), (2023, 1, 15)), "2 weeks")
        self.assertEqual(self.age((2023, 1, 1), (2023, 1, 18)), "2 weeks and 3 days")

    def test_just_under_a_year_is_not_twelve_months(self):
        for end in ((2023, 12, 27), (2023, 12, 31)):
            result = self.age((2023, 1, 1), end)
            self.assertNotIn("12 month", result)
            self.assertTrue(result.startswith("11 months"), result)

    def test_exact_year(self):
        self.assertEqual(self.age((2023, 1, 1), (2024, 1, 1)), "1 year")

    def test_year_plus_months_never_twelve(self):
        self.assertEqual(self.age((2023, 1, 1), (2024, 2, 15)), "1 year and 1 month")
        result = self.age((2023, 1, 1), (2024, 12, 31))
        self.assertEqual(result, "1 year and 11 months")

    def test_calendar_month(self):
        self.assertEqual(self.age((2023, 2, 1), (2023, 3, 1)), "1 month")

    def test_leap_year(self):
        self.assertEqual(self.age((2024, 2, 29), (2025, 2, 28)), "1 year")  # Feb 29 anniversary falls on Feb 28
        self.assertEqual(self.age((2024, 1, 1), (2025, 1, 1)), "1 year")

    def test_simple_format(self):
        self.assertEqual(self.age((2023, 1, 1), (2024, 6, 1), "simple"), "1 year")

    def test_invalid(self):
        self.assertEqual(self.age((2023, 1, 5), (2023, 1, 1)), "Invalid: End date before start date")


class VideoAgeDatesTest(SimpleTestCase):
    """T22: local dates and missing dob_tob guard."""

    def make(self, dob, recorded):
        from types import SimpleNamespace
        video = Video(recorded_on=recorded)
        video._state.fields_cache["patient"] = SimpleNamespace(dob_tob=dob)
        return video

    def test_missing_dob_returns_none(self):
        v = self.make(None, timezone.now())
        self.assertIsNone(v.age_on_recording)

    def test_uses_local_date_not_utc(self):
        from datetime import datetime, timezone as dt_tz
        # 20:00 UTC on 1 Jan is already 2 Jan in Asia/Colombo (UTC+5:30).
        dob = datetime(2023, 1, 1, 20, 0, tzinfo=dt_tz.utc)
        rec = datetime(2023, 1, 3, 1, 0, tzinfo=dt_tz.utc)  # 3 Jan local 06:30
        self.assertEqual(self.make(dob, rec).age_on_recording, "1 day")


class InstitutionScopeFailClosedTest(TestCase):
    """GAP-06: institution_scope must fail closed, not return {}."""

    def _request(self, user, institution=None):
        request = RequestFactory().get('/')
        request.user = user
        request.institution = institution
        return request

    def test_non_superuser_with_institution_but_no_context_denied(self):
        from django.core.exceptions import PermissionDenied
        from institution.models import Institution
        from ndas.custom_codes.custom_methods import get_scoped_institution, institution_scope
        inst = Institution.objects.create(name='Scope Hosp', slug='scope-hosp')
        user = User.objects.create_user(username='scoped', password='x', institution=inst)
        request = self._request(user, None)
        with self.assertRaises(PermissionDenied):
            institution_scope(request)
        with self.assertRaises(PermissionDenied):
            get_scoped_institution(request)

    def test_phase_1_flag_off_never_raises_and_does_not_scope(self):
        """EDGE-14: with the flag off nothing sets request.institution, so there is nothing to deny."""
        from django.test import override_settings
        from institution.models import Institution
        from ndas.custom_codes.custom_methods import get_scoped_institution, institution_scope
        inst = Institution.objects.create(name='Scope Hosp P1', slug='scope-hosp-p1')
        user = User.objects.create_user(username='scoped_p1', password='x', institution=inst)
        with override_settings(MULTI_INSTITUTION_ENABLED=False):
            request = self._request(user, None)
            self.assertIsNone(get_scoped_institution(request))
            self.assertEqual(institution_scope(request), {})

    def test_converted_views_fail_closed_without_context(self):
        """EDGE-14: a view that used to read request.institution directly now denies, not unfilters."""
        from django.core.exceptions import PermissionDenied
        from institution.models import Institution
        from problemlist.views import problem_manager, problem_analysis_patients
        inst = Institution.objects.create(name='Scope Hosp V', slug='scope-hosp-v')
        user = User.objects.create_user(username='scoped_v', password='x', institution=inst)
        request = self._request(user, None)
        with self.assertRaises(PermissionDenied):
            problem_manager(request, '1')
        with self.assertRaises(PermissionDenied):
            problem_analysis_patients(request)

    def test_superuser_without_context_gets_empty_scope(self):
        from ndas.custom_codes.custom_methods import institution_scope
        admin = User.objects.create_superuser(username='scope_admin', password='x', email='sa@t.com')
        self.assertEqual(institution_scope(self._request(admin, None)), {})

    def test_non_superuser_with_context_is_scoped(self):
        from institution.models import Institution
        from ndas.custom_codes.custom_methods import institution_scope
        inst = Institution.objects.create(name='Scope Hosp2', slug='scope-hosp2')
        user = User.objects.create_user(username='scoped2', password='x', institution=inst)
        self.assertEqual(
            institution_scope(self._request(user, inst)), {'patient__institution': inst}
        )
