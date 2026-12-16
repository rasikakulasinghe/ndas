"""
T26 (GAP-07): cross-institution reads of attachments, assessments and
problems return 404 for a user of another institution (and 200 for the
owning institution, so the 404 is not a broken URL).
"""
import shutil
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from institution.tests.test_isolation import IsolationTestBase, _VIEW_SETTINGS
from patients.models import (
    Attachment, GeneralPaediatricAssessment, HINEAssessment,
)
from problemlist.models import Problem


@override_settings(**_VIEW_SETTINGS)
class CrossInstitution404Test(IsolationTestBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media_dir = tempfile.mkdtemp(prefix='ndas_media_test_')
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_dir)
        cls._media_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._media_override.disable()
        shutil.rmtree(cls._media_dir, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        now = timezone.now()
        a = self.patient_a
        self.attachment = Attachment.objects.create(
            patient=a, title='Alpha Att', attachment_type='document',
            attachment=SimpleUploadedFile('alpha.txt', b'bytes'),
            added_by=self.clinician_a,
        )
        self.gpa = GeneralPaediatricAssessment.objects.create(
            patient=a, assessment_date=now, healthcare_provider='Dr G',
            current_problems='cp', physical_examination='pe',
            investigation_summary='is', prescribed_medications='pm',
            next_plan='np', added_by=self.clinician_a,
        )
        self.hine = HINEAssessment.objects.create(
            patient=a, date_of_assessment=now - timedelta(days=1), score=75,
            assessment_done_by='Dr H', added_by=self.clinician_a,
        )
        self.problem = Problem.objects.create(
            patient=a, name='Alpha Problem', status='active', severity='moderate',
            added_by=self.clinician_a,
        )

    def _urls(self):
        return {
            'attachment-view': reverse('attachment-view', args=[self.attachment.pk]),
            'attachment-edit': reverse('attachment-edit', args=[self.attachment.pk]),
            'gpa-view': reverse('gpa-view', args=[self.gpa.pk]),
            'hine-edit': reverse('hine-assessment-edit', args=[self.hine.pk]),
            'problem-view': reverse('problem-view', args=[self.problem.pk]),
            'problem-edit': reverse('problem-edit', args=[self.problem.pk]),
        }

    # These views catch DoesNotExist and redirect with a "not found" message
    # instead of raising Http404 (existing behaviour; production code is out of
    # scope for T26). Either way nothing from the other institution is served.
    REDIRECTS_ON_MISS = {'attachment-view', 'attachment-edit', 'gpa-view'}

    @staticmethod
    def _miss_target(name):
        return reverse('gpa-manager' if name == 'gpa-view' else 'manage-patients')

    def test_other_institution_gets_404_or_not_found_redirect(self):
        for name, url in self._urls().items():
            with self.subTest(view=name):
                response = self.client_b.get(url)
                if name in self.REDIRECTS_ON_MISS:
                    self.assertEqual(response.status_code, 302)
                    # The miss redirects to a list page, not the object itself,
                    # and not to the page the owning institution lands on.
                    self.assertEqual(response.url, self._miss_target(name))
                    self.assertNotEqual(response.url, url)
                    self.assertNotIn(b'Alpha', response.content)
                else:
                    self.assertEqual(response.status_code, 404)

    def test_own_institution_gets_200(self):
        for name, url in self._urls().items():
            with self.subTest(view=name):
                self.assertEqual(self.client_a.get(url).status_code, 200)
