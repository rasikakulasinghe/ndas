"""ADV-23: video metadata is extracted outside the request."""
import os
import shutil
import tempfile
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from institution.models import Institution
from patients.models import Patient
from video import metadata_jobs
from video.models import Video

User = get_user_model()


class VideoMetadataJobTest(TestCase):
    def setUp(self):
        media = tempfile.mkdtemp(prefix='ndas_vid_test_')
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=media))
        inst = Institution.objects.create(name='Vid H', slug='vid-h')
        user = User.objects.create_user(
            username='vid_u', password='x', is_staff=True, mobile_primary='0770000911', institution=inst,
        )
        patient = Patient.objects.create(
            institution=inst, bht='VID-1', baby_name='B', mother_name='M', gender='Male',
            dob_tob=timezone.now() - timedelta(days=30), mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38, pog_days=0, birth_weight=3000, ofc=34, tp_mobile='0771234567', added_by=user,
        )
        self.video = Video(title='V', patient=patient, added_by=user, last_edit_by=user, recorded_on=timezone.now())
        self.video.video_file.save('v.mp4', ContentFile(b'not really a video'), save=False)

    def test_save_does_not_extract_metadata(self):
        with patch('ndas.custom_codes.custom_methods.extract_video_metadata') as extract, \
                patch('ndas.custom_codes.custom_methods.simple_video_duration_estimate') as estimate:
            self.video.save()
        extract.assert_not_called()
        estimate.assert_not_called()
        self.video.refresh_from_db()
        self.assertIsNone(self.video.duration_seconds)

    def test_command_fills_duration_and_resolution(self):
        self.video.save()
        with patch(
            'video.management.commands.extract_video_metadata.extract_video_metadata',
            return_value={'duration_seconds': 42, 'resolution': '640x480'},
        ):
            call_command('extract_video_metadata', self.video.pk, stdout=StringIO())
        self.video.refresh_from_db()
        self.assertEqual(self.video.duration_seconds, 42)
        self.assertEqual(self.video.resolution, '640x480')

    def test_command_keeps_existing_values(self):
        self.video.duration_seconds = 10
        self.video.resolution = '1x1'
        self.video.save()
        with patch(
            'video.management.commands.extract_video_metadata.extract_video_metadata',
            return_value={'duration_seconds': 42, 'resolution': '640x480'},
        ):
            call_command('extract_video_metadata', self.video.pk, stdout=StringIO())
        self.video.refresh_from_db()
        self.assertEqual((self.video.duration_seconds, self.video.resolution), (10, '1x1'))

    def test_command_with_unreadable_video_changes_nothing(self):
        self.video.save()
        with patch('video.management.commands.extract_video_metadata.extract_video_metadata', return_value=None), \
                patch('video.management.commands.extract_video_metadata.simple_video_duration_estimate',
                      return_value=None):
            call_command('extract_video_metadata', self.video.pk, stdout=StringIO())
        self.video.refresh_from_db()
        self.assertIsNone(self.video.duration_seconds)

    def test_command_with_missing_file_is_quiet(self):
        self.video.save()
        os.remove(self.video.video_file.path)
        call_command('extract_video_metadata', self.video.pk, stdout=StringIO())

    def test_command_unknown_video_errors(self):
        with self.assertRaises(CommandError):
            call_command('extract_video_metadata', 999999)

    def test_schedule_launches_only_after_commit(self):
        with patch('video.metadata_jobs.launch') as launch:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                metadata_jobs.schedule(7)
            launch.assert_not_called()
            callbacks[0]()
            launch.assert_called_once_with(7)

    def test_launch_failure_is_swallowed(self):
        with patch('video.metadata_jobs.launch_manage_command', side_effect=OSError('nope')):
            metadata_jobs.launch(7)  # must not raise
