"""
Integration tests for NDAS application.

Tests complete workflows across multiple apps: patients, video, assessments.
"""
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from patients.models import Patient, GMAssessment, Attachment
from video.models import Video

User = get_user_model()

STATIC_OVERRIDE = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
    RATELIMIT_ENABLE=False,
)


class IntegrationBase(TestCase):
    """A staff user in an institution, with uploads kept in a temp MEDIA_ROOT."""

    def setUp(self):
        media = tempfile.mkdtemp(prefix='ndas_integration_media_')
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

        self.client = Client()
        self.institution = Institution.objects.create(name='Test Hospital', slug='test-hospital')
        self.user = User.objects.create_user(
            username='testdoctor', password='testpass123', email='doctor@test.com',
            first_name='Test', last_name='Doctor', is_staff=True,
            mobile_primary='0770000950', institution=self.institution,
        )
        self.client.force_login(self.user)

    def make_patient(self, bht, name):
        return Patient.objects.create(
            institution=self.institution, bht=bht, baby_name=name, mother_name='Mother',
            gender='Male', dob_tob=timezone.now() - timezone.timedelta(days=60),
            mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234567', added_by=self.user,
        )


@STATIC_OVERRIDE
class PatientWorkflowIntegrationTest(IntegrationBase):
    """Patient creation -> video -> GM assessment -> patient view."""

    def test_complete_patient_workflow(self):
        response = self.client.post(reverse('add-patient'), {
            'bht': 'TEST-BHT-001', 'baby_name': 'Integration Test Baby', 'mother_name': 'Test Mother',
            'gender': 'Male', 'dob_tob': (timezone.now() - timezone.timedelta(days=10)).strftime('%Y-%m-%d %H:%M:%S'),
            'mo_delivery': 'Normal vaginal delivery (NVD)', 'pog_wks': '38', 'pog_days': '0',
            'apgar_1': '10', 'apgar_5': '10', 'apgar_10': '10', 'birth_weight': '3000',
            'ofc': '34', 'tp_mobile': '0771234568',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        patient = Patient.objects.get(bht='TEST-BHT-001')
        self.assertEqual(patient.added_by, self.user)
        self.assertEqual(patient.institution, self.institution)

        video = Video.objects.create(
            patient=patient, title='Integration Test Video', added_by=self.user, last_edit_by=self.user,
            video_file=SimpleUploadedFile('test_video.mp4', b'not a real video', content_type='video/mp4'),
            recorded_on=timezone.now(),
        )
        assessment = GMAssessment.objects.create(
            patient=patient, video_file=video, date_of_assessment=timezone.now(), diagnosis_conclusion='NORMAL',
            added_by=self.user, last_edit_by=self.user,
        )

        response = self.client.get(reverse('view-patient', kwargs={'pk': patient.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(patient.videos.count(), 1)
        self.assertEqual(patient.gm_assessments.count(), 1)
        self.assertEqual(assessment.added_by, self.user)

    def test_patient_list_shows_only_own_institution(self):
        mine = self.make_patient('SEARCH-001', 'Search Baby One')
        other = Institution.objects.create(name='Other Hospital', slug='other-hospital')
        Patient.objects.create(
            institution=other, bht='SEARCH-002', baby_name='Hidden Baby', mother_name='M', gender='Male',
            dob_tob=timezone.now(), mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234569', added_by=self.user,
        )
        response = self.client.get(reverse('manage-patients'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, mine.baby_name)
        self.assertNotContains(response, 'Hidden Baby')

    def test_attachment_upload_integration(self):
        patient = self.make_patient('ATT-001', 'Attachment Baby')
        pdf = SimpleUploadedFile('test_document.pdf', b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n',
                                 content_type='application/pdf')
        response = self.client.post(
            reverse('attachment-add', kwargs={'pid': patient.pk}),
            {'title': 'Test Attachment', 'description': 'Test attachment description', 'attachment': pdf},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        attachment = Attachment.objects.get(patient=patient)
        self.assertEqual(attachment.title, 'Test Attachment')
        self.assertEqual(attachment.added_by, self.user)
        self.assertEqual(attachment.last_edit_by, self.user)


@STATIC_OVERRIDE
class AuthenticationIntegrationTest(IntegrationBase):
    """Login, protected page, logout."""

    def setUp(self):
        super().setUp()
        self.client.logout()

    def test_login_logout_workflow(self):
        response = self.client.post(
            reverse('user-login'), {'username': 'testdoctor', 'password': 'testpass123'}, follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['user'].is_authenticated)

        self.assertEqual(self.client.get(reverse('home')).status_code, 200)

        self.client.post(reverse('user-logout'), follow=True)

        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)


@STATIC_OVERRIDE
class DataConsistencyIntegrationTest(IntegrationBase):
    """User tracking and cascade rules."""

    def test_edit_keeps_added_by_and_sets_last_edit_by(self):
        patient = self.make_patient('TRACK-001', 'Tracking Test Baby')
        editor = User.objects.create_user(
            username='editor', password='testpass123', is_staff=True,
            mobile_primary='0770000951', institution=self.institution,
        )
        self.client.force_login(editor)
        response = self.client.post(reverse('edit-patient', kwargs={'pk': patient.pk}), {
            'bht': 'TRACK-001', 'baby_name': 'Updated Baby Name', 'mother_name': 'Mother',
            'gender': 'Male', 'dob_tob': patient.dob_tob.strftime('%Y-%m-%d %H:%M:%S'),
            'mo_delivery': 'Normal vaginal delivery (NVD)', 'pog_wks': '38', 'pog_days': '0',
            'apgar_1': '10', 'apgar_5': '10', 'apgar_10': '10', 'birth_weight': '3000',
            'ofc': '34', 'tp_mobile': '0771234567',
        })
        self.assertEqual(response.status_code, 302)
        patient.refresh_from_db()
        self.assertEqual(patient.baby_name, 'Updated Baby Name')
        self.assertEqual(patient.added_by, self.user)
        self.assertEqual(patient.last_edit_by, editor)
        self.assertEqual(patient.institution, self.institution)

    def test_deleting_a_patient_cascades_to_its_records(self):
        patient = self.make_patient('CASCADE-001', 'Cascade Test Baby')
        video = Video.objects.create(
            patient=patient, title='Test Video', recorded_on=timezone.now(), added_by=self.user,
            video_file=SimpleUploadedFile('c.mp4', b'x', content_type='video/mp4'),
        )
        assessment = GMAssessment.objects.create(
            patient=patient, video_file=video, date_of_assessment=timezone.now(), added_by=self.user, diagnosis_conclusion='NORMAL',
        )
        patient.delete()
        self.assertFalse(Video.objects.filter(pk=video.pk).exists())
        self.assertFalse(GMAssessment.objects.filter(pk=assessment.pk).exists())


@STATIC_OVERRIDE
class SupersededFileAndMoveEditTest(IntegrationBase):
    """Replacing a file removes the old one and resets the scan; a stale patient edit keeps the institution."""

    PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'

    def _attach(self, patient):
        return self.client.post(
            reverse('attachment-add', kwargs={'pid': patient.pk}),
            {'title': 'First', 'description': 'd',
             'attachment': SimpleUploadedFile('first.pdf', self.PDF, content_type='application/pdf')},
        )

    def test_replacing_an_attachment_deletes_the_old_file_and_resets_the_scan(self):
        patient = self.make_patient('REPL-001', 'Replace Baby')
        self._attach(patient)
        attachment = Attachment.objects.get(patient=patient)
        old_name, storage = attachment.attachment.name, attachment.attachment.storage
        self.assertTrue(storage.exists(old_name))
        # No scanner runs, so an upload is never marked as scanned
        self.assertFalse(attachment.is_scanned)
        self.assertEqual(attachment.scan_result, 'pending')
        # A verdict on the old file must not carry over to the new one
        Attachment.objects.filter(pk=attachment.pk).update(is_scanned=True, scan_result='clean')

        response = self.client.post(
            reverse('attachment-edit', kwargs={'pk': attachment.pk}),
            {'title': 'Second', 'description': 'd',
             'attachment': SimpleUploadedFile('second.pdf', self.PDF + b' ', content_type='application/pdf')},
        )
        self.assertEqual(response.status_code, 302)
        attachment.refresh_from_db()
        self.assertNotEqual(attachment.attachment.name, old_name)
        self.assertFalse(storage.exists(old_name))
        self.assertTrue(storage.exists(attachment.attachment.name))
        self.assertFalse(attachment.is_scanned)
        self.assertEqual(attachment.scan_result, 'pending')

    def test_patient_edit_does_not_write_the_institution_back(self):
        patient = self.make_patient('MOVE-001', 'Move Baby')
        other = Institution.objects.create(name='Dest Hospital', slug='dest-hospital')
        # The form is loaded, then a move happens, then the form is saved.
        Patient.objects.filter(pk=patient.pk).update(institution=other)
        data = {
            'bht': 'MOVE-001', 'baby_name': 'Edited Name', 'mother_name': 'Mother', 'gender': 'Male',
            'dob_tob': patient.dob_tob.strftime('%Y-%m-%d %H:%M:%S'),
            'mo_delivery': 'Normal vaginal delivery (NVD)', 'pog_wks': '38', 'pog_days': '0',
            'apgar_1': '10', 'apgar_5': '10', 'apgar_10': '10', 'birth_weight': '3000',
            'ofc': '34', 'tp_mobile': '0771234567',
        }
        # The staff user's own institution no longer holds the patient, so the
        # view must refuse rather than edit it; the institution stays "other".
        self.client.post(reverse('edit-patient', kwargs={'pk': patient.pk}), data)
        patient.refresh_from_db()
        self.assertEqual(patient.institution, other)
