"""CR-08: the Django admin pages of clinical records follow the rules of the app."""
import os
import shutil
import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from patients.models import (
    Attachment, Bookmark, DiagnosisList, GMAssessment, HINEAssessment, IndicationsForGMA, Patient,
)
from video.models import Video

User = get_user_model()

PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'
MP4 = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00' * 2000


@override_settings(
    RATELIMIT_ENABLE=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class RecordAdminTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp(prefix='ndas_admin_fix_')
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        self.launch = self.enterContext(patch('video.metadata_jobs.launch_manage_command'))

        self.home = Institution.objects.create(name='Home H', slug='home-h')
        self.other = Institution.objects.create(name='Other H', slug='other-h')
        self.superuser = User.objects.create_superuser(
            username='adm_super', password='x', mobile_primary='0770000941',
        )
        self.staff = User.objects.create_user(
            username='adm_staff', password='x', mobile_primary='0770000942',
            is_staff=True, institution=self.home,
        )
        self.staff.user_permissions.set(
            Permission.objects.filter(content_type__app_label__in=('patients', 'video'))
        )
        self.uploader = User.objects.create_user(
            username='adm_up', password='x', mobile_primary='0770000943', institution=self.home,
        )
        self.patient = self.make_patient('HOME-1', self.home)
        self.foreign = self.make_patient('OTHER-1', self.other)
        self.client.force_login(self.staff)

    def make_patient(self, bht, institution):
        return Patient.objects.create(
            institution=institution, bht=bht, baby_name=f'Baby {bht}', mother_name='M',
            gender='Male', dob_tob=timezone.now() - timedelta(days=60),
            mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234567', added_by=self.uploader,
        )

    def make_video(self, patient, title='Clip'):
        return Video.objects.create(
            patient=patient, title=title, recorded_on=timezone.now() - timedelta(days=5),
            video_file=SimpleUploadedFile('clip.mp4', MP4), added_by=self.uploader,
        )

    def make_attachment(self, patient):
        return Attachment.objects.create(
            patient=patient, title='Scan', attachment=SimpleUploadedFile('scan.pdf', PDF),
            added_by=self.uploader,
        )

    @staticmethod
    def url(model, page, *args):
        return reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_{page}', args=args)

    def form_values(self, url):
        """What a browser would send back from this page."""
        form = self.client.get(url).context['adminform'].form
        data = {}
        for bound in form:
            value = bound.value()
            if bound.field.widget.needs_multipart_form or value is None or value is False:
                continue
            widgets = getattr(bound.field.widget, 'widgets', None)
            if widgets:
                for name, part in zip(bound.field.widget.widgets_names, bound.field.widget.decompress(value)):
                    data[bound.html_name + name] = str(part)
            else:
                data[bound.html_name] = value
        return data

    def post(self, url, _expect_errors=False, **changes):
        response = self.client.post(url, {**self.form_values(url), **changes})
        if _expect_errors:
            self.assertEqual(response.status_code, 200)
            return response.context['adminform'].form.errors
        if response.status_code == 200:
            self.fail(response.context['adminform'].form.errors)
        self.assertEqual(response.status_code, 302)
        return None

    def split(self, name, value):
        value = timezone.localtime(value)
        return {f'{name}_0': value.strftime('%Y-%m-%d'), f'{name}_1': value.strftime('%H:%M:%S')}

    # All pages

    def test_every_page_opens(self):
        """The attachment page named a field that does not exist and failed."""
        video, attachment = self.make_video(self.patient), self.make_attachment(self.patient)
        self.client.force_login(self.superuser)
        from django.contrib import admin
        for model in admin.site._registry:
            if model._meta.app_label not in ('patients', 'video'):
                continue
            for page in ('changelist', 'add'):
                with self.subTest(model=model.__name__, page=page):
                    self.assertEqual(self.client.get(self.url(model, page)).status_code, 200)
        for record in (self.patient, video, attachment):
            with self.subTest(record=record):
                url = self.url(type(record), 'change', record.pk)
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_author_and_editor_are_recorded_and_not_editable(self):
        self.post(
            self.url(HINEAssessment, 'add'), patient=self.patient.pk, score=70,
            assessment_done_by='Dr A', comment='', added_by=self.uploader.pk,
            **self.split('date_of_assessment', timezone.now()),
        )
        record = HINEAssessment.objects.get()
        self.assertEqual((record.added_by, record.last_edit_by), (self.staff, self.staff))

        HINEAssessment.objects.update(added_by=self.uploader, last_edit_by=self.uploader)
        self.post(self.url(HINEAssessment, 'change', record.pk), score=71, added_by=self.staff.pk)
        record.refresh_from_db()
        self.assertEqual((record.added_by, record.last_edit_by), (self.uploader, self.staff))

    def test_shared_lists_record_the_author(self):
        self.client.force_login(self.superuser)
        self.post(self.url(DiagnosisList, 'add'), abr='CP', title='Cerebral palsy', description='x')
        self.post(self.url(IndicationsForGMA, 'add'), title='Asphyxia', level='High', description='x')
        for record in (DiagnosisList.objects.get(abr='CP'), IndicationsForGMA.objects.get(title='Asphyxia')):
            self.assertEqual((record.added_by, record.last_edit_by), (self.superuser, self.superuser))

    # Institution

    def test_staff_see_only_their_institution(self):
        records = {}
        for patient in (self.patient, self.foreign):
            records[patient] = [
                patient, self.make_video(patient), self.make_attachment(patient),
                HINEAssessment.objects.create(
                    patient=patient, date_of_assessment=timezone.now(), score=70, assessment_done_by='A',
                ),
            ]
        for own, foreign in zip(records[self.patient], records[self.foreign]):
            with self.subTest(model=type(own).__name__):
                result = self.client.get(self.url(type(own), 'changelist')).context['cl'].queryset
                self.assertEqual(list(result), [own])
                self.assertEqual(self.client.get(self.url(type(own), 'change', own.pk)).status_code, 200)
                # Admin redirects to its index for a record it cannot find
                self.assertEqual(
                    self.client.get(self.url(type(own), 'change', foreign.pk)).status_code, 302)

        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(self.url(Video, 'changelist')).context['cl'].queryset.count(), 2)

    def test_staff_without_institution_see_nothing(self):
        User.objects.filter(pk=self.staff.pk).update(institution=None)
        result = self.client.get(self.url(Patient, 'changelist')).context['cl'].queryset
        self.assertEqual(result.count(), 0)

    def test_staff_cannot_pick_a_foreign_patient(self):
        errors = self.post(
            self.url(HINEAssessment, 'add'), _expect_errors=True, patient=self.foreign.pk, score=70,
            assessment_done_by='Dr A', **self.split('date_of_assessment', timezone.now()),
        )
        self.assertIn('patient', errors)

    def test_bookmarks_are_limited_by_owner(self):
        stranger = User.objects.create_user(
            username='adm_far', password='x', mobile_primary='0770000944', institution=self.other,
        )
        own, _far = [
            Bookmark.objects.create(title='B', bookmark_type='Patient', object_id=p.pk, owner=u)
            for p, u in ((self.patient, self.staff), (self.foreign, stranger))
        ]
        result = self.client.get(self.url(Bookmark, 'changelist')).context['cl'].queryset
        self.assertEqual(list(result), [own])

    # Patients

    def new_patient_values(self, **values):
        return {
            'bht': 'NEW-1', 'baby_name': 'New', 'mother_name': 'M', 'gender': 'Male',
            'pog_wks': 38, 'pog_days': 0, 'mo_delivery': 'Normal vaginal delivery (NVD)',
            'birth_weight': 3000, 'ofc': 34, 'tp_mobile': '0771234567',
            **self.split('dob_tob', timezone.now() - timedelta(days=3)), **values,
        }

    def test_new_patient_needs_an_institution(self):
        url = self.url(Patient, 'add')
        errors = self.post(url, _expect_errors=True, **self.new_patient_values())
        self.assertIn('institution', errors)
        errors = self.post(
            url, _expect_errors=True, **self.new_patient_values(institution=self.other.pk))
        self.assertIn('institution', errors)
        self.post(url, **self.new_patient_values(institution=self.home.pk))
        self.assertEqual(Patient.objects.get(bht='NEW-1').institution, self.home)

    def test_institution_of_a_patient_is_read_only(self):
        self.client.force_login(self.superuser)
        self.post(self.url(Patient, 'change', self.patient.pk), institution=self.other.pk)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.institution, self.home)

    def test_duplicate_identifier_is_a_form_error(self):
        second = self.make_patient('HOME-2', self.home)
        errors = self.post(
            self.url(Patient, 'change', second.pk), _expect_errors=True, bht='HOME-1')
        self.assertTrue(errors)
        second.refresh_from_db()
        self.assertEqual(second.bht, 'HOME-2')

    # GM assessments

    def gma_values(self, **values):
        return {
            'patient': self.patient.pk, 'video_file': self.make_video(self.patient).pk,
            'diagnosis_conclusion': 'ABNORMAL', 'management_plan': 'x',
            **self.split('date_of_assessment', timezone.now()), **values,
        }

    def test_gma_conclusion_is_asked_for_and_stored(self):
        url = self.url(GMAssessment, 'add')
        self.post(url, **self.gma_values(diagnosis=[]))
        self.assertEqual(GMAssessment.objects.get().diagnosis_conclusion, 'ABNORMAL')

    def test_gma_normal_must_agree_with_the_diagnoses(self):
        abnormal = DiagnosisList.objects.create(abr='XX', title='Cramped', description='x')
        errors = self.post(
            self.url(GMAssessment, 'add'), _expect_errors=True,
            **self.gma_values(diagnosis_conclusion='NORMAL', diagnosis=[abnormal.pk]),
        )
        self.assertIn('diagnosis_conclusion', errors)

    def test_gma_video_must_be_of_the_patient(self):
        second = self.make_patient('HOME-2', self.home)
        errors = self.post(
            self.url(GMAssessment, 'add'), _expect_errors=True, **self.gma_values(patient=second.pk))
        self.assertIn('video_file', errors)

    # Videos and attachments

    def test_video_and_its_patient_cannot_be_deleted_here(self):
        video = self.make_video(self.patient)
        self.client.force_login(self.superuser)
        self.assertEqual(
            self.client.post(self.url(Video, 'delete', video.pk), {'post': 'yes'}).status_code, 403)
        self.client.post(self.url(Patient, 'delete', self.patient.pk), {'post': 'yes'})
        self.assertTrue(Patient.objects.filter(pk=self.patient.pk).exists())
        self.assertTrue(Video.objects.filter(pk=video.pk).exists())

    def test_attachment_cannot_be_deleted_here(self):
        attachment = self.make_attachment(self.patient)
        self.client.force_login(self.superuser)
        response = self.client.post(self.url(Attachment, 'delete', attachment.pk), {'post': 'yes'})
        self.assertEqual(response.status_code, 403)

    def test_only_the_uploader_or_a_superuser_can_replace_a_file(self):
        for record, field, name, content in (
            (self.make_video(self.patient), 'video_file', 'new.mp4', MP4),
            (self.make_attachment(self.patient), 'attachment', 'new.pdf', PDF),
        ):
            with self.subTest(model=type(record).__name__):
                old_name = getattr(record, field).name
                self.post(
                    self.url(type(record), 'change', record.pk), title='Better title',
                    **{field: SimpleUploadedFile(name, content)},
                )
                record.refresh_from_db()
                self.assertEqual(record.title, 'Better title')
                self.assertEqual(getattr(record, field).name, old_name)

    def test_pages_open_with_view_permission_only(self):
        self.staff.user_permissions.set(Permission.objects.filter(codename__startswith='view_'))
        for record in (self.make_video(self.patient), self.make_attachment(self.patient), self.patient):
            with self.subTest(model=type(record).__name__):
                response = self.client.get(self.url(type(record), 'change', record.pk))
                self.assertEqual(response.status_code, 200)

    def test_video_page_checks_the_file_and_escapes_its_name(self):
        self.client.force_login(self.superuser)
        video = self.make_video(self.patient)
        errors = self.post(
            self.url(Video, 'change', video.pk), _expect_errors=True,
            video_file=SimpleUploadedFile('a.mp4', b'only text ' * 200),
        )
        self.assertIn('video_file', errors)
        Video.objects.filter(pk=video.pk).update(video_file='videos/<b>x.mp4')
        response = self.client.get(self.url(Video, 'change', video.pk))
        self.assertNotContains(response, 'videos/<b>x.mp4')
        self.assertContains(response, 'videos/&lt;b&gt;x.mp4')

    def test_replaced_files_are_read_again_and_the_old_ones_removed(self):
        self.client.force_login(self.superuser)
        video, attachment = self.make_video(self.patient), self.make_attachment(self.patient)
        Video.objects.filter(pk=video.pk).update(duration_seconds=9, resolution='1x1')
        old = [video.video_file.path, attachment.attachment.path]
        with self.captureOnCommitCallbacks(execute=True):
            self.post(
                self.url(Video, 'change', video.pk), video_file=SimpleUploadedFile('new.mp4', MP4))
            self.post(
                self.url(Attachment, 'change', attachment.pk),
                attachment=SimpleUploadedFile('note.txt', b'plain text'),
            )
        video.refresh_from_db()
        attachment.refresh_from_db()
        self.assertIsNone(video.duration_seconds)
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual(attachment.attachment_type, 'document')
        self.assertEqual([os.path.exists(path) for path in old], [False, False])
        self.assertTrue(os.path.exists(video.video_file.path))
        self.assertTrue(os.path.exists(attachment.attachment.path))

    def test_change_without_a_new_file_keeps_the_file(self):
        attachment = self.make_attachment(self.patient)
        with self.captureOnCommitCallbacks(execute=True):
            self.post(self.url(Attachment, 'change', attachment.pk), title='Better title')
        attachment.refresh_from_db()
        self.assertEqual(attachment.title, 'Better title')
        self.assertTrue(os.path.exists(attachment.attachment.path))

    def test_attachment_can_be_added(self):
        self.post(
            self.url(Attachment, 'add'), title='New', patient=self.patient.pk,
            attachment=SimpleUploadedFile('new.pdf', PDF),
        )
        attachment = Attachment.objects.get()
        self.assertEqual((attachment.attachment_type, attachment.added_by), ('pdf', self.staff))
