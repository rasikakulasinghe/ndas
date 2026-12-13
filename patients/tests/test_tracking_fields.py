"""
patients/tests/test_tracking_fields.py

Regression tests for T6 (ADV-35, EDGE-28, GAP-04 in CODE_REVIEW_FINDINGS.md):
create/edit views must set ``added_by`` (create) and ``last_edit_by``
(create and edit) to the requesting user. Nothing auto-populates these
UserTrackingMixin fields, so a view that forgets them leaves a staff creator
unable to delete their own record (``has_delete_permission`` keys on
``added_by``) and timelines show "Unknown".
"""
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from ndas.custom_codes.delete_helpers import has_delete_permission
from patients.models import (
    Attachment,
    Bookmark,
    DevelopmentalAssessment,
    GeneralPaediatricAssessment,
    Patient,
)

User = get_user_model()

TEMP_MEDIA_ROOT = tempfile.mkdtemp(prefix="ndas_tracking_fields_")

STATIC_OVERRIDE = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
    MEDIA_ROOT=TEMP_MEDIA_ROOT,
)


def _dt_local(value):
    """Format an aware datetime the way a datetime-local input posts it."""
    return timezone.localtime(value).strftime("%Y-%m-%dT%H:%M")


class TrackingFieldsTestBase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA_ROOT, ignore_errors=True)

    def setUp(self):
        cache.clear()  # rate-limit counters live in the cache
        self.client = Client()
        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.creator = User.objects.create_user(
            username="tf_creator",
            password="Testpass1!",
            email="tf_creator@example.com",
            is_staff=True,
            institution=self.institution,
        )
        self.editor = User.objects.create_user(
            username="tf_editor",
            password="Testpass1!",
            email="tf_editor@example.com",
            is_staff=True,
            institution=self.institution,
        )
        self.patient = Patient.objects.create(
            bht="TF-BHT-001",
            baby_name="Tracking Baby",
            mother_name="Tracking Mother",
            dob_tob=timezone.now() - timedelta(days=60),
            gender="Male",
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=33,
            mo_delivery="Normal vaginal delivery (NVD)",
            tp_mobile="0711234588",
            added_by=self.creator,
            last_edit_by=self.creator,
            institution=self.institution,
        )


@STATIC_OVERRIDE
class DevelopmentalAssessmentTrackingTest(TrackingFieldsTestBase):
    def _post_data(self, comment="Initial DA"):
        return {
            "date_of_assessment": _dt_local(timezone.now() - timedelta(days=1)),
            "gm_age_from": 1,
            "gm_age_to": 2,
            "gm_details": "Gross motor notes",
            "assessment_done_by": "Dr Test",
            "comment": comment,
        }

    def test_create_sets_both_tracking_fields(self):
        self.client.force_login(self.creator)
        response = self.client.post(
            reverse("da-assessment-add", kwargs={"pid": self.patient.pk}),
            self._post_data(),
        )
        self.assertEqual(response.status_code, 302)
        da = DevelopmentalAssessment.objects.get(patient=self.patient)
        self.assertEqual(da.added_by, self.creator)
        self.assertEqual(da.last_edit_by, self.creator)

    def test_staff_creator_can_delete_own_record(self):
        self.client.force_login(self.creator)
        self.client.post(
            reverse("da-assessment-add", kwargs={"pid": self.patient.pk}),
            self._post_data(),
        )
        da = DevelopmentalAssessment.objects.get(patient=self.patient)
        self.assertFalse(self.creator.is_superuser)
        self.assertTrue(has_delete_permission(self.creator, da))

    def test_edit_by_other_user_keeps_added_by(self):
        da = DevelopmentalAssessment.objects.create(
            patient=self.patient,
            date_of_assessment=timezone.now() - timedelta(days=2),
            assessment_done_by="Dr Test",
            added_by=self.creator,
            last_edit_by=self.creator,
        )
        self.client.force_login(self.editor)
        response = self.client.post(
            reverse("da-assessment-edit", kwargs={"da_id": da.pk}),
            self._post_data(comment="Edited DA"),
        )
        self.assertEqual(response.status_code, 302)
        da.refresh_from_db()
        self.assertEqual(da.comment, "Edited DA")
        self.assertEqual(da.added_by, self.creator)
        self.assertEqual(da.last_edit_by, self.editor)


@STATIC_OVERRIDE
class GeneralPaediatricAssessmentTrackingTest(TrackingFieldsTestBase):
    def _post_data(self, problems="Initial problems"):
        return {
            "assessment_date": _dt_local(timezone.now() - timedelta(days=1)),
            "healthcare_provider": "Dr Test, Paediatrician",
            "current_problems": problems,
            "physical_examination": "Normal examination",
            "investigation_summary": "None",
            "prescribed_medications": "None",
            "next_plan": "Review in 1 month",
        }

    def test_create_sets_both_tracking_fields(self):
        self.client.force_login(self.creator)
        response = self.client.post(
            reverse("gpa-add", kwargs={"pid": self.patient.pk}),
            self._post_data(),
        )
        self.assertEqual(response.status_code, 302)
        gpa = GeneralPaediatricAssessment.objects.get(patient=self.patient)
        self.assertEqual(gpa.added_by, self.creator)
        self.assertEqual(gpa.last_edit_by, self.creator)

    def test_staff_creator_can_delete_own_record(self):
        self.client.force_login(self.creator)
        self.client.post(
            reverse("gpa-add", kwargs={"pid": self.patient.pk}),
            self._post_data(),
        )
        gpa = GeneralPaediatricAssessment.objects.get(patient=self.patient)
        self.assertFalse(self.creator.is_superuser)
        self.assertTrue(has_delete_permission(self.creator, gpa))

    def test_edit_by_other_user_keeps_added_by(self):
        self.client.force_login(self.creator)
        self.client.post(
            reverse("gpa-add", kwargs={"pid": self.patient.pk}),
            self._post_data(),
        )
        gpa = GeneralPaediatricAssessment.objects.get(patient=self.patient)

        self.client.force_login(self.editor)
        response = self.client.post(
            reverse("gpa-edit", kwargs={"gpa_id": gpa.pk}),
            self._post_data(problems="Edited problems"),
        )
        self.assertEqual(response.status_code, 302)
        gpa.refresh_from_db()
        self.assertEqual(gpa.current_problems, "Edited problems")
        self.assertEqual(gpa.added_by, self.creator)
        self.assertEqual(gpa.last_edit_by, self.editor)


@STATIC_OVERRIDE
class BookmarkEditTrackingTest(TrackingFieldsTestBase):
    def test_owner_edit_sets_last_edit_by_and_keeps_added_by(self):
        bookmark = Bookmark.objects.create(
            title="Owner Bookmark",
            bookmark_type="Patient",
            object_id=self.patient.pk,
            owner=self.creator,
            added_by=self.editor,  # distinct from owner, so an overwrite would show
            last_edit_by=self.editor,
        )
        self.client.force_login(self.creator)
        response = self.client.post(
            reverse("bookmark-edit", kwargs={"pk": bookmark.pk}),
            {"title": "Updated Title", "description": "Updated"},
        )
        self.assertEqual(response.status_code, 302)
        bookmark.refresh_from_db()
        self.assertEqual(bookmark.title, "Updated Title")
        self.assertEqual(bookmark.last_edit_by, self.creator)
        self.assertEqual(bookmark.added_by, self.editor)


@STATIC_OVERRIDE
class AttachmentAddTrackingTest(TrackingFieldsTestBase):
    def test_upload_sets_both_tracking_fields(self):
        self.client.force_login(self.creator)
        upload = SimpleUploadedFile(
            "notes.txt", b"Plain text clinical note.\n", content_type="text/plain"
        )
        response = self.client.post(
            reverse("attachment-add", kwargs={"pid": self.patient.pk}),
            {"title": "Clinical note", "description": "Uploaded", "attachment": upload},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["success"])
        attachment = Attachment.objects.get(patient=self.patient)
        self.assertEqual(attachment.added_by, self.creator)
        self.assertEqual(attachment.last_edit_by, self.creator)
