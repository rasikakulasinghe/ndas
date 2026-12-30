"""CR-08: video upload rules, replaced files, metadata status and list filters."""
import os
import shutil
import tempfile
from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from patients.models import GMAssessment, Patient
from video import metadata_jobs
from video.forms import VideoForm
from video.models import Video

User = get_user_model()

MP4 = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00' * 2000
AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
READ = 'video.management.commands.extract_video_metadata.extract_video_metadata'
READ_ALL = 'video.management.commands.fix_video_durations.extract_video_metadata'


@override_settings(
    RATELIMIT_ENABLE=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class VideoTestCase(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp(prefix='ndas_video_fix_')
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        self.launch = self.enterContext(patch('video.metadata_jobs.launch_manage_command'))

        self.institution = Institution.objects.create(name='Fix H', slug='fix-h')
        self.user = self.make_user('fix_owner', '0770000921')
        self.colleague = self.make_user('fix_colleague', '0770000922')
        self.patient = self.make_patient('FIX-1')
        # After the birth date in make_patient, and the same in every form of a test
        self.recorded_on = (timezone.localtime() - timedelta(days=20)).strftime('%Y-%m-%dT10:00')
        self.client.force_login(self.user)

    def make_user(self, username, mobile):
        return User.objects.create_user(
            username=username, password='x', mobile_primary=mobile, institution=self.institution,
        )

    def make_patient(self, bht):
        return Patient.objects.create(
            institution=self.institution, bht=bht, baby_name=f'Baby {bht}', mother_name='M',
            gender='Male', dob_tob=timezone.now() - timedelta(days=60),
            mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234567', added_by=self.user,
        )

    def make_video(self, title='First', **values):
        values.setdefault('patient', self.patient)
        values.setdefault('added_by', self.user)
        values.setdefault('recorded_on', timezone.now() - timedelta(days=10))
        return Video.objects.create(
            title=title, last_edit_by=values['added_by'], video_file=self.upload(), **values,
        )

    @staticmethod
    def upload(name='clip.mp4', content=MP4):
        return SimpleUploadedFile(name, content, content_type='video/mp4')

    def form_data(self, **values):
        data = {'title': 'New clip', 'recorded_on': self.recorded_on, 'description': ''}
        data.update(values)
        return data

    def stored_files(self):
        return sorted(name for _, _, names in os.walk(self.media) for name in names)

    def add(self, **values):
        return self.client.post(
            reverse('video:add', args=[self.patient.pk]),
            self.form_data(**{'video_file': self.upload(), **values}), **AJAX,
        )

    def edit(self, video, **values):
        return self.client.post(
            reverse('video:edit', args=[video.pk]), self.form_data(**values), **AJAX,
        )


class UploadRuleTests(VideoTestCase):
    def assert_refused(self, response, field, text):
        self.assertFalse(response.json()['success'])
        self.assertIn(text, ' '.join(response.json()['errors'][field]))
        self.assertEqual(Video.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])

    def test_pages_state_the_limits_of_the_settings(self):
        video = self.make_video()
        for url in (
            reverse('video:add', args=[self.patient.pk]), reverse('video:edit', args=[video.pk]),
        ):
            with self.subTest(url=url):
                html = self.client.get(url).content.decode()
                self.assertIn('data-max-size="2147483648"', html)
                self.assertIn('data-max-size-text="2 GB"', html)
                self.assertIn('data-extensions=".mp4,.mov,.avi,.mkv,.webm"', html)
                self.assertNotIn('500MB', html)
                self.assertNotIn('wmv', html.lower())

    def test_accepted_upload_is_stored_for_its_patient(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.add(description='Lying on the back')
        video = Video.objects.get()
        self.assertTrue(response.json()['success'])
        self.assertEqual(response.json()['redirect_url'], reverse('video:view', args=[video.pk]))
        self.assertEqual(
            (video.patient, video.title, video.description, video.added_by, video.last_edit_by),
            (self.patient, 'New clip', 'Lying on the back', self.user, self.user),
        )
        self.assertTrue(video.video_file.name.startswith('fix-h/videos/'), video.video_file.name)
        with video.video_file.open() as stored:
            self.assertEqual(stored.read(), MP4)
        self.assertEqual(self.launch.call_count, 1)

    def test_refused_replacement_keeps_the_old_file(self):
        video = self.make_video()
        before = self.stored_files()
        for upload in (self.upload('clip.txt'), self.upload(content=b'plain text, not a video')):
            with self.subTest(upload.name):
                response = self.edit(video, video_file=upload)
                self.assertFalse(response.json()['success'])
                self.assertIn('video_file', response.json()['errors'])
                video.refresh_from_db()
                self.assertEqual(video.title, 'First')
                self.assertEqual(self.stored_files(), before)

    def test_limit_follows_the_settings(self):
        with override_settings(FILE_UPLOAD_LIMITS={'VIDEO_MAX_SIZE': 1024 * 1024}):
            self.assertIn('(max 1 MB)', VideoForm().fields['video_file'].help_text)
            response = self.add(video_file=self.upload(content=MP4 + b'\x00' * 1024 * 1024))
        self.assert_refused(response, 'video_file', 'The maximum size is 1 MB.')

    def test_wrong_extension_names_the_allowed_formats(self):
        response = self.add(video_file=self.upload('clip.wmv'))
        self.assert_refused(response, 'video_file', 'Allowed formats: MP4, MOV, AVI, MKV, WEBM.')

    def test_wrong_content_says_what_was_found(self):
        response = self.add(video_file=self.upload(content=b'just some text ' * 100))
        self.assert_refused(response, 'video_file', 'detected type: text/plain')

    def test_recording_before_birth_is_a_form_error(self):
        early = timezone.localtime(self.patient.dob_tob - timedelta(days=2))
        response = self.add(recorded_on=early.strftime('%Y-%m-%dT%H:%M'))
        self.assertFalse(response.json()['success'])
        self.assertIn('recorded_on', response.json()['errors'])
        self.assertEqual(self.stored_files(), [])


class DuplicateTests(VideoTestCase):
    def test_duplicate_is_explained_and_leaves_no_file(self):
        self.assertTrue(self.add().json()['success'])
        before = self.stored_files()

        response = self.add()

        self.assertFalse(response.json()['success'])
        self.assertIn('already has a video', response.json()['errors']['title'][0])
        self.assertEqual(self.stored_files(), before)

    def test_simultaneous_duplicate_is_explained_and_leaves_no_file(self):
        self.assertTrue(self.add().json()['success'])
        before = self.stored_files()

        # The other request stores its video after this form was checked
        with patch.object(VideoForm, 'is_duplicate', side_effect=[False, True]), \
                patch.object(Video, '_save_validated', autospec=True, side_effect=self.store_and_fail):
            response = self.add()

        self.assertIn('already has a video', response.json()['errors']['title'][0])
        self.assertEqual(self.stored_files(), before)

    @staticmethod
    def store_and_fail(video, *args, **kwargs):
        video.video_file.save(video.video_file.name, video.video_file.file, save=False)
        raise IntegrityError('UNIQUE constraint failed')

    def test_edit_into_a_duplicate_is_refused(self):
        self.add()
        other = self.make_video('Other')
        response = self.edit(other)
        self.assertIn('already has a video', response.json()['errors']['title'][0])
        other.refresh_from_db()
        self.assertEqual(other.title, 'Other')

    def test_a_video_is_not_its_own_duplicate(self):
        self.add()
        response = self.edit(Video.objects.get(), description='Changed')
        self.assertTrue(response.json()['success'])
        self.assertEqual(Video.objects.get().description, 'Changed')


class ReplacedFileTests(VideoTestCase):
    def setUp(self):
        super().setUp()
        self.video = self.make_video()
        Video.objects.filter(pk=self.video.pk).update(
            duration_seconds=77, resolution='640x480', processing_status='completed',
        )
        self.old_name = Video.objects.get(pk=self.video.pk).video_file.name

    def test_replacement_resets_the_metadata_and_reads_the_new_file(self):
        new_content = MP4 + b'\x00' * 500
        with self.captureOnCommitCallbacks(execute=True):
            response = self.edit(self.video, video_file=self.upload('new.mp4', new_content))
        self.assertTrue(response.json()['success'], response.json())

        self.video.refresh_from_db()
        self.assertIsNone(self.video.duration_seconds)
        self.assertFalse(self.video.resolution)
        self.assertEqual(self.video.processing_status, 'pending')
        self.assertEqual(self.video.file_size_bytes, len(new_content))
        self.assertEqual(self.launch.call_count, 1)
        self.assertIn(str(self.video.pk), str(self.launch.call_args))
        self.assertFalse(self.video.video_file.storage.exists(self.old_name))

    def test_edit_without_a_file_keeps_what_the_job_wrote_meanwhile(self):
        original = VideoForm.is_valid

        def job_runs_first(form):
            Video.objects.filter(pk=self.video.pk).update(duration_seconds=99)
            return original(form)

        with patch.object(VideoForm, 'is_valid', job_runs_first), \
                self.captureOnCommitCallbacks(execute=True):
            self.edit(self.video, title='Renamed')
        self.video.refresh_from_db()
        self.assertEqual((self.video.title, self.video.duration_seconds), ('Renamed', 99))
        self.launch.assert_not_called()

    def test_refused_edit_leaves_no_message_for_the_next_page(self):
        response = self.edit(self.video, title='ab')
        self.assertFalse(response.json()['success'])
        self.assertEqual(list(get_messages(response.wsgi_request)), [])

    def test_page_treats_a_reply_that_is_not_json_as_an_error(self):
        html = self.client.get(reverse('video:edit', args=[self.video.pk])).content.decode()
        self.assertNotIn("includes('<!DOCTYPE html>')", html)
        self.assertIn('The server did not confirm the change.', html)


class MetadataStatusTests(VideoTestCase):
    def setUp(self):
        super().setUp()
        self.video = self.make_video()

    def run_job(self, command='extract_video_metadata', *args):
        call_command(command, *args, stdout=StringIO())
        self.video.refresh_from_db()

    def test_status_is_processing_then_completed(self):
        seen = []

        def read(path):
            seen.append(Video.objects.get(pk=self.video.pk).processing_status)
            return {'duration_seconds': 42, 'resolution': '640x480'}

        self.assertEqual(self.video.processing_status, 'pending')
        with patch(READ, side_effect=read):
            self.run_job('extract_video_metadata', self.video.pk)
        self.assertEqual(seen, ['processing'])
        self.assertEqual(self.video.processing_status, 'completed')

    def test_unreadable_video_fails_without_a_guess(self):
        with patch(READ, return_value=None):
            self.run_job('extract_video_metadata', self.video.pk)
        self.assertEqual(self.video.processing_status, 'failed')
        self.assertIsNone(self.video.duration_seconds)

    def test_missing_file_fails(self):
        os.remove(self.video.video_file.path)
        self.run_job('extract_video_metadata', self.video.pk)
        self.assertEqual(self.video.processing_status, 'failed')

    def test_job_that_cannot_start_fails(self):
        self.launch.side_effect = OSError('no process')
        metadata_jobs.launch(self.video.pk)
        self.video.refresh_from_db()
        self.assertEqual(self.video.processing_status, 'failed')

    def test_values_of_a_replaced_file_are_not_stored(self):
        """The file changes while the old one is read: the new one is read next."""
        paths = []

        def read(path):
            paths.append(os.path.basename(path))
            if len(paths) == 1:
                video = Video.objects.get(pk=self.video.pk)
                video.video_file = self.upload('second.mp4')
                video.save()
                return {'duration_seconds': 11, 'resolution': '1x1'}
            return {'duration_seconds': 22, 'resolution': '2x2'}

        with patch(READ, side_effect=read):
            self.run_job('extract_video_metadata', self.video.pk)
        self.assertEqual(len(set(paths)), 2)
        self.assertEqual((self.video.duration_seconds, self.video.resolution), (22, '2x2'))
        self.assertEqual(self.video.processing_status, 'completed')

    def test_backfill_corrects_a_guess_and_the_old_status(self):
        Video.objects.filter(pk=self.video.pk).update(duration_seconds=5, resolution=None)
        with patch(READ_ALL, return_value={'duration_seconds': 42, 'resolution': '640x480'}):
            self.run_job('fix_video_durations')
        self.assertEqual(self.video.duration_seconds, 42)
        self.assertEqual(self.video.processing_status, 'completed')

    def test_a_guess_goes_when_the_file_gives_only_a_size(self):
        """Else the stored size would make the guess look like a length that was read."""
        for reader, command in ((READ, ['extract_video_metadata', self.video.pk]),
                                (READ_ALL, ['fix_video_durations'])):
            with self.subTest(command=command[0]):
                Video.objects.filter(pk=self.video.pk).update(
                    duration_seconds=5, resolution=None, processing_status='pending')
                with patch(reader, return_value={'duration_seconds': None, 'resolution': '640x480'}):
                    self.run_job(*command)
                self.assertIsNone(self.video.duration_seconds)
                self.assertEqual(self.video.resolution, '640x480')

    def test_backfill_removes_a_guess_it_cannot_confirm(self):
        Video.objects.filter(pk=self.video.pk).update(duration_seconds=5, resolution=None)
        with patch(READ_ALL, return_value=None):
            self.run_job('fix_video_durations')
        self.assertIsNone(self.video.duration_seconds)
        self.assertEqual(self.video.processing_status, 'failed')

    def test_backfill_dry_run_changes_nothing(self):
        Video.objects.filter(pk=self.video.pk).update(duration_seconds=5, resolution=None)
        with patch(READ_ALL, return_value=None):
            self.run_job('fix_video_durations', '--dry-run')
        self.assertEqual(self.video.duration_seconds, 5)
        self.assertEqual(self.video.processing_status, 'pending')


class ListFilterTests(VideoTestCase):
    def setUp(self):
        super().setUp()
        self.mine = self.make_video('Mine')
        self.theirs = self.make_video('Theirs', added_by=self.colleague)
        self.assessed = self.make_video('Assessed')
        GMAssessment.objects.create(
            patient=self.patient, video_file=self.assessed, date_of_assessment=timezone.now(),
            diagnosis_conclusion='NORMAL', added_by=self.user, last_edit_by=self.user,
        )
        self.lists = {
            'all': reverse('video:manager'),
            'patient': reverse('video:manager-by-patient', args=[self.patient.pk]),
            'new': reverse('video:manager-new-only'),
        }

    def titles(self, url, **params):
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200)
        return {video.title for video in response.context['videos']}

    def test_every_list_applies_the_filters_it_offers(self):
        for name, url in self.lists.items():
            with self.subTest(list=name):
                self.assertEqual(self.titles(url, uploader=self.colleague.pk), {'Theirs'})
                self.assertEqual(self.titles(url, search='mine'), {'Mine'})
                self.assertEqual(self.titles(url, date_from='2099-01-01'), set())
                self.assertEqual(self.titles(url, date_to='2001-01-01'), set())
                self.assertEqual(self.titles(url, bookmarked_only='1'), set())

    def test_status_filter(self):
        for name in ('all', 'patient'):
            with self.subTest(list=name):
                self.assertEqual(self.titles(self.lists[name], status='assessed'), {'Assessed'})
                self.assertEqual(self.titles(self.lists[name], status='new'), {'Mine', 'Theirs'})

    def test_new_list_has_only_new_videos_and_no_status_filter(self):
        url = self.lists['new']
        self.assertEqual(self.titles(url), {'Mine', 'Theirs'})
        self.assertNotContains(self.client.get(url), 'name="status"')

    def test_clear_links_stay_on_the_list(self):
        for name, url in self.lists.items():
            with self.subTest(list=name):
                self.assertContains(
                    self.client.get(url, {'search': 'mine'}), f'<a href="{url}" class="text-light ml-1"',
                )

    def test_dates_are_local_days(self):
        """00:30 here is still the day before in UTC."""
        with timezone.override('Asia/Colombo'):
            day = timezone.localdate() - timedelta(days=5)
            local = timezone.make_aware(datetime(day.year, day.month, day.day, 0, 30))
            self.make_video('Night', recorded_on=local)
        for url in self.lists.values():
            with self.subTest(url=url):
                self.assertIn('Night', self.titles(url, date_from=day, date_to=day))
                self.assertNotIn('Night', self.titles(url, date_to=day - timedelta(days=1)))

    def test_wrong_date_is_ignored_with_a_warning(self):
        response = self.client.get(self.lists['new'], {'date_from': '5/12/2026'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'date format')
        self.assertEqual(response.context['total_count'], 2)
