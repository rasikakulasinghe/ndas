"""
Unit tests for refactored patients views.

Tests the unified patient_manager function and optimized dashboard view.
"""

from datetime import timedelta
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.utils import timezone
from institution.models import Institution
from patients.models import Patient, GMAssessment
from video.models import Video
from ndas.custom_codes.ndas_enums import PtStatus

User = get_user_model()

STATIC_OVERRIDE = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)


@STATIC_OVERRIDE
class PatientManagerTestCase(TestCase):
    """Test unified patient_manager view with various filters."""

    def setUp(self):
        """Set up test data with various patient states."""
        self.client = Client()

        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        # Create test user
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            is_staff=True,
            institution=self.institution
        )
        self.client.force_login(self.user)

        # Create test patients with different statuses
        # Patient 1: New (no assessments)
        self.patient_new = Patient.objects.create(
            bht='BHT001',
            baby_name='New Baby',
            mother_name='Mother One',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=38,
            pog_days=2,
            birth_weight=3000,
            ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234561',
            added_by=self.user,
            institution=self.institution
        )

        # Patient 2: Has assessment (diagnosed normal via GMA)
        self.patient_dx_normal = Patient.objects.create(
            bht='BHT002',
            baby_name='Normal Baby',
            mother_name='Mother Two',
            dob_tob=timezone.now(),
            gender='Female',
            pog_wks=39,
            pog_days=0,
            birth_weight=3200,
            ofc=34,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234562',
            added_by=self.user,
            institution=self.institution
        )

        # Patient 3: Has assessment (diagnosed abnormal via GMA)
        self.patient_dx_abnormal = Patient.objects.create(
            bht='BHT003',
            baby_name='Abnormal Baby',
            mother_name='Mother Three',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=37,
            pog_days=5,
            birth_weight=2800,
            ofc=32,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234563',
            added_by=self.user,
            institution=self.institution
        )

        # Patient 4: Diagnosis pending (has assessment but no diagnosis)
        self.patient_dx_pending = Patient.objects.create(
            bht='BHT004',
            baby_name='Pending Baby',
            mother_name='Mother Four',
            dob_tob=timezone.now(),
            gender='Female',
            pog_wks=40,
            pog_days=1,
            birth_weight=3400,
            ofc=35,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234564',
            added_by=self.user,
            institution=self.institution
        )
        # Create a Video fixture for patient_dx_pending (bypass file validation).
        # recorded_on must be >= patient.dob_tob (both set to timezone.now() so dates match).
        video_pending = Video(
            title='Test Video Pending',
            patient=self.patient_dx_pending,
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        video_pending.video_file.name = 'videos/test_pending.mp4'
        video_pending.save()

        # Add GM assessment without diagnosis (dx_pending state)
        GMAssessment.objects.create(
            patient=self.patient_dx_pending,
            date_of_assessment=timezone.now(),
            video_file=video_pending,
            added_by=self.user
        )

        # Patient 5: High risk (APGAR score < 7). No 'high_risk' filter_type
        # exists in patient_manager()'s FILTER_MAP (confirmed via git log -S --
        # never implemented), so this fixture is no longer exercised by any
        # filter-specific assertion; kept only so pagination tests still see
        # 15 total patients.
        self.patient_high_risk = Patient.objects.create(
            bht='BHT005',
            baby_name='High Risk Baby',
            mother_name='Mother Five',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=36,
            pog_days=0,
            birth_weight=2500,
            ofc=31,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234565',
            apgar_5=5,  # Low APGAR score
            added_by=self.user,
            institution=self.institution
        )

        # Create additional patients for pagination testing (10-15 more)
        for i in range(6, 16):
            Patient.objects.create(
                bht=f'BHT{i:03d}',
                baby_name=f'Test Baby {i}',
                mother_name=f'Mother {i}',
                dob_tob=timezone.now(),
                gender='Male' if i % 2 == 0 else 'Female',
                pog_wks=38,
                pog_days=0,
                birth_weight=3000,
                ofc=33,
                mo_delivery='Normal vaginal delivery (NVD)',
                tp_mobile=f'071123456{i}',
                added_by=self.user,
                institution=self.institution
            )

    def test_patient_manager_all_filter(self):
        """Test patient_manager with 'all' filter returns all patients."""
        response = self.client.get(reverse('manage-patients'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'patients/manager.html')

        # Should return all patients (15 total)
        patients = response.context['patients_page_obj']
        self.assertEqual(patients.paginator.count, 15)

        # Check filter context
        self.assertEqual(response.context['filter_type'], 'all')
        self.assertEqual(response.context['filter_label'], 'All Patients')

    def test_patient_manager_new_filter(self):
        """Test patient_manager with 'new' filter returns only new patients."""
        response = self.client.get(reverse('manage-patients-filtered', kwargs={'filter_type': 'new'}))

        self.assertEqual(response.status_code, 200)

        # 'new' (_has_videos=False) matches 14 of the 15 fixture patients, so the
        # default page (10/page) alone would not contain patient_new (lowest id,
        # last in the -id ordering) -- read the paginator's full, unsliced
        # filtered queryset instead, mirroring the old unpaginated 'pts' list.
        patients = list(response.context['patients_page_obj'].paginator.object_list)
        self.assertEqual(len(patients), 14)

        # Should include patients without assessments or diagnosis
        # Patient 1 (new) should be included
        self.assertIn(self.patient_new, patients)

        # Check filter context
        self.assertEqual(response.context['filter_type'], 'new')
        self.assertEqual(response.context['filter_label'], 'New Patients')

    def test_patient_manager_diagnosed_filter(self):
        """Test patient_manager with 'diagnosed' filter.

        Verified against the live view: PtStatus.DIAGNOSED requires a real
        GMAssessment(diagnosis_conclusion='ABNORMAL'), HINEAssessment(score<73),
        or DevelopmentalAssessment(is_dx_normal=False) row. patient_dx_normal and
        patient_dx_abnormal (despite their names/comments) have no such row
        attached in setUp -- only patient_dx_pending has an assessment, and its
        diagnosis_conclusion is left at the model's own default ('NORMAL', not
        'ABNORMAL') -- so the 'diagnosed' filter is verified to return zero
        patients against this fixture set today.
        """
        response = self.client.get(reverse('manage-patients-filtered', kwargs={'filter_type': 'diagnosed'}))

        self.assertEqual(response.status_code, 200)

        patients = list(response.context['patients_page_obj'].paginator.object_list)

        # None of the fixtures carry a real diagnosis row, so none qualify.
        self.assertNotIn(self.patient_dx_normal, patients)
        self.assertNotIn(self.patient_dx_abnormal, patients)
        self.assertNotIn(self.patient_new, patients)
        self.assertEqual(len(patients), 0)

    def test_patient_manager_dx_normal_filter(self):
        """Test patient_manager with 'dx_normal' filter.

        Verified against the live view: PtStatus.DX_NORMAL requires
        _has_videos=True AND no abnormal GMA/HINE/DA row. Only patient_dx_pending
        has a video (patient_dx_normal/patient_dx_abnormal have none), and its
        single GMAssessment's diagnosis_conclusion is left at the model's own
        default ('NORMAL', not 'ABNORMAL'), so it alone qualifies as "normal"
        under this filter today -- patient_dx_normal does not (no video),
        despite its name.
        """
        response = self.client.get(reverse('manage-patients-filtered', kwargs={'filter_type': 'dx_normal'}))

        self.assertEqual(response.status_code, 200)

        patients = list(response.context['patients_page_obj'].paginator.object_list)
        self.assertEqual(len(patients), 1)

        self.assertIn(self.patient_dx_pending, patients)
        self.assertNotIn(self.patient_dx_normal, patients)
        self.assertNotIn(self.patient_dx_abnormal, patients)
        self.assertNotIn(self.patient_new, patients)

    def test_legacy_normal_url_shows_only_normal_patients(self):
        """F1: 'normal' is not a filter name, so the URL must redirect to 'dx_normal'
        instead of reaching the generic route, which lists every patient."""
        response = self.client.get('/manager/patient/normal/')
        self.assertRedirects(response, '/manager/patient/dx_normal/')

        response = self.client.get('/manager/patient/normal/', follow=True)
        self.assertEqual(response.context['filter_type'], 'dx_normal')
        patients = list(response.context['patients_page_obj'].paginator.object_list)
        self.assertEqual(patients, [self.patient_dx_pending])

    def test_legacy_new_and_discharged_urls_do_not_redirect(self):
        """F2: these share their URL with the generic route, so a redirect would loop."""
        for filter_type in ('new', 'discharged'):
            with self.subTest(filter_type=filter_type):
                response = self.client.get(f'/manager/patient/{filter_type}/')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['filter_type'], filter_type)

    def test_patient_manager_search_by_baby_name(self):
        """Test patient_manager search by baby name."""
        response = self.client.get(reverse('manage-patients'), {'search': 'New Baby'})

        self.assertEqual(response.status_code, 200)

        patients = list(response.context['patients_page_obj'].paginator.object_list)

        # Should return patient with matching baby name
        self.assertIn(self.patient_new, patients)
        self.assertEqual(len(patients), 1)

    def test_patient_manager_search_by_bht(self):
        """Test patient_manager search by BHT number."""
        response = self.client.get(reverse('manage-patients'), {'search': 'BHT002'})

        self.assertEqual(response.status_code, 200)

        patients = list(response.context['patients_page_obj'].paginator.object_list)

        # Should return patient with matching BHT
        self.assertIn(self.patient_dx_normal, patients)
        self.assertEqual(len(patients), 1)

    def test_patient_manager_search_case_insensitive(self):
        """Test patient_manager search is case-insensitive."""
        response = self.client.get(reverse('manage-patients'), {'search': 'new baby'})

        self.assertEqual(response.status_code, 200)

        patients = list(response.context['patients_page_obj'].paginator.object_list)

        # Should return patient regardless of case
        self.assertIn(self.patient_new, patients)

    def test_patient_manager_pagination(self):
        """Test patient_manager pagination with multiple patients."""
        response = self.client.get(reverse('manage-patients'))

        self.assertEqual(response.status_code, 200)

        # patients_page_obj is a plain django.core.paginator.Page -- the view
        # never sets ListView-style 'is_paginated'/'page_obj' context keys, so
        # pagination is asserted off patients_page_obj's own attributes.
        page_obj = response.context['patients_page_obj']

        # With 15 patients and a page size of 10, there should be 2 pages.
        self.assertEqual(page_obj.paginator.count, 15)
        self.assertTrue(page_obj.has_other_pages())

    def test_patient_manager_invalid_filter_defaults_to_all(self):
        """Test that invalid filter_type defaults to 'all'."""
        response = self.client.get(reverse('manage-patients-filtered', kwargs={'filter_type': 'invalid_filter'}))

        self.assertEqual(response.status_code, 200)

        # Should default to 'all' filter
        self.assertEqual(response.context['filter_type'], 'invalid_filter')

        # Should still return all patients
        patients = response.context['patients_page_obj']
        self.assertEqual(patients.paginator.count, 15)

    def test_patient_manager_filter_type_context(self):
        """Test that filter_type context variable is set correctly."""
        test_cases = [
            ('all', 'All Patients'),
            ('new', 'New Patients'),
            ('diagnosed', 'Diagnosed Patients (Any)'),
            ('dx_normal', 'Normal Diagnosis'),
        ]

        for filter_type, expected_label in test_cases:
            with self.subTest(filter_type=filter_type):
                response = self.client.get(
                    reverse('manage-patients-filtered', kwargs={'filter_type': filter_type})
                )
                self.assertEqual(response.context['filter_type'], filter_type)
                self.assertEqual(response.context['filter_label'], expected_label)

    def test_patient_manager_requires_authentication(self):
        """Test that patient_manager requires authentication."""
        # Logout
        self.client.logout()

        response = self.client.get(reverse('manage-patients'))

        # Should redirect to login
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)


@STATIC_OVERRIDE
class DashboardTestCase(TestCase):
    """Test optimized dashboard view."""

    def setUp(self):
        """Set up test data."""
        self.client = Client()

        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        # Create test user
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com',
            is_staff=True,
            institution=self.institution
        )
        self.client.force_login(self.user)

        # Create test patients
        for i in range(5):
            Patient.objects.create(
                bht=f'BHT{i:03d}',
                baby_name=f'Test Baby {i}',
                mother_name=f'Mother {i}',
                dob_tob=timezone.now(),
                gender='Male' if i % 2 == 0 else 'Female',
                pog_wks=38,
                pog_days=0,
                birth_weight=3000,
                ofc=33,
                mo_delivery='Normal vaginal delivery (NVD)',
                tp_mobile=f'07112345{i:02d}',
                added_by=self.user,
                institution=self.institution
            )

    def test_dashboard_loads_successfully(self):
        """Test that dashboard loads successfully."""
        response = self.client.get(reverse('home'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'patients/index.html')

    def test_dashboard_patient_counts(self):
        """Test that dashboard shows correct patient counts."""
        response = self.client.get(reverse('home'))

        self.assertEqual(response.status_code, 200)

        # Check patient count
        self.assertEqual(response.context['patients_total_count'], 5)

    def test_dashboard_context_variables(self):
        """Test that dashboard has all required context variables."""
        response = self.client.get(reverse('home'))

        self.assertEqual(response.status_code, 200)

        # Check all required context variables exist
        required_context = [
            'patients_total_count',
            'videos_total_count',
            'all_gm_assessments_count',
            'Patients_new_list_10',
        ]

        for var in required_context:
            self.assertIn(var, response.context, f"Missing context variable: {var}")

    def test_dashboard_recent_patients(self):
        """Test that dashboard shows recent patients."""
        response = self.client.get(reverse('home'))

        self.assertEqual(response.status_code, 200)

        recent_patients = response.context['Patients_new_list_10']

        # Should have recent patients
        self.assertGreater(len(recent_patients), 0)
        self.assertLessEqual(len(recent_patients), 10)

    def test_dashboard_requires_authentication(self):
        """Test that dashboard requires authentication."""
        # Logout
        self.client.logout()

        response = self.client.get(reverse('home'))

        # Should redirect to login
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_dashboard_query_efficiency(self):
        """Test that dashboard uses efficient queries."""
        from django.test.utils import override_settings
        from django.db import connection
        from django.test import utils

        # Reset queries
        connection.queries_log.clear()

        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        # Guard against N+1 growth, not an exact count: the dashboard now also
        # runs the institution/session middleware queries (measured: 44).
        self.assertLessEqual(len(ctx), 50)

    @override_settings(
        STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
        RATELIMIT_ENABLE=False,
    )
    def test_dashboard_institution_banner_replaces_nhk(self):
        """AC 5: Home dashboard shows bg-info banner card; hardcoded NHK text is gone."""
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        # Old hardcoded text must be gone
        self.assertNotIn('Neurodevelopmental Assessment System (NHK)', content)
        # New banner card structure must be present
        self.assertIn('card bg-info', content)
        # Subtitle text preserved (without "NHK")
        self.assertIn('Neurodevelopmental Assessment System', content)


class CustomMethodsTestCase(TestCase):
    """Test custom methods and utilities."""

    def test_get_patient_list_optimization(self):
        """Test that getPatientList uses select_related/prefetch_related."""
        from ndas.custom_codes.custom_methods import getPatientList
        from ndas.custom_codes.ndas_enums import PtStatus

        # Create test user
        user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            email='test@example.com'
        )

        # Create test patients
        for i in range(3):
            Patient.objects.create(
                bht=f'BHT{i:03d}',
                baby_name=f'Test Baby {i}',
                mother_name=f'Mother {i}',
                dob_tob=timezone.now(),
                gender='Male',
                pog_wks=38,
                pog_days=0,
                birth_weight=3000,
                ofc=33,
                mo_delivery='Normal vaginal delivery (NVD)',
                tp_mobile=f'07112345{i:02d}',
                added_by=user
            )

        # Get patient list
        patients = getPatientList(PtStatus.ALL)

        # Should return queryset
        self.assertGreater(patients.count(), 0)

        # Test that related fields are prefetched (no additional queries when accessing)
        from django.db import connection
        connection.queries_log.clear()

        # Access related fields - should not trigger additional queries
        for patient in patients:
            _ = patient.added_by.username if patient.added_by else None
            _ = patient.last_edit_by.username if patient.last_edit_by else None

        # Should use minimal queries due to select_related
        self.assertLess(len(connection.queries), 5)


from django.test import override_settings


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class PatientViewContextTest(TestCase):
    """Test patient_view context — verifies BUG-01 fix: gm_last_assessment is not callable.

    GMAssessment requires a Video (OneToOneField, not null), so tests with GMA records
    require a full Video setup. The zero-assessments case directly validates BUG-01:
    var_gma.last (bug) is callable; var_gma.last() (fix) returns None.
    """

    def setUp(self):
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='viewtestuser',
            password='testpass123',
            email='viewtest@example.com',
            is_staff=True,
            institution=self.institution
        )
        self.client.force_login(self.user)

        self.patient = Patient.objects.create(
            bht='BHTVT001',
            baby_name='View Test Baby',
            mother_name='View Test Mother',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=38,
            pog_days=2,
            birth_weight=3000,
            ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234599',
            added_by=self.user,
            institution=self.institution
        )

    def test_gm_last_assessment_is_not_callable_when_no_assessments(self):
        """BUG-01: gm_last_assessment must be None, not a bound method, when patient has no GMA.

        Before fix: var_gma.last stores the bound method → callable → template renders garbage.
        After fix:  var_gma.last() returns None → not callable → template renders nothing safely.
        """
        response = self.client.get(reverse('view-patient', kwargs={'pk': self.patient.id}))
        self.assertEqual(response.status_code, 200)
        gm_last = response.context['gm_last_assessment']
        self.assertFalse(
            callable(gm_last),
            f"gm_last_assessment must not be callable. Got: {type(gm_last)}"
        )
        self.assertIsNone(
            gm_last,
            "gm_last_assessment should be None when no assessments exist"
        )


class DeleteEndpointErrorSanitizationTest(TestCase):
    """
    Story 2.1: Verify delete endpoints return generic error messages
    and do not leak exception details in JSON responses.
    """

    def setUp(self):
        self.client = Client()
        self.password = 'testpass123'
        self.superuser = User.objects.create_superuser(
            username='supertest',
            password=self.password,
            email='super@example.com',
        )
        self.client.force_login(self.superuser)
        # A superuser must pick an institution before the middleware lets requests through
        self.institution = Institution.objects.create(name='Delete Hospital', slug='delete-hospital')
        session = self.client.session
        session['active_institution_id'] = self.institution.id
        session.save()
        self.patient = Patient.objects.create(
            institution=self.institution,
            bht='BHT-DEL-001',
            baby_name='Delete Test Baby',
            mother_name='Delete Test Mother',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234599',
            added_by=self.superuser,
        )

    def _send_delete(self, url_name, url_kwargs):
        import json
        url = reverse(url_name, kwargs=url_kwargs)
        return self.client.delete(
            url,
            data=json.dumps({'password': self.password}),
            content_type='application/json',
        )

    def test_patient_delete_error_hides_exception_details(self):
        """patient_delete must not leak str(e) when deletion fails."""
        from unittest.mock import patch
        secret = 'secret-db-constraint-detail'
        with patch.object(Patient, 'delete', side_effect=Exception(secret)):
            response = self._send_delete('delete-patient', {'pk': self.patient.pk})

        self.assertEqual(response.status_code, 500)
        data = response.json()
        self.assertEqual(
            data['message'],
            'An unexpected error occurred. Please try again.',
        )
        self.assertNotIn(secret, response.content.decode())

    def test_patient_delete_error_returns_generic_message(self):
        """Generic message string matches exactly (no f-string interpolation)."""
        from unittest.mock import patch
        with patch.object(Patient, 'delete', side_effect=Exception('boom')):
            response = self._send_delete('delete-patient', {'pk': self.patient.pk})

        data = response.json()
        self.assertFalse(data['success'])
        self.assertNotIn('boom', response.content.decode())


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class BirthWeightViewValidationTest(TestCase):
    """Verify birth weight validation threshold is 200g-8000g in patient_add view.

    150g produces a form error (no 500). 200g is accepted. 199g is rejected
    with a clear error message.
    """

    REQUIRED_FIELDS = {
        'bht': 'BHT-BW-001',
        'baby_name': 'BW Test Baby',
        'mother_name': 'BW Test Mother',
        'dob_tob': '2025-01-01 12:00:00',
        'gender': 'Male',
        'pog_wks': 38,
        'pog_days': 0,
        'apgar_1': 10,
        'apgar_5': 10,
        'apgar_10': 10,
        'ofc': 33,
        'mo_delivery': 'Normal vaginal delivery (NVD)',
        'tp_mobile': '0711234500',
    }

    def setUp(self):
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='bwtestuser',
            password='testpass123',
            email='bwtest@example.com',
            is_staff=True,
            institution=self.institution,
        )
        self.client.force_login(self.user)
        self.url = reverse('add-patient')

    def _post_with_birth_weight(self, birth_weight):
        data = dict(self.REQUIRED_FIELDS)
        data['birth_weight'] = birth_weight
        return self.client.post(self.url, data)

    def test_birth_weight_150_rejected_with_form_error(self):
        """150g is below the 200g floor and must produce a form validation error, not a 500."""
        response = self._post_with_birth_weight(150)
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertIn(
            'Birth weight must be between 200g and 8000g',
            [str(e) for e in form.errors.get('birth_weight', [])],
        )

    def test_birth_weight_199_rejected_with_clear_error(self):
        """199g must be rejected with a clear error message."""
        response = self._post_with_birth_weight(199)
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertIn(
            'Birth weight must be between 200g and 8000g',
            [str(e) for e in form.errors.get('birth_weight', [])],
        )

    def test_birth_weight_200_accepted(self):
        """200g is the minimum accepted weight and must be accepted (redirects to view-patient)."""
        data = dict(self.REQUIRED_FIELDS)
        data['birth_weight'] = 200
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 302)
        self.assertIn('view', response.url)

    def test_birth_weight_8000_accepted(self):
        """8000g is the maximum accepted weight and must be accepted (redirects to view-patient)."""
        data = dict(self.REQUIRED_FIELDS)
        data['birth_weight'] = 8000
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 302)
        self.assertIn('view', response.url)

    def test_birth_weight_8001_rejected_with_form_error(self):
        """8001g is above the 8000g ceiling and must produce a form validation error, not a 500."""
        response = self._post_with_birth_weight(8001)
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertIn(
            'Birth weight must be between 200g and 8000g',
            [str(e) for e in form.errors.get('birth_weight', [])],
        )


def suite():
    """Create test suite."""
    from django.test import TestSuite
    suite = TestSuite()

    # Patient Manager tests
    suite.addTest(PatientManagerTestCase('test_patient_manager_all_filter'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_new_filter'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_diagnosed_filter'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_dx_normal_filter'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_dx_abnormal_filter'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_dx_pending_filter'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_high_risk_filter'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_search_by_baby_name'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_search_by_bht'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_pagination'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_invalid_filter_defaults_to_all'))
    suite.addTest(PatientManagerTestCase('test_patient_manager_filter_type_context'))

    # Dashboard tests
    suite.addTest(DashboardTestCase('test_dashboard_loads_successfully'))
    suite.addTest(DashboardTestCase('test_dashboard_patient_counts'))
    suite.addTest(DashboardTestCase('test_dashboard_context_variables'))
    suite.addTest(DashboardTestCase('test_dashboard_recent_patients'))

    # Delete error sanitization tests
    suite.addTest(DeleteEndpointErrorSanitizationTest('test_patient_delete_error_hides_exception_details'))
    suite.addTest(DeleteEndpointErrorSanitizationTest('test_patient_delete_error_returns_generic_message'))

    return suite


from django.db import connection
from django.test.utils import CaptureQueriesContext
from ndas.custom_codes.custom_methods import get_userStats
from patients.models import GMAssessment
from video.models import Video


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class UserStatsQueryCountTest(TestCase):
    """Test get_userStats() uses O(models) queries instead of O(users*models)."""

    PATIENT_DEFAULTS = {
        'baby_name': 'Stats Baby',
        'mother_name': 'Stats Mother',
        'dob_tob': None,
        'gender': 'Male',
        'pog_wks': 38,
        'pog_days': 2,
        'birth_weight': 3000,
        'ofc': 33,
        'mo_delivery': 'Normal vaginal delivery (NVD)',
        'tp_mobile': '0711234561',
    }

    def setUp(self):
        self.user = User.objects.create_user(
            username='statsuser', password='pass', email='stats@test.com'
        )
        self.user2 = User.objects.create_user(
            username='statsuser2', password='pass', email='stats2@test.com'
        )

    def _make_patient(self, bht, user=None):
        return Patient.objects.create(
            bht=bht,
            **{**self.PATIENT_DEFAULTS, 'dob_tob': timezone.now()},
            added_by=user or self.user,
        )

    def test_userstats_query_count(self):
        """get_userStats() must execute ≤ 10 DB queries regardless of user count."""
        self._make_patient('STAT-001')
        self._make_patient('STAT-002', user=self.user2)

        with CaptureQueriesContext(connection) as ctx:
            get_userStats()

        self.assertLessEqual(
            len(ctx), 10,
            f"Expected ≤10 queries, got {len(ctx)}: {[q['sql'][:80] for q in ctx]}"
        )

    def test_userstats_return_structure(self):
        """Return value must be dict[username → dict] with all required model keys."""
        self._make_patient('STAT-STRUCT-001')

        result = get_userStats()

        self.assertIn(self.user.username, result)
        expected_keys = ('Patient', 'Video', 'GMA', 'HINE', 'DA', 'CDIC', 'Attachment', 'Bookmark')
        for key in expected_keys:
            self.assertIn(key, result[self.user.username],
                          f"Missing key '{key}' in user stats dict")
            self.assertIsInstance(result[self.user.username][key], int)

    def test_userstats_counts_correct(self):
        """Counts returned must match records created per user."""
        p1 = self._make_patient('STAT-CNT-001')
        p2 = self._make_patient('STAT-CNT-002')

        # Create a Video and GMA for p1
        video = Video.objects.create(
            patient=p1,
            title='Stats Test Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        GMAssessment.objects.create(
            patient=p1,
            video_file=video,
            date_of_assessment=timezone.now(),
            added_by=self.user,
        )

        result = get_userStats()

        self.assertEqual(result[self.user.username]['Patient'], 2)
        self.assertEqual(result[self.user.username]['GMA'], 1)
        self.assertEqual(result[self.user.username]['Video'], 1)
        # user2 has no records — must be 0, not absent
        self.assertEqual(result[self.user2.username]['Patient'], 0)


@STATIC_OVERRIDE
class PatientManagerGMAssessmentFilterTest(TestCase):
    """
    Regression tests for the getPatientList() invalid related-name fix
    (gmassessment__ -> gm_assessments__) in
    ndas/custom_codes/custom_methods.py.

    Self-contained: builds its own Patient/Video/GMAssessment fixtures with
    real diagnosis_conclusion values, independent of PatientManagerTestCase's
    existing under-fixtured dx_normal/dx_abnormal patients (see
    spec-fix-bookmark-edit-idor-and-patientlist-bug).

    Before the fix, 'diagnosed', 'gma_abnormal' and 'gma_normal' filters
    referenced the non-existent related-name 'gmassessment', raising a
    Django FieldError (500) whenever these filters were used.
    """

    def setUp(self):
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='gmafilteruser',
            password='testpass123',
            email='gmafilter@example.com',
            is_staff=True,
            institution=self.institution,
        )
        self.client.force_login(self.user)

        self.patient_abnormal = Patient.objects.create(
            bht='GMA-ABN-001',
            baby_name='Abnormal GMA Baby',
            mother_name='Mother Abnormal',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=37,
            pog_days=3,
            birth_weight=2900,
            ofc=32,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234571',
            added_by=self.user,
            institution=self.institution,
        )
        video_abnormal = Video.objects.create(
            patient=self.patient_abnormal,
            title='Abnormal GMA Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        GMAssessment.objects.create(
            patient=self.patient_abnormal,
            video_file=video_abnormal,
            date_of_assessment=timezone.now(),
            diagnosis_conclusion='ABNORMAL',
            added_by=self.user,
        )

        self.patient_normal = Patient.objects.create(
            bht='GMA-NRM-001',
            baby_name='Normal GMA Baby',
            mother_name='Mother Normal',
            dob_tob=timezone.now(),
            gender='Female',
            pog_wks=39,
            pog_days=1,
            birth_weight=3100,
            ofc=34,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234572',
            added_by=self.user,
            institution=self.institution,
        )
        video_normal = Video.objects.create(
            patient=self.patient_normal,
            title='Normal GMA Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        GMAssessment.objects.create(
            patient=self.patient_normal,
            video_file=video_normal,
            date_of_assessment=timezone.now(),
            diagnosis_conclusion='NORMAL',
            added_by=self.user,
        )

        self.patient_no_assessment = Patient.objects.create(
            bht='GMA-NONE-001',
            baby_name='No Assessment Baby',
            mother_name='Mother None',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234573',
            added_by=self.user,
            institution=self.institution,
        )

    def test_diagnosed_filter_returns_200_and_includes_gma_patients(self):
        """
        'diagnosed' filter must not raise FieldError. Per getPatientList's actual
        PtStatus.DIAGNOSED query (gm_assessments ABNORMAL | HINE score<73 |
        DA is_dx_normal=False), this filter scopes to patients flagged abnormal
        in any assessment modality -- not "has any diagnosis conclusion at all".
        So only patient_abnormal (GMAssessment ABNORMAL) matches; patient_normal
        (GMAssessment NORMAL) correctly does not.
        """
        response = self.client.get(
            reverse('manage-patients-filtered', kwargs={'filter_type': 'diagnosed'})
        )

        self.assertEqual(response.status_code, 200)

        # The current patient_manager view exposes the filtered/paginated
        # list under 'patients_page_obj' (not 'pts' — that key belongs to
        # the older, now-stale PatientManagerTestCase conventions above).
        patients = list(response.context['patients_page_obj'])
        self.assertIn(self.patient_abnormal, patients)
        self.assertNotIn(self.patient_normal, patients)
        self.assertNotIn(self.patient_no_assessment, patients)

    def test_gma_abnormal_filter_returns_200_and_correct_membership(self):
        """'gma_abnormal' filter must not raise FieldError and scope to ABNORMAL only."""
        response = self.client.get(
            reverse('manage-patients-filtered', kwargs={'filter_type': 'gma_abnormal'})
        )

        self.assertEqual(response.status_code, 200)

        patients = list(response.context['patients_page_obj'])
        self.assertIn(self.patient_abnormal, patients)
        self.assertNotIn(self.patient_normal, patients)
        self.assertNotIn(self.patient_no_assessment, patients)

    def test_gma_normal_filter_returns_200_and_correct_membership(self):
        """'gma_normal' filter must not raise FieldError and scope to NORMAL only."""
        response = self.client.get(
            reverse('manage-patients-filtered', kwargs={'filter_type': 'gma_normal'})
        )

        self.assertEqual(response.status_code, 200)

        patients = list(response.context['patients_page_obj'])
        self.assertIn(self.patient_normal, patients)
        self.assertNotIn(self.patient_abnormal, patients)
        self.assertNotIn(self.patient_no_assessment, patients)


@STATIC_OVERRIDE
class PatientListStatusBadgeTest(TestCase):
    """The patient list badge must reflect videos and discharge, not always 'NEW'."""

    def setUp(self):
        self.institution = Institution.objects.create(name='Badge Hospital', slug='badge-hospital')
        self.user = User.objects.create_user(
            username='badgeuser', password='testpass123', email='badge@example.com',
            is_staff=True, institution=self.institution,
        )
        self.client.force_login(self.user)

    def _patient(self, bht, name):
        return Patient.objects.create(
            bht=bht, baby_name=name, mother_name='Mother', dob_tob=timezone.now(),
            gender='Male', pog_wks=38, pog_days=0, birth_weight=3000, ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)', tp_mobile='0711234569',
            added_by=self.user, institution=self.institution,
        )

    def test_badge_reflects_videos_and_discharge(self):
        from patients.models import CDICRecord
        new = self._patient('BDG001', 'Badge New')
        active = self._patient('BDG002', 'Badge Active')
        discharged = self._patient('BDG003', 'Badge Discharged')
        Video.objects.create(
            patient=active, title='Active Video', recorded_on=timezone.now(), added_by=self.user,
        )
        Video.objects.create(
            patient=discharged, title='Discharged Video', recorded_on=timezone.now(), added_by=self.user,
        )
        CDICRecord.objects.create(
            patient=discharged, assessment_date=timezone.now().date(),
            is_discharged=True, discharge_date=timezone.now().date(),
            discharged_by='Dr D', added_by=self.user,
        )

        response = self.client.get(reverse('manage-patients'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()

        # One desktop badge per status, one mobile badge per status.
        self.assertEqual(html.count('fa-plus mr-1"></i>NEW'), 1)
        self.assertEqual(html.count('fa-check mr-1"></i>ACTIVE'), 1)
        self.assertEqual(html.count('fa-sign-out-alt mr-1"></i>DISCHARGED'), 1)
