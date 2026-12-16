"""
patients/tests/test_models.py

Regression tests for Patient.getRC — part of spec-fix-medical-data-correctness.

Patient.getRC previously fetched the "latest" HINE score via
`HINEAssessment.objects.filter(patient=self).last()`. Since
HINEAssessment.Meta.ordering is `["-date_of_assessment"]` (descending),
`.last()` returned the OLDEST record instead of the newest, so the
physiotherapy-referral recommendation was computed from stale data.
The fix reuses `Patient.get_latest_hine_assessment()`, which orders
explicitly and takes `.first()`.
"""
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone

from django.core.exceptions import ValidationError

from patients.models import (
    Bookmark,
    Patient,
    HINEAssessment,
    GMAssessment,
    DevelopmentalAssessment,
)
from video.models import Video

User = get_user_model()


class PatientGetRCTest(TestCase):
    """Regression tests for the getRC stale-HINE-record fix."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='rc_user',
            password='Testpass1!',
            email='rc_user@example.com',
            is_staff=True,
        )
        self.patient = Patient.objects.create(
            bht='BHT-RC-001',
            baby_name='RC Baby',
            mother_name='RC Mother',
            gender='Male',
            dob_tob=timezone.now() - timezone.timedelta(days=365),
            mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=34,
            tp_mobile='0771234567',
            added_by=self.user,
        )

    def test_getrc_uses_most_recent_hine_score_not_oldest(self):
        """
        With HINE records on 2026-01-01 (score=50) and 2026-06-01 (score=75),
        getRC's physiotherapy-indication check must use the newest score (75),
        not the oldest (50).
        """
        older = timezone.make_aware(timezone.datetime(2026, 1, 1))
        newer = timezone.make_aware(timezone.datetime(2026, 6, 1))

        # Make isLastGMANormal False so is_pt_indicated's display actually
        # depends on last_hine_score (otherwise the GMA-normal short-circuit
        # would mask the getRC bug this test targets).
        video = Video.objects.create(
            patient=self.patient,
            title='RC Test Video',
            recorded_on=older,
            added_by=self.user,
        )
        GMAssessment.objects.create(
            patient=self.patient,
            video_file=video,
            date_of_assessment=older,
            diagnosis_conclusion='ABNORMAL',
            added_by=self.user,
        )

        HINEAssessment.objects.create(
            patient=self.patient,
            date_of_assessment=older,
            score=50,
            assessment_done_by='Dr. Old',
            added_by=self.user,
        )
        HINEAssessment.objects.create(
            patient=self.patient,
            date_of_assessment=newer,
            score=75,
            assessment_done_by='Dr. New',
            added_by=self.user,
        )

        # Sanity check: .last() on the model's default ordering would
        # return the OLDEST record (the pre-fix bug) since ordering is
        # `["-date_of_assessment"]` (descending).
        self.assertEqual(
            HINEAssessment.objects.filter(patient=self.patient).last().score, 50
        )
        # The correct "latest" lookup used by the fix:
        self.assertEqual(self.patient.get_latest_hine_assessment().score, 75)

        rc = self.patient.getRC
        self.assertIsNot(rc, False, "getRC should return the status list, not False")
        is_pt_indicated = rc[5]
        # score=75 is > 73 (Normal per HINEAssessment.is_normal), so the
        # physiotherapy-referral message must NOT be displayed once the
        # newest score is used (it would be displayed if the stale score
        # of 50 were used instead).
        self.assertFalse(is_pt_indicated['display'])

    def test_getrc_no_hine_records_score_defaults_to_zero(self):
        """
        With no HINEAssessment rows, last_hine_score must default to 0 (a
        comparable int < 73), not None or anything else the `< 73` comparison
        below it would choke on. isLastGMANormal returns True with zero GMA
        records, which would itself block is_pt_indicated regardless of
        last_hine_score — so an abnormal GMA is added here (same pattern as
        the test above) to make is_pt_indicated['display'] actually observe
        last_hine_score's default value, not just short-circuit past it.
        """
        video = Video.objects.create(
            patient=self.patient,
            title='RC No-HINE Test Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )
        GMAssessment.objects.create(
            patient=self.patient,
            video_file=video,
            date_of_assessment=timezone.now(),
            diagnosis_conclusion='ABNORMAL',
            added_by=self.user,
        )
        self.assertIsNone(self.patient.get_latest_hine_assessment())

        rc = self.patient.getRC
        self.assertIsNot(rc, False, "getRC should not raise/return False with no HINE records")
        is_pt_indicated = rc[5]
        self.assertTrue(
            is_pt_indicated['display'],
            "last_hine_score must default to 0 (< 73) so an abnormal-GMA, "
            "no-HINE patient is still flagged for physiotherapy referral",
        )


class LatestAssessmentTiebreakerTest(TestCase):
    """
    Regression tests for get_latest_gma_assessment/hine_assessment/da_assessment's
    -id tiebreaker.

    All three previously ordered only by `-date_of_assessment`, which is
    nondeterministic when two records for the same patient share the exact
    same date_of_assessment. Adding `-id` as a secondary sort key makes
    "latest" deterministically mean "most recently created among ties".
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username='tiebreak_user',
            password='Testpass1!',
            email='tiebreak_user@example.com',
            is_staff=True,
        )
        self.patient = Patient.objects.create(
            bht='BHT-TB-001',
            baby_name='Tiebreak Baby',
            mother_name='Tiebreak Mother',
            gender='Male',
            dob_tob=timezone.now() - timezone.timedelta(days=200),
            mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=34,
            tp_mobile='0771234568',
            added_by=self.user,
        )
        # Must fall after the patient's birth (Video.clean rejects earlier dates)
        self.same_date = self.patient.dob_tob + timezone.timedelta(days=100)

    def test_get_latest_gma_assessment_breaks_tie_by_id(self):
        # video_file has a one-to-one uniqueness constraint on GMAssessment,
        # so the two tied assessments each need their own video.
        video_a = Video.objects.create(
            patient=self.patient,
            title='Tiebreak Video A',
            recorded_on=self.same_date,
            added_by=self.user,
        )
        video_b = Video.objects.create(
            patient=self.patient,
            title='Tiebreak Video B',
            recorded_on=self.same_date,
            added_by=self.user,
        )
        GMAssessment.objects.create(
            patient=self.patient,
            video_file=video_a,
            date_of_assessment=self.same_date,
            diagnosis_conclusion='NORMAL',
            added_by=self.user,
        )
        newest = GMAssessment.objects.create(
            patient=self.patient,
            video_file=video_b,
            date_of_assessment=self.same_date,
            diagnosis_conclusion='ABNORMAL',
            added_by=self.user,
        )
        self.assertEqual(self.patient.get_latest_gma_assessment().pk, newest.pk)

    def test_get_latest_hine_assessment_breaks_tie_by_id(self):
        HINEAssessment.objects.create(
            patient=self.patient,
            date_of_assessment=self.same_date,
            score=50,
            assessment_done_by='Dr. First',
            added_by=self.user,
        )
        newest = HINEAssessment.objects.create(
            patient=self.patient,
            date_of_assessment=self.same_date,
            score=75,
            assessment_done_by='Dr. Second',
            added_by=self.user,
        )
        self.assertEqual(self.patient.get_latest_hine_assessment().pk, newest.pk)

    def test_get_latest_da_assessment_breaks_tie_by_id(self):
        DevelopmentalAssessment.objects.create(
            patient=self.patient,
            date_of_assessment=self.same_date,
            added_by=self.user,
        )
        newest = DevelopmentalAssessment.objects.create(
            patient=self.patient,
            date_of_assessment=self.same_date,
            added_by=self.user,
        )
        self.assertEqual(self.patient.get_latest_da_assessment().pk, newest.pk)


class BookmarkVideoMappingTest(TestCase):
    """
    Regression tests for Bookmark's model_mapping: bookmark_type='Video'
    previously mapped to ("patients", "Video") instead of ("video", "Video")
    — Video actually lives in the video app. apps.get_model("patients",
    "Video") raised LookupError, silently swallowed by a broad except in
    both _validate_bookmarked_object and _get_bookmarked_object, so a
    Video-type bookmark's existence was never actually validated and
    bookmarked_object always resolved to None.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username='bm_video_user',
            password='Testpass1!',
            email='bm_video_user@example.com',
            is_staff=True,
        )
        self.patient = Patient.objects.create(
            bht='BHT-BMV-001',
            baby_name='Bookmark Video Baby',
            mother_name='Bookmark Video Mother',
            gender='Male',
            dob_tob=timezone.now() - timezone.timedelta(days=30),
            mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=34,
            tp_mobile='0771234567',
            added_by=self.user,
        )
        self.video = Video.objects.create(
            patient=self.patient,
            title='Bookmark Mapping Test Video',
            recorded_on=timezone.now(),
            added_by=self.user,
        )

    def test_video_bookmark_with_existing_object_id_is_valid(self):
        bookmark = Bookmark(
            title='Valid Video Bookmark',
            bookmark_type='Video',
            object_id=self.video.pk,
            added_by=self.user,
        )
        bookmark.save()  # must not raise
        self.assertTrue(Bookmark.objects.filter(pk=bookmark.pk).exists())

    def test_video_bookmark_with_nonexistent_object_id_is_rejected(self):
        """Existence validation must actually run for Video bookmarks now."""
        bogus_id = self.video.pk + 99999
        bookmark = Bookmark(
            title='Invalid Video Bookmark',
            bookmark_type='Video',
            object_id=bogus_id,
            added_by=self.user,
        )
        with self.assertRaises(ValidationError):
            bookmark.save()

    def test_video_bookmarked_object_resolves_to_the_video(self):
        bookmark = Bookmark.objects.create(
            title='Resolvable Video Bookmark',
            bookmark_type='Video',
            object_id=self.video.pk,
            added_by=self.user,
        )
        self.assertEqual(bookmark.bookmarked_object, self.video)
        self.assertEqual(bookmark.bookmarked_object_title, self.video.title)

    def test_patient_bookmark_with_nonexistent_object_id_is_rejected(self):
        """
        Regression: existence validation must actually run for EVERY
        bookmark_type, not just Video — the deliberately-raised
        ValidationError was previously swallowed by the same broad except
        that catches genuine model-lookup failures, for any bookmark_type.
        """
        bogus_id = self.patient.pk + 99999
        bookmark = Bookmark(
            title='Invalid Patient Bookmark',
            bookmark_type='Patient',
            object_id=bogus_id,
            added_by=self.user,
        )
        with self.assertRaises(ValidationError):
            bookmark.save()


class AttachmentMetadataRefreshTest(TestCase):
    """T7 (ADV-36, EDGE-29): replacing an attachment's file must refresh
    file_size, original_filename and mime_type, not keep the old values."""

    def setUp(self):
        import shutil
        import tempfile
        from django.test import override_settings

        self._media = tempfile.mkdtemp()
        self._override = override_settings(MEDIA_ROOT=self._media)
        self._override.enable()
        self.addCleanup(shutil.rmtree, self._media, ignore_errors=True)
        self.addCleanup(self._override.disable)

        self.user = User.objects.create_user(
            username='att_meta_user', password='Testpass1!',
            email='att_meta_user@example.com', is_staff=True,
        )
        self.patient = Patient.objects.create(
            bht='BHT-ATT-001', baby_name='Attachment Baby', mother_name='Mother',
            gender='Male', dob_tob=timezone.now() - timezone.timedelta(days=30),
            mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234567', added_by=self.user,
        )

    def _make(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from patients.models import Attachment
        return Attachment.objects.create(
            patient=self.patient, title='Notes', attachment_type='document',
            attachment=SimpleUploadedFile('first.txt', b'abc', content_type='text/plain'),
            added_by=self.user, last_edit_by=self.user,
        )

    def test_replacing_file_refreshes_metadata(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        att = self._make()
        self.assertEqual(att.file_size, 3)
        att = type(att).objects.get(pk=att.pk)
        att.attachment = SimpleUploadedFile('second.txt', b'0123456789', content_type='text/plain')
        att.save()
        att.refresh_from_db()
        self.assertEqual(att.file_size, 10)
        self.assertIn('second', att.original_filename)
        self.assertEqual(att.mime_type, 'text/plain')

    def test_plain_edit_keeps_metadata(self):
        att = self._make()
        att = type(att).objects.get(pk=att.pk)
        size, name = att.file_size, att.original_filename
        att.title = 'Renamed'
        att.save()
        att.refresh_from_db()
        self.assertEqual((att.file_size, att.original_filename), (size, name))
