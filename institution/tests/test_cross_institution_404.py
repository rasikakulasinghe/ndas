"""
T26 (GAP-07), F-189: a user of another institution can neither read nor change
patients, videos, attachments, assessments and problems. The owning institution
sends the same requests, so a refusal is not a broken URL or an invalid form.
"""
import json
import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from institution.tests.test_isolation import IsolationTestBase, _VIEW_SETTINGS
from patients.models import (
    Attachment, CDICRecord, DevelopmentalAssessment, GeneralPaediatricAssessment,
    GMAssessment, HINEAssessment, Patient,
)
from problemlist.models import Problem, ProblemAction
from video.models import Video

MP4 = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00' * 2000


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


@override_settings(**_VIEW_SETTINGS)
class CrossInstitutionRecordsTest(IsolationTestBase):
    """Every page and every change of a record, by both institutions."""

    MODELS = (
        Patient, Video, Attachment, GMAssessment, HINEAssessment, DevelopmentalAssessment,
        CDICRecord, GeneralPaediatricAssessment, Problem, ProblemAction,
    )
    # These views answer a miss with a "not found" message on a list page; the others with 404
    MISS_PAGE = {
        'attachment-view': 'manage-patients', 'attachment-edit': 'manage-patients',
        'assessment-view': 'assessment-manager', 'assessment-edit': 'assessment-manager',
        'hine-assessment-view': 'hine-assessment-manager',
        'cdic-assessment-view': 'cdic-assessment-manager', 'cdic-assessment-edit': 'cdic-assessment-manager',
        'da-assessment-view': 'da-assessment-manager', 'da-assessment-edit': 'da-assessment-manager',
        'gpa-view': 'gpa-manager', 'gpa-edit': 'gpa-manager',
    }

    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp(prefix='ndas_cross_write_')
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=media))
        now = timezone.now()
        Patient.objects.filter(pk=self.patient_a.pk).update(dob_tob=now - timedelta(days=60))
        self.patient_a.refresh_from_db()
        self.when = (timezone.localtime() - timedelta(days=2)).strftime('%Y-%m-%dT10:00')
        self.day = self.when[:10]
        own = {'patient': self.patient_a, 'added_by': self.clinician_a}
        self.video, self.assessed_video, self.new_video = (
            Video.objects.create(title=title, recorded_on=now, video_file=self.clip(), **own)
            for title in ('Alpha one', 'Alpha two', 'Alpha three')
        )
        self.attachment = Attachment.objects.create(
            title='Alpha Att', attachment_type='document',
            attachment=SimpleUploadedFile('alpha.txt', b'bytes'), **own)
        self.gma = GMAssessment.objects.create(
            video_file=self.assessed_video, date_of_assessment=now, diagnosis_conclusion='NORMAL', **own)
        self.hine = HINEAssessment.objects.create(
            date_of_assessment=now, score=75, assessment_done_by='Dr H', **own)
        self.da = DevelopmentalAssessment.objects.create(
            date_of_assessment=now, assessment_done_by='Dr D', **own)
        self.cdic = CDICRecord.objects.create(assessment_date=now.date(), **own)
        self.gpa = GeneralPaediatricAssessment.objects.create(
            assessment_date=now, healthcare_provider='Dr G', current_problems='cp',
            physical_examination='pe', investigation_summary='is', prescribed_medications='pm',
            next_plan='np', **own)
        self.problem = Problem.objects.create(
            name='Alpha Problem', status='active', severity='moderate', **own)

    @staticmethod
    def clip():
        return SimpleUploadedFile('clip.mp4', MP4, content_type='video/mp4')

    def pages(self):
        patient = self.patient_a.pk
        return [
            ('view-patient', patient), ('edit-patient', patient),
            ('video:manager-by-patient', patient), ('video:add', patient),
            ('video:view', self.video.pk), ('video:edit', self.video.pk),
            ('attachment-manager-patient', patient),
            ('attachment-view', self.attachment.pk), ('attachment-edit', self.attachment.pk),
            ('assessment-view', self.gma.pk), ('assessment-edit', self.gma.pk),
            ('hine-assessment-add', patient),
            ('hine-assessment-view', self.hine.pk), ('hine-assessment-edit', self.hine.pk),
            ('da-assessment-add', patient),
            ('da-assessment-view', self.da.pk), ('da-assessment-edit', self.da.pk),
            ('cdic-assessment-add', patient),
            ('cdic-assessment-view', self.cdic.pk), ('cdic-assessment-edit', self.cdic.pk),
            ('gpa-add', patient), ('gpa-view', self.gpa.pk), ('gpa-edit', self.gpa.pk),
            ('problem-manager', patient), ('problem-add', patient),
            ('problem-view', self.problem.pk), ('problem-edit', self.problem.pk),
            ('problem-timeline', self.problem.pk), ('problem-action-add', self.problem.pk),
            ('problem-delete', self.problem.pk),
        ]

    def posts(self):
        """(URL name, arguments, valid form data)"""
        patient = self.patient_a
        video = {'title': 'Changed clip', 'recorded_on': self.when}
        gma = {'date_of_assessment': self.when, 'diagnosis_conclusion': 'ABNORMAL'}
        hine = {'date_of_assessment': self.when, 'score': 60, 'assessment_done_by': 'Dr X'}
        da = {'date_of_assessment': self.when, 'assessment_done_by': 'Dr X', 'gm_age_from': 1, 'gm_age_to': 2}
        cdic = {'assessment_date': self.day, 'assessment': 'Changed', 'assessment_done_by': 'Dr X'}
        gpa = {
            'assessment_date': self.when, 'healthcare_provider': 'Dr X', 'current_problems': 'x',
            'physical_examination': 'x', 'investigation_summary': 'x', 'prescribed_medications': 'x',
            'next_plan': 'x',
        }
        problem = {'name': 'Changed problem', 'date_identified': self.day, 'status': 'chronic', 'severity': 'mild'}
        return [
            ('edit-patient', [patient.pk], {
                'bht': patient.bht, 'baby_name': 'Changed Baby', 'mother_name': 'Mother', 'gender': 'Male',
                'dob_tob': timezone.localtime(patient.dob_tob).strftime('%Y-%m-%dT%H:%M'),
                'pog_wks': 38, 'pog_days': 2, 'mo_delivery': patient.mo_delivery, 'apgar_1': 9,
                'apgar_5': 9, 'apgar_10': 9, 'birth_weight': 3000, 'ofc': 33, 'tp_mobile': '0711000001',
            }),
            ('video:add', [patient.pk], {**video, 'title': 'Added clip', 'video_file': self.clip()}),
            ('video:edit', [self.video.pk], video),
            ('video:edit', [self.video.pk], {**video, 'video_file': self.clip()}),
            ('attachment-add', [patient.pk], {
                'title': 'Added', 'attachment': SimpleUploadedFile('note.txt', b'Plain text note.\n')}),
            ('attachment-edit', [self.attachment.pk], {'title': 'Changed'}),
            ('assessment-add', [patient.pk, self.new_video.pk], gma),
            ('assessment-edit', [self.gma.pk], gma),
            ('hine-assessment-add', [patient.pk], hine), ('hine-assessment-edit', [self.hine.pk], hine),
            ('da-assessment-add', [patient.pk], da), ('da-assessment-edit', [self.da.pk], da),
            ('cdic-assessment-add', [patient.pk], cdic), ('cdic-assessment-edit', [self.cdic.pk], cdic),
            ('gpa-add', [patient.pk], gpa), ('gpa-edit', [self.gpa.pk], gpa),
            ('problem-add', [patient.pk], problem), ('problem-edit', [self.problem.pk], problem),
            ('problem-status-change', [self.problem.pk], {'status': 'resolved'}),
            ('problem-action-add', [self.problem.pk], {'action': 'Changed action'}),
            ('problem-delete', [self.problem.pk], {'password': 'Testpass1!'}),
        ]

    def deletes(self):
        """Not here: the endpoints in patients/tests/test_delete_gates.py."""
        return [('video:delete', self.video.pk), ('delete-patient', self.patient_a.pk)]

    def stored(self):
        return {model.__name__: list(model.objects.order_by('pk').values()) for model in self.MODELS}

    def delete(self, client, name, pk):
        return client.delete(
            reverse(name, args=[pk]), data=json.dumps({'password': 'Testpass1!'}),
            content_type='application/json',
        )

    def assert_miss(self, name, response):
        if name in self.MISS_PAGE:
            self.assertRedirects(response, reverse(self.MISS_PAGE[name]), fetch_redirect_response=False)
        else:
            self.assertEqual(response.status_code, 404)

    def test_other_institution_can_read_no_page(self):
        for name, pk in self.pages():
            with self.subTest(name):
                self.assert_miss(name, self.client_b.get(reverse(name, args=[pk])))

    def test_own_institution_can_read_every_page(self):
        for name, pk in self.pages():
            with self.subTest(name):
                self.assertEqual(self.client_a.get(reverse(name, args=[pk])).status_code, 200)

    def test_other_institution_can_change_nothing(self):
        before = self.stored()
        for name, args, data in self.posts():
            with self.subTest(name, data=sorted(data)):
                self.assert_miss(name, self.client_b.post(reverse(name, args=args), data))
                self.assertEqual(self.stored(), before)
        for name, pk in self.deletes():
            with self.subTest(name):
                self.assertEqual(self.delete(self.client_b, name, pk).status_code, 404)
                self.assertEqual(self.stored(), before)

    def test_own_institution_can_make_every_change(self):
        for name, args, data in self.posts():
            with self.subTest(name, data=sorted(data)):
                before = self.stored()
                self.client_a.post(reverse(name, args=args), data)
                self.assertNotEqual(self.stored(), before)
        for name, pk in self.deletes():
            with self.subTest(name):
                self.assertEqual(self.delete(self.client_a, name, pk).status_code, 200)

    def test_problem_export_holds_only_the_own_institution(self):
        for client, expected in ((self.client_a, ['Alpha Problem']), (self.client_b, [])):
            with self.subTest(expected=expected):
                response = client.get(reverse('problem-analysis-export'))
                self.assertEqual(response.status_code, 200)
                sheet = load_workbook(BytesIO(response.content)).active
                cells = [cell for row in sheet.iter_rows(values_only=True) for cell in row]
                self.assertEqual([cell for cell in cells if cell == 'Alpha Problem'], expected)
