from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import BytesIO
from unittest import mock

import openpyxl
from django.test import TestCase, Client, override_settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from institution.models import Institution
from problemlist.models import Problem, ProblemAction
from patients.models import Patient

User = get_user_model()


class ProblemModelTest(TestCase):
    """Test Problem model functionality"""

    def setUp(self):
        """Set up test user and patient"""
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            is_staff=True
        )
        self.patient = Patient.objects.create(
            baby_name='Test Baby',
            mother_name='Test Mother',
            bht='BHT001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234567',
            pog_wks=38,
            pog_days=0
        )

    def test_problem_creation(self):
        """Test creating a problem record"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            description='Test description',
            status='active',
            severity='moderate',
            added_by=self.user
        )
        self.assertEqual(problem.name, 'Test Problem')
        self.assertEqual(problem.status, 'active')
        self.assertEqual(problem.severity, 'moderate')
        self.assertEqual(problem.patient, self.patient)

    def test_problem_str_method(self):
        """Test __str__ method"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            added_by=self.user
        )
        expected = f"{self.patient.baby_name} - Test Problem"
        self.assertEqual(str(problem), expected)

    def test_problem_badge_classes(self):
        """Test status and severity badge class methods"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            status='active',
            severity='severe',
            added_by=self.user
        )
        self.assertEqual(problem.get_status_badge_class(), 'warning')
        self.assertEqual(problem.get_severity_badge_class(), 'danger')

    def test_problem_cascade_deletion(self):
        """Test cascade deletion when patient is deleted"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            added_by=self.user
        )
        patient_id = self.patient.pk
        self.patient.delete()
        # Problem should be deleted via cascade
        self.assertFalse(Problem.objects.filter(pk=problem.pk).exists())


class ProblemActionModelTest(TestCase):
    """Test ProblemAction model functionality"""

    def setUp(self):
        """Set up test data"""
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            is_staff=True
        )
        self.patient = Patient.objects.create(
            baby_name='Test Baby',
            mother_name='Test Mother',
            bht='BHT001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234567',
            pog_wks=38,
            pog_days=0
        )
        self.problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            added_by=self.user
        )

    def test_problem_action_creation(self):
        """Test creating a problem action log entry"""
        action = ProblemAction.objects.create(
            problem=self.problem,
            action='Test action taken',
            performed_by=self.user
        )
        self.assertEqual(action.action, 'Test action taken')
        self.assertEqual(action.problem, self.problem)
        self.assertEqual(action.performed_by, self.user)

    def test_problem_action_ordering(self):
        """Test actions are ordered by date descending"""
        action1 = ProblemAction.objects.create(
            problem=self.problem,
            action='First action',
            performed_by=self.user
        )
        # Create second action slightly later
        action2 = ProblemAction.objects.create(
            problem=self.problem,
            action='Second action',
            performed_by=self.user
        )
        actions = self.problem.actions.all()
        self.assertEqual(actions[0], action2)  # Most recent first


class ProblemViewTest(TestCase):
    """Test problem views"""

    def setUp(self):
        """Set up test client, user, and data"""
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            is_staff=True,
            institution=self.institution
        )
        self.patient = Patient.objects.create(
            baby_name='Test Baby',
            mother_name='Test Mother',
            bht='BHT001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234567',
            pog_wks=38,
            pog_days=0,
            institution=self.institution
        )
        self.client.login(username='testuser', password='testpass123')

    def test_problem_manager_view(self):
        """Test problem manager view renders correctly"""
        url = reverse('problem-manager', kwargs={'pid': self.patient.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Patient Problems')

    def test_problem_add_view_get(self):
        """Test problem add view GET request"""
        url = reverse('problem-add', kwargs={'pid': self.patient.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Add Problem')

    def test_problem_add_view_post(self):
        """Test problem add view POST request"""
        url = reverse('problem-add', kwargs={'pid': self.patient.pk})
        data = {
            'name': 'Test Problem',
            'description': 'Test description',
            'date_identified': timezone.now().date(),
            'status': 'active',
            'severity': 'moderate',
        }
        response = self.client.post(url, data)
        # Should redirect to problem manager
        self.assertEqual(response.status_code, 302)
        # Verify problem was created
        self.assertTrue(Problem.objects.filter(name='Test Problem').exists())

    def test_problem_view_detail(self):
        """Test problem detail view"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            added_by=self.user
        )
        url = reverse('problem-view', kwargs={'pk': problem.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test Problem')

    def test_problem_edit_view(self):
        """Test problem edit view"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            added_by=self.user
        )
        url = reverse('problem-edit', kwargs={'pk': problem.pk})
        data = {
            'name': 'Updated Problem',
            'description': 'Updated description',
            'date_identified': timezone.now().date(),
            'status': 'resolved',
        }
        response = self.client.post(url, data)
        # Should redirect to problem view
        self.assertEqual(response.status_code, 302)
        # Verify problem was updated
        problem.refresh_from_db()
        self.assertEqual(problem.name, 'Updated Problem')
        self.assertEqual(problem.status, 'resolved')

    def _delete(self, problem, password):
        """DELETE with the JSON password payload (a GET only renders a confirmation page)."""
        import json
        return self.client.delete(
            reverse('problem-delete', kwargs={'pk': problem.pk}),
            data=json.dumps({'password': password}),
            content_type='application/json',
        )

    def test_problem_delete_permission_superuser(self):
        """Superuser can delete any problem in the institution they selected"""
        User.objects.create_superuser(username='admin', password='adminpass123')
        self.client.logout()
        admin = User.objects.get(username='admin')
        self.client.force_login(admin)
        session = self.client.session
        session['active_institution_id'] = self.institution.id
        session.save()
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            added_by=self.user  # Different user
        )
        response = self._delete(problem, 'adminpass123')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Problem.objects.filter(pk=problem.pk).exists())

    def test_problem_delete_permission_own_record(self):
        """Test staff can delete their own records"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            added_by=self.user  # Same user logged in
        )
        response = self._delete(problem, 'testpass123')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Problem.objects.filter(pk=problem.pk).exists())

    def test_problem_delete_denied_for_another_staff_user(self):
        """Staff cannot delete a peer's problem, even with the right password"""
        peer = User.objects.create_user(
            username='peer', password='peerpass123', is_staff=True, institution=self.institution,
        )
        problem = Problem.objects.create(patient=self.patient, name='Peer Problem', added_by=peer)
        response = self._delete(problem, 'testpass123')
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Problem.objects.filter(pk=problem.pk).exists())

    def test_problem_delete_get_does_not_delete(self):
        """GET only renders the legacy confirmation page"""
        problem = Problem.objects.create(patient=self.patient, name='Keep', added_by=self.user)
        self.client.get(reverse('problem-delete', kwargs={'pk': problem.pk}))
        self.assertTrue(Problem.objects.filter(pk=problem.pk).exists())

    def test_unauthenticated_access(self):
        """Test unauthenticated users are redirected to login"""
        self.client.logout()
        url = reverse('problem-manager', kwargs={'pid': self.patient.pk})
        response = self.client.get(url)
        # Should redirect to login
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)


class ProblemFormValidationTest(TestCase):
    """Test problem form validation"""

    def setUp(self):
        """Set up test data"""
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            is_staff=True,
            institution=self.institution
        )
        self.patient = Patient.objects.create(
            baby_name='Test Baby',
            mother_name='Test Mother',
            bht='BHT001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234567',
            pog_wks=38,
            pog_days=0,
            institution=self.institution
        )
        self.client = Client()
        self.client.login(username='testuser', password='testpass123')

    def test_future_date_validation(self):
        """Test that future dates are rejected"""
        url = reverse('problem-add', kwargs={'pid': self.patient.pk})
        future_date = (timezone.now() + timezone.timedelta(days=30)).date()
        data = {
            'name': 'Test Problem',
            'date_identified': future_date,
            'status': 'active',
        }
        response = self.client.post(url, data)
        # Should show form with errors (not redirect)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'cannot be in the future')

    def test_auto_populate_date_resolved(self):
        """Test that date_resolved is auto-populated when status is resolved"""
        problem = Problem.objects.create(
            patient=self.patient,
            name='Test Problem',
            status='active',
            added_by=self.user
        )
        url = reverse('problem-edit', kwargs={'pk': problem.pk})
        data = {
            'name': 'Test Problem',
            'date_identified': timezone.now().date(),
            'status': 'resolved',  # Changing to resolved
            # Not providing date_resolved
        }
        response = self.client.post(url, data)
        problem.refresh_from_db()
        # date_resolved should be auto-populated
        self.assertIsNotNone(problem.date_resolved)


class ProblemAnalysisViewTest(TestCase):
    """Test problem analysis view with filters"""

    def setUp(self):
        """Set up test data"""
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            is_staff=True,
            institution=self.institution
        )
        self.patient1 = Patient.objects.create(
            baby_name='Patient One',
            mother_name='Mother One',
            bht='BHT001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234567',
            pog_wks=38,
            pog_days=0,
            institution=self.institution
        )
        self.patient2 = Patient.objects.create(
            baby_name='Patient Two',
            mother_name='Mother Two',
            bht='BHT002',
            gender='Female',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=2800,
            ofc=33.0,
            tp_mobile='0779876543',
            pog_wks=37,
            pog_days=5,
            institution=self.institution
        )
        # Create various problems for filtering
        Problem.objects.create(
            patient=self.patient1,
            name='Problem 1',
            status='active',
            severity='severe',
            added_by=self.user
        )
        Problem.objects.create(
            patient=self.patient2,
            name='Problem 2',
            status='resolved',
            severity='mild',
            added_by=self.user
        )
        self.client.login(username='testuser', password='testpass123')

    def test_analysis_view_loads(self):
        """Test analysis view renders"""
        url = reverse('problem-analysis')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Problem Analysis')

    def test_analysis_filter_by_status(self):
        """Test filtering by status"""
        url = reverse('problem-analysis')
        response = self.client.get(url, {'status': ['active']})
        self.assertEqual(response.status_code, 200)
        # Should only show active problems
        self.assertContains(response, 'Problem 1')
        self.assertNotContains(response, 'Problem 2')

    def test_analysis_summary_statistics(self):
        """Test that summary statistics are correctly calculated"""
        # Create additional problems with different statuses
        Problem.objects.create(
            patient=self.patient1,
            name='Chronic Problem',
            status='chronic',
            added_by=self.user
        )
        Problem.objects.create(
            patient=self.patient1,
            name='Inactive Problem',
            status='inactive',
            added_by=self.user
        )

        url = reverse('problem-analysis')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        # Check that stats are in context
        self.assertIn('stats', response.context)
        stats = response.context['stats']

        # Verify counts
        self.assertEqual(stats['active'], 1)
        self.assertEqual(stats['chronic'], 1)
        self.assertEqual(stats['resolved'], 1)
        self.assertEqual(stats['inactive'], 1)

        # Verify the stats are displayed in the template
        self.assertContains(response, 'Summary Statistics')
        self.assertContains(response, 'Active Problems')
        self.assertContains(response, 'Chronic Problems')
        self.assertContains(response, 'Resolved Problems')
        self.assertContains(response, 'Inactive Problems')


class ProblemAnalysisPaginationAndPatientsTest(TestCase):
    """ADV-48: the analysis page is paginated and its patient list loads over AJAX."""

    def setUp(self):
        from problemlist.views import ANALYSIS_PAGE_SIZE
        self.page_size = ANALYSIS_PAGE_SIZE
        self.inst = Institution.objects.create(name='Page Hosp', slug='page-hosp')
        self.other = Institution.objects.create(name='Other Hosp', slug='other-hosp')
        self.user = User.objects.create_user(
            username='page_user', password='testpass123', is_staff=True, institution=self.inst,
        )
        self.patient = self._patient('PG-1', 'Alpha Baby', 'Mum A', self.inst)
        self.other_patient = self._patient('PG-2', 'Beta Baby', 'Mum B', self.other)
        for i in range(self.page_size + 5):
            Problem.objects.create(patient=self.patient, name=f'P{i:03d}', status='active', added_by=self.user)
        Problem.objects.create(patient=self.patient, name='Done', status='resolved', added_by=self.user)
        self.client.login(username='page_user', password='testpass123')

    def _patient(self, bht, name, mother, inst):
        return Patient.objects.create(
            baby_name=name, mother_name=mother, bht=bht, gender='Male', dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)', birth_weight=3000, ofc=34.0,
            tp_mobile='0771234567', pog_wks=38, pog_days=0, institution=inst, added_by=self.user,
        )

    def test_only_one_page_of_rows_is_rendered_but_totals_cover_all(self):
        response = self.client.get(reverse('problem-analysis'))
        self.assertEqual(len(response.context['problems']), self.page_size)
        self.assertEqual(response.context['count'], self.page_size + 6)
        self.assertEqual(response.context['stats']['active'], self.page_size + 5)
        self.assertEqual(response.context['stats']['resolved'], 1)

    def test_second_page_has_the_rest_and_links_keep_filters(self):
        response = self.client.get(reverse('problem-analysis'), {'page': 2, 'status': 'active'})
        self.assertEqual(len(response.context['problems']), 5)
        first = self.client.get(reverse('problem-analysis'), {'status': 'active'})
        self.assertContains(first, 'status=active&page=2')

    def test_bad_page_number_falls_back(self):
        for bad in ('abc', '999', '-1'):
            self.assertEqual(self.client.get(reverse('problem-analysis'), {'page': bad}).status_code, 200)

    def test_page_does_not_embed_the_patient_list(self):
        self._patient('PG-3', 'Gamma Baby', 'Mum C', self.inst)  # has no problems
        response = self.client.get(reverse('problem-analysis'))
        self.assertNotContains(response, 'Gamma Baby')
        self.assertNotIn('patients', response.context)

    def test_selected_patient_stays_selected(self):
        response = self.client.get(reverse('problem-analysis'), {'patient': self.patient.pk})
        self.assertContains(response, 'Alpha Baby')

    def test_selected_patient_from_another_institution_is_not_rendered(self):
        response = self.client.get(reverse('problem-analysis'), {'patient': self.other_patient.pk})
        self.assertNotContains(response, 'Beta Baby')

    def test_patients_endpoint_searches_and_is_institution_scoped(self):
        url = reverse('problem-analysis-patients')
        data = self.client.get(url, {'q': 'alpha'}).json()
        self.assertEqual([r['id'] for r in data['results']], [self.patient.pk])
        self.assertIn('PG-1', data['results'][0]['text'])
        everyone = self.client.get(url).json()
        self.assertNotIn(self.other_patient.pk, [r['id'] for r in everyone['results']])
        self.assertFalse(everyone['pagination']['more'])

    def test_patients_endpoint_pages(self):
        for i in range(30):
            self._patient(f'PGX-{i}', f'Extra {i:02d}', 'Mum', self.inst)
        url = reverse('problem-analysis-patients')
        first = self.client.get(url).json()
        self.assertEqual(len(first['results']), 25)
        self.assertTrue(first['pagination']['more'])
        self.assertEqual(len(self.client.get(url, {'page': 2}).json()['results']), 6)
        self.assertEqual(self.client.get(url, {'page': 'x'}).status_code, 200)

    def test_patients_endpoint_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('problem-analysis-patients')).status_code, 302)


class ProblemXSSPreventionTest(TestCase):
    """Test XSS prevention in problem forms and data sanitization"""

    def setUp(self):
        """Set up test user and patient"""
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            is_staff=True,
            institution=self.institution
        )
        self.patient = Patient.objects.create(
            baby_name='Test Baby',
            mother_name='Test Mother',
            bht='BHT001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234567',
            pog_wks=38,
            pog_days=0,
            institution=self.institution
        )
        self.client.login(username='testuser', password='testpass123')

    def test_problem_name_sanitization(self):
        """Test that problem name is sanitized to prevent XSS"""
        from problemlist.forms import ProblemForm

        # Test with malicious script tag
        form_data = {
            'name': '<script>alert("xss")</script>Test Problem',
            'description': 'Test description',
            'date_identified': timezone.now().date(),
            'status': 'active',
        }
        form = ProblemForm(data=form_data)
        self.assertTrue(form.is_valid())

        # Verify sanitization removed script tags AND their content
        cleaned_name = form.cleaned_data['name']
        self.assertNotIn('<script>', cleaned_name)
        self.assertNotIn('</script>', cleaned_name)
        self.assertNotIn('alert', cleaned_name)  # Script content removed for security
        self.assertIn('Test Problem', cleaned_name)  # Safe content preserved

    def test_problem_description_sanitization(self):
        """Test that problem description is sanitized"""
        from problemlist.forms import ProblemForm

        # Test with HTML tags and event handlers
        form_data = {
            'name': 'Test Problem',
            'description': '<img src=x onerror="alert(1)">BP < 120/80 mmHg',
            'date_identified': timezone.now().date(),
            'status': 'active',
        }
        form = ProblemForm(data=form_data)
        self.assertTrue(form.is_valid())

        # Verify sanitization
        cleaned_description = form.cleaned_data['description']
        self.assertNotIn('onerror', cleaned_description)
        self.assertNotIn('<img', cleaned_description)
        # Medical notation should be preserved
        self.assertIn('BP < 120/80 mmHg', cleaned_description)

    def test_medical_notation_preserved(self):
        """Test that legitimate medical notation is preserved"""
        from problemlist.forms import ProblemForm

        # Test medical notation preservation
        form_data = {
            'name': 'Hypoglycemia',
            'description': 'Blood glucose < 50 mg/dL, temperature > 38°C',
            'action_taken': 'Administered IV glucose, repeat labs in 2-4 hours',
            'outcome': 'Glucose increased to > 70 mg/dL',
            'comments': 'Monitor for signs: lethargy, poor feeding, etc.',
            'date_identified': timezone.now().date(),
            'status': 'active',
        }
        form = ProblemForm(data=form_data)
        self.assertTrue(form.is_valid())

        # Verify medical notation is preserved
        self.assertIn('< 50 mg/dL', form.cleaned_data['description'])
        self.assertIn('> 38°C', form.cleaned_data['description'])
        self.assertIn('2-4 hours', form.cleaned_data['action_taken'])
        self.assertIn('> 70 mg/dL', form.cleaned_data['outcome'])

    def test_action_sanitization(self):
        """Test that action_taken field is sanitized"""
        from problemlist.forms import ProblemForm

        form_data = {
            'name': 'Test Problem',
            'action_taken': '<a href="javascript:void(0)">Click here</a>',
            'date_identified': timezone.now().date(),
            'status': 'active',
        }
        form = ProblemForm(data=form_data)
        self.assertTrue(form.is_valid())

        # Verify sanitization removed dangerous protocol
        cleaned_action = form.cleaned_data['action_taken']
        self.assertNotIn('javascript:', cleaned_action)
        self.assertNotIn('<a', cleaned_action)
        self.assertIn('Click here', cleaned_action)

    def test_problem_action_form_sanitization(self):
        """Test that ProblemActionForm sanitizes action field"""
        from problemlist.forms import ProblemActionForm

        # Test with malicious input
        form_data = {
            'action': '<style>body{display:none}</style>Administered medication',
        }
        form = ProblemActionForm(data=form_data)
        self.assertTrue(form.is_valid())

        # Verify sanitization
        cleaned_action = form.cleaned_data['action']
        self.assertNotIn('<style>', cleaned_action)
        self.assertNotIn('</style>', cleaned_action)
        self.assertIn('Administered medication', cleaned_action)

    def test_whitespace_normalization(self):
        """Test that excessive whitespace is normalized"""
        from problemlist.forms import ProblemForm

        form_data = {
            'name': 'Test    Problem    With    Spaces',
            'description': 'Line1\n\n\n\nLine2',
            'date_identified': timezone.now().date(),
            'status': 'active',
        }
        form = ProblemForm(data=form_data)
        self.assertTrue(form.is_valid())

        # Verify whitespace normalization
        cleaned_name = form.cleaned_data['name']
        self.assertEqual('Test Problem With Spaces', cleaned_name)

        # Multiple newlines should be normalized to double newline
        cleaned_description = form.cleaned_data['description']
        self.assertIn('Line1', cleaned_description)
        self.assertIn('Line2', cleaned_description)

    def test_xss_in_database_save(self):
        """Test that XSS is prevented when saving to database"""
        # Create problem with malicious input via form
        form_data = {
            'name': '<script>alert("xss")</script>Seizure Disorder',
            'description': '<img src=x onerror="alert(1)">Patient presents with seizures',
            'action_taken': 'Started on <b>anti-epileptics</b>',
            'outcome': 'Seizure free for > 24 hours',
            'comments': '<a href="javascript:alert(1)">Follow-up</a> in 2 weeks',
            'date_identified': timezone.now().date(),
            'status': 'active',
        }

        from problemlist.forms import ProblemForm
        form = ProblemForm(data=form_data)
        self.assertTrue(form.is_valid())

        # Save to database
        problem = form.save(commit=False)
        problem.patient = self.patient
        problem.added_by = self.user
        problem.save()

        # Retrieve from database and verify
        saved_problem = Problem.objects.get(id=problem.id)
        self.assertNotIn('<script>', saved_problem.name)
        self.assertNotIn('onerror', saved_problem.description)
        self.assertNotIn('<b>', saved_problem.action_taken)
        self.assertNotIn('javascript:', saved_problem.comments)

        # Verify medical notation is preserved
        self.assertIn('> 24 hours', saved_problem.outcome)


class ProblemAnalysisExportFormulaInjectionTest(TestCase):
    """
    Regression test for spreadsheet formula injection in problem_analysis_export:
    a free-text field starting with =/+/-/@ must be escaped (leading single-quote)
    in the exported .xlsx, not stored as a live formula.
    """

    def setUp(self):
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.user = User.objects.create_user(
            username='formula_export_user',
            password='testpass123',
            is_staff=True,
            institution=self.institution,
        )
        self.patient = Patient.objects.create(
            baby_name='Formula Export Baby',
            mother_name='Test Mother',
            bht='BHT-FORMULA-001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234567',
            pog_wks=38,
            pog_days=0,
            institution=self.institution,
        )
        Problem.objects.create(
            patient=self.patient,
            name='=HYPERLINK("http://evil.example/",A1)',
            action_taken='@SUM(1,1)',
            status='active',
            added_by=self.user,
        )
        self.client.login(username='formula_export_user', password='testpass123')

    def test_malicious_problem_fields_are_escaped_in_exported_cells(self):
        from io import BytesIO
        from openpyxl import load_workbook

        url = reverse('problem-analysis-export')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        wb = load_workbook(BytesIO(response.content))
        ws = wb.active
        headers = [c.value for c in ws[1]]
        problem_col = headers.index('Problem') + 1
        action_col = headers.index('Action Taken') + 1
        row = ws[2]

        problem_cell = row[problem_col - 1].value
        action_cell = row[action_col - 1].value
        self.assertTrue(
            problem_cell.startswith("'="),
            f"Expected leading-quote-escaped formula, got: {problem_cell!r}",
        )
        self.assertTrue(
            action_cell.startswith("'@"),
            f"Expected leading-quote-escaped formula, got: {action_cell!r}",
        )


class ProblemTrackingFieldsTest(TestCase):
    """
    Regression tests for T6 (ADV-35, GAP-04 in CODE_REVIEW_FINDINGS.md):
    problem_status_change and problem_action_add must set added_by/last_edit_by
    to the requesting user -- nothing auto-populates UserTrackingMixin fields.
    """

    def setUp(self):
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.creator = User.objects.create_user(
            username='tracking_creator',
            password='testpass123',
            is_staff=True,
            institution=self.institution
        )
        self.user = User.objects.create_user(
            username='tracking_user',
            password='testpass123',
            is_staff=True,
            institution=self.institution
        )
        self.patient = Patient.objects.create(
            baby_name='Tracking Baby',
            mother_name='Tracking Mother',
            bht='BHT-TRK-001',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            birth_weight=3000,
            ofc=34.0,
            tp_mobile='0771234560',
            pog_wks=38,
            pog_days=0,
            added_by=self.creator,
            last_edit_by=self.creator,
            institution=self.institution,
        )
        self.problem = Problem.objects.create(
            patient=self.patient,
            name='Tracking Problem',
            status='active',
            added_by=self.creator,
            last_edit_by=self.creator,
        )
        self.client.force_login(self.user)

    def test_status_change_sets_tracking_fields_on_problem_and_action(self):
        url = reverse('problem-status-change', kwargs={'pk': self.problem.pk})
        response = self.client.post(url, {'status': 'resolved'})
        self.assertRedirects(response, reverse('problem-view', kwargs={'pk': self.problem.pk}))

        self.problem.refresh_from_db()
        self.assertEqual(self.problem.status, 'resolved')
        self.assertEqual(self.problem.added_by, self.creator)
        self.assertEqual(self.problem.last_edit_by, self.user)

        action = ProblemAction.objects.get(problem=self.problem)
        self.assertEqual(action.added_by, self.user)
        self.assertEqual(action.last_edit_by, self.user)

    def test_status_change_with_invalid_status_saves_nothing(self):
        url = reverse('problem-status-change', kwargs={'pk': self.problem.pk})
        self.client.post(url, {'status': 'bogus'})

        self.problem.refresh_from_db()
        self.assertEqual(self.problem.status, 'active')
        self.assertEqual(self.problem.last_edit_by, self.creator)
        self.assertFalse(ProblemAction.objects.filter(problem=self.problem).exists())

    def test_action_add_sets_both_tracking_fields(self):
        url = reverse('problem-action-add', kwargs={'pk': self.problem.pk})
        response = self.client.post(url, {'action': 'Referred to physiotherapy'})
        self.assertEqual(response.status_code, 302)

        action = ProblemAction.objects.get(problem=self.problem)
        self.assertEqual(action.added_by, self.user)
        self.assertEqual(action.last_edit_by, self.user)


class ProblemEndpointGuardsTest(TestCase):
    """
    Regression tests for T21 (ADV-48, ADV-49, EDGE-32, EDGE-33): method guards,
    status validation, atomic audit row, and tolerant analysis GET filters.
    """

    def setUp(self):
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Guard Hospital', slug='guard-hospital',
        )
        self.user = User.objects.create_user(
            username='guard_user', password='testpass123',
            is_staff=True, institution=self.institution,
        )
        self.patient = Patient.objects.create(
            baby_name='Guard Baby', mother_name='Guard Mother', bht='BHT-GRD-001',
            gender='Male', dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)', birth_weight=3000,
            ofc=34.0, tp_mobile='0771234561', pog_wks=38, pog_days=0,
            added_by=self.user, last_edit_by=self.user, institution=self.institution,
        )
        self.problem = Problem.objects.create(
            patient=self.patient, name='Guard Problem', status='active',
            added_by=self.user, last_edit_by=self.user,
        )
        self.client.force_login(self.user)
        self.status_url = reverse('problem-status-change', kwargs={'pk': self.problem.pk})

    def test_status_change_rejects_get(self):
        self.assertEqual(self.client.get(self.status_url).status_code, 405)

    def test_status_change_invalid_status_returns_400_and_saves_nothing(self):
        response = self.client.post(self.status_url, {'status': 'bogus'})
        self.assertEqual(response.status_code, 400)
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.status, 'active')
        self.assertFalse(ProblemAction.objects.filter(problem=self.problem).exists())

    def test_status_change_rolls_back_status_if_audit_row_fails(self):
        from unittest import mock
        with mock.patch('problemlist.views.ProblemAction.objects.create', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.status_url, {'status': 'resolved'})
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.status, 'active')

    def test_read_only_views_reject_post(self):
        for name, kwargs in [
            ('problem-analysis', {}),
            ('problem-analysis-export', {}),
            ('problem-view', {'pk': self.problem.pk}),
            ('problem-timeline', {'pk': self.problem.pk}),
        ]:
            with self.subTest(view=name):
                self.assertEqual(self.client.post(reverse(name, kwargs=kwargs)).status_code, 405)

    def test_analysis_ignores_malformed_filters(self):
        bad = {'patient': 'not-a-number', 'date_from': '31/12/2026', 'date_to': 'garbage', 'status': 'bogus'}
        for name in ('problem-analysis', 'problem-analysis-export'):
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(name), bad).status_code, 200)

    def test_analysis_still_applies_valid_filters(self):
        response = self.client.get(
            reverse('problem-analysis'),
            {'patient': self.patient.pk, 'date_from': '2000-01-01', 'status': 'active'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['count'], 1)


class ProblemListFixesTest(TestCase):
    """Regression tests for story CR-11 (F-070, F-167 to F-171, F-206)."""

    # 01:30 on 11 March in Colombo, still 10 March in UTC
    EARLY_MORNING = datetime(2026, 3, 10, 20, 0, tzinfo=dt_timezone.utc)

    def setUp(self):
        self.institution = Institution.objects.create(name='Fix Hospital', slug='fix-hospital')
        self.user = User.objects.create_user(
            username='fix_user', password='testpass123', institution=self.institution,
        )
        self.patient = Patient.objects.create(
            baby_name='Fix Baby', mother_name='Fix Mother', bht='BHT-FIX-001',
            gender='Male', dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)', birth_weight=3000,
            ofc=34.0, tp_mobile='0771234562', pog_wks=38, pog_days=0,
            added_by=self.user, last_edit_by=self.user, institution=self.institution,
        )
        self.problem = self._problem('active')
        self.client.force_login(self.user)

    def _problem(self, status, **fields):
        fields.setdefault('date_identified', date(2026, 1, 10))
        return Problem.objects.create(
            patient=self.patient, name=f'Fix {status}', status=status,
            added_by=self.user, last_edit_by=self.user, **fields,
        )

    def _url(self, name, problem=None):
        return reverse(name, kwargs={'pk': (problem or self.problem).pk})

    def _edit(self, problem, **data):
        return self.client.post(self._url('problem-edit', problem), {
            'name': problem.name, 'date_identified': '2026-01-10', 'status': problem.status, **data,
        })

    def _actions(self, problem=None):
        return list((problem or self.problem).actions.values_list('action', flat=True))

    # F-070
    def test_only_resolved_and_inactive_rows_are_grey(self):
        from django.template.loader import render_to_string
        for status, grey in [('active', False), ('chronic', False), ('resolved', True), ('inactive', True)]:
            Problem.objects.all().delete()
            self._problem(status)
            pages = {
                'manager': self.client.get(reverse('problem-manager', kwargs={'pid': self.patient.pk})).content.decode(),
                'analysis': self.client.get(reverse('problem-analysis')).content.decode(),
                'section': render_to_string('problemlist/_problem_list_section.html', {'patient': self.patient}),
            }
            for page, html in pages.items():
                with self.subTest(page=page, status=status):
                    self.assertIn(f'Fix {status}', html)
                    self.assertEqual('<tr class="text-muted">' in html, grey)

    def test_reactivate_is_offered_only_for_closed_problems(self):
        for status, offered in [('active', False), ('chronic', False), ('resolved', True), ('inactive', True)]:
            with self.subTest(status=status):
                response = self.client.get(self._url('problem-view', self._problem(status)))
                self.assertEqual('Reactivate Problem' in response.content.decode(), offered)

    # F-167
    def test_quick_button_shows_the_new_status(self):
        response = self.client.post(self._url('problem-status-change'), {'status': 'resolved'}, follow=True)
        self.assertContains(response, 'Problem status updated to resolved.')
        self.assertContains(response, 'Reactivate Problem')
        self.assertNotContains(response, 'Mark as Resolved')

    def test_repeated_status_is_not_saved_or_logged(self):
        url = self._url('problem-status-change')
        self.client.post(url, {'status': 'resolved'})
        Problem.objects.filter(pk=self.problem.pk).update(date_resolved=date(2026, 2, 1))
        before = Problem.objects.get(pk=self.problem.pk).updated_at
        response = self.client.post(url, {'status': 'resolved'}, follow=True)
        self.assertContains(response, 'already resolved')
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.date_resolved, date(2026, 2, 1))
        self.assertEqual(self.problem.updated_at, before)
        self.assertEqual(self._actions(), ['Status changed from active to resolved'])

    # F-168
    def test_status_change_on_the_edit_form_is_logged(self):
        self.assertEqual(self._edit(self.problem, status='chronic').status_code, 302)
        action = ProblemAction.objects.get(problem=self.problem)
        self.assertEqual(action.action, 'Status changed from active to chronic')
        self.assertEqual(
            (action.performed_by, action.added_by, action.last_edit_by), (self.user, self.user, self.user))

    def test_edit_without_status_change_logs_nothing(self):
        self.assertEqual(self._edit(self.problem, description='New text').status_code, 302)
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.description, 'New text')
        self.assertEqual(self._actions(), [])

    def test_edit_is_rolled_back_if_the_log_fails(self):
        with mock.patch('problemlist.views.ProblemAction.objects.create', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self._edit(self.problem, status='resolved')
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.status, 'active')

    # F-169
    def test_analysis_keeps_the_date_filters(self):
        response = self.client.get(
            reverse('problem-analysis'), {'date_from': '2026-01-05', 'date_to': '2026-12-25'})
        self.assertContains(response, 'id="date_from" class="form-control" value="2026-01-05"')
        self.assertContains(response, 'id="date_to" class="form-control" value="2026-12-25"')
        response = self.client.get(reverse('problem-analysis'))
        self.assertContains(response, 'id="date_from" class="form-control" value=""')

    # F-170
    @override_settings(TIME_ZONE='Asia/Colombo')
    def test_today_is_the_local_date(self):
        add_url = reverse('problem-add', kwargs={'pid': self.patient.pk})
        with mock.patch('django.utils.timezone.now', return_value=self.EARLY_MORNING):
            self.client.force_login(self.user)
            self.assertContains(
                self.client.get(add_url), 'name="date_identified" value="2026-03-11"')
            today = {'name': 'Early', 'date_identified': '2026-03-11', 'date_of_onset': '2026-03-11'}
            self.assertEqual(self.client.post(add_url, {**today, 'status': 'resolved'}).status_code, 302)
            tomorrow = {**today, 'date_identified': '2026-03-12', 'status': 'active'}
            self.assertContains(self.client.post(add_url, tomorrow), 'cannot be in the future')
            self.client.post(self._url('problem-status-change'), {'status': 'resolved'})
        self.assertEqual(Problem.objects.get(name='Early').date_resolved, date(2026, 3, 11))
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.date_resolved, date(2026, 3, 11))

    def test_form_scripts_fill_in_the_local_date(self):
        # These zones are 26 hours apart, so at least one differs from the UTC date
        for offset in (-12, 14):
            zone = dt_timezone(timedelta(hours=offset))
            for url in (reverse('problem-add', kwargs={'pid': self.patient.pk}), self._url('problem-edit')):
                with self.subTest(offset=offset, url=url), timezone.override(zone):
                    self.assertContains(
                        self.client.get(url), f"dateResolvedInput.value = '{datetime.now(zone):%Y-%m-%d}'")

    @override_settings(TIME_ZONE='Asia/Colombo')
    def test_export_prints_the_local_creation_time(self):
        Problem.objects.filter(pk=self.problem.pk).update(created_at=self.EARLY_MORNING)
        response = self.client.get(reverse('problem-analysis-export'))
        sheet = openpyxl.load_workbook(BytesIO(response.content)).active
        self.assertEqual(sheet.cell(row=2, column=13).value, '2026-03-11 01:30')

    # F-171
    def test_resolved_problem_can_be_reopened_with_later_dates(self):
        problem = self._problem('resolved', date_resolved=date(2026, 1, 20))
        response = self._edit(
            problem, status='active', date_resolved='2026-01-20',
            date_of_onset='2026-02-01', date_identified='2026-02-02')
        self.assertEqual(response.status_code, 302)
        problem.refresh_from_db()
        self.assertEqual((problem.status, problem.date_resolved), ('active', None))

    def test_resolved_date_is_still_checked_while_resolved(self):
        problem = self._problem('resolved', date_resolved=date(2026, 1, 20))
        response = self._edit(problem, date_resolved='2026-01-05')
        self.assertContains(response, 'Date resolved should not be earlier than date identified.')

    # F-206
    def test_add_action_page_shows_recent_actions(self):
        for number in range(6):
            ProblemAction.objects.create(
                problem=self.problem, action=f'Entry {number}', performed_by=self.user,
                date=self.EARLY_MORNING + timedelta(days=number))
        response = self.client.get(self._url('problem-action-add'))
        self.assertContains(response, 'Entry 5')
        self.assertContains(response, 'Entry 1')
        self.assertNotContains(response, 'Entry 0')
        self.assertNotContains(response, 'No previous actions recorded')

    def test_confirmation_page_delete_is_logged(self):
        url = self._url('problem-delete')
        with self.assertLogs('problemlist.views', 'INFO') as logs:
            self.client.post(url, {'password': 'wrong'})
        self.assertIn(f'Invalid password for deletion: user=fix_user, entity=Problem, id={self.problem.pk}', logs.output[0])
        self.assertTrue(Problem.objects.filter(pk=self.problem.pk).exists())
        with self.assertLogs('problemlist.views', 'INFO') as logs:
            self.client.post(url, {'password': 'testpass123'})
        self.assertIn(f'Deletion successful: user=fix_user, entity=Problem, id={self.problem.pk}', logs.output[0])
        self.assertFalse(Problem.objects.filter(pk=self.problem.pk).exists())

    def test_non_numeric_id_is_404(self):
        for path in ('manager', 'add', 'view', 'edit', 'delete', 'status', 'timeline', 'action/add'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f'/problems/{path}/abc/').status_code, 404)
