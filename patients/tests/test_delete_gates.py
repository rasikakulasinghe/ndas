"""
T26 (GAP-02): delete-permission and institution-scope gates on all 8
password-confirmed DELETE endpoints.

For each endpoint: a same-institution staff user who did not create the row
gets 403 (row survives), the owner succeeds, and a user from another
institution gets 404 (row survives).
"""
import shutil
import tempfile
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from patients.models import (
    Attachment, Bookmark, CDICRecord, DevelopmentalAssessment,
    GeneralPaediatricAssessment, GMAssessment, HINEAssessment, Patient,
)
from problemlist.models import Problem
from video.models import Video

User = get_user_model()
PASSWORD = 'Testpass1!'


@override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    RATELIMIT_ENABLE=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class DeleteGateTest(TestCase):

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
        self.inst = Institution.objects.create(name='Gate Hospital', slug='gate-hospital')
        self.far_inst = Institution.objects.create(name='Far Gate', slug='far-gate')
        self.owner = self._user('gate_owner', self.inst)
        self.non_owner = self._user('gate_other', self.inst)
        self.outsider = self._user('gate_far', self.far_inst)

        now = timezone.now()
        self.patient = Patient.objects.create(
            bht='GATE-001', baby_name='Gate Baby', mother_name='Gate Mother',
            dob_tob=now - timedelta(days=60), gender='Male', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=33, mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234588', institution=self.inst, added_by=self.owner,
        )
        video = Video.objects.create(
            patient=self.patient, title='Gate Video', recorded_on=now, added_by=self.owner,
            video_file=SimpleUploadedFile('gate.mp4', b'bytes'),
        )
        p = self.patient
        self.rows = {
            'assessment': (
                GMAssessment.objects.create(
                    patient=p, video_file=video, date_of_assessment=now,
                    diagnosis_conclusion='NORMAL', added_by=self.owner),
                'assessment-delete'),
            'attachment': (
                Attachment.objects.create(
                    patient=p, title='Gate Att', attachment_type='document',
                    attachment=SimpleUploadedFile('gate.txt', b'bytes'), added_by=self.owner),
                'attachment-delete'),
            'cdic': (
                CDICRecord.objects.create(
                    patient=p, assessment_date=now.date(), added_by=self.owner),
                'cdic-assessment-delete'),
            'hine': (
                HINEAssessment.objects.create(
                    patient=p, date_of_assessment=now, score=75,
                    assessment_done_by='Dr H', added_by=self.owner),
                'hine-assessment-delete'),
            'da': (
                DevelopmentalAssessment.objects.create(
                    patient=p, date_of_assessment=now,
                    assessment_done_by='Dr D', added_by=self.owner),
                'da-assessment-delete'),
            'gpa': (
                GeneralPaediatricAssessment.objects.create(
                    patient=p, assessment_date=now, healthcare_provider='Dr G',
                    current_problems='cp', physical_examination='pe',
                    investigation_summary='is', prescribed_medications='pm',
                    next_plan='np', added_by=self.owner),
                'gpa-delete'),
            'problem': (
                Problem.objects.create(
                    patient=p, name='Gate Problem', status='active',
                    severity='moderate', added_by=self.owner),
                'problem-delete'),
            'bookmark': (
                Bookmark.objects.create(
                    title='Gate Bookmark', bookmark_type='Patient', object_id=p.pk,
                    owner=self.owner, added_by=self.owner),
                'bookmark-delete'),
            # Public bookmark: visible to a same-institution non-owner, so the
            # request reaches has_delete_permission (403), and the owner__institution
            # scope is what hides it from another institution (404).
            'bookmark_public': (
                Bookmark.objects.create(
                    title='Gate Public Bookmark', bookmark_type='Patient', object_id=p.pk,
                    owner=self.owner, added_by=self.owner, is_public=True),
                'bookmark-delete'),
        }

    @staticmethod
    def _user(username, institution):
        return User.objects.create_user(
            username=username, password=PASSWORD, email=f'{username}@example.com',
            is_staff=True, institution=institution,
        )

    def _delete(self, user, key):
        obj, url_name = self.rows[key]
        self.client.force_login(user)
        return self.client.delete(
            reverse(url_name, args=[obj.pk]),
            data=json.dumps({'password': PASSWORD}),
            content_type='application/json',
        )

    def _exists(self, key):
        obj, _ = self.rows[key]
        return type(obj).objects.filter(pk=obj.pk).exists()

    def test_non_owner_staff_gets_403_and_row_survives(self):
        for key in self.rows:
            with self.subTest(endpoint=key):
                response = self._delete(self.non_owner, key)
                # A private bookmark is hidden from non-owners (404) before the
                # permission check; the public one reaches it (403).
                expected = 404 if key == 'bookmark' else 403
                self.assertEqual(response.status_code, expected, msg=response.content)
                self.assertTrue(self._exists(key))

    def test_other_institution_user_gets_404_and_row_survives(self):
        for key in self.rows:
            with self.subTest(endpoint=key):
                response = self._delete(self.outsider, key)
                self.assertEqual(response.status_code, 404)
                self.assertTrue(self._exists(key))

    def test_owner_can_delete(self):
        for key in self.rows:
            with self.subTest(endpoint=key):
                response = self._delete(self.owner, key)
                self.assertEqual(response.status_code, 200, msg=response.content)
                self.assertTrue(response.json().get('success'), msg=response.content)
                self.assertFalse(self._exists(key))
