"""
Tests for Story 2.6 — Patient Move Between Institutions.

Covers:
- Only SUPERADMIN can access
- GET shows preview with impact summary
- POST confirm shows confirmation step
- POST execute: name mismatch rejected
- POST execute: valid name commits atomic move
- PatientMoveLog records created on move
- Bad destinations rejected
- Video and attachment files move with the patient
- Uploads and video edits that overlap a move
"""
import os
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.timezone import localtime
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError

from institution.media_move import rehome_if_moved
from institution.models import Institution, PatientMoveLog
from ndas.custom_codes.choice import UserType
from patients import views as patient_views
from patients.models import Attachment, Patient
from video import views as video_views
from video.models import Video

User = get_user_model()


def make_superadmin(username='superadmin'):
    return User.objects.create_user(
        username=username, password='testpass123',
        email=f'{username}@test.com', first_name='Super',
        position='Medical Officer', mobile_primary='0771234567',
        user_type=UserType.SUPERADMIN, is_superuser=True, is_staff=True,
    )


def make_patient(institution, baby_name='Test Baby', bht='BHT001'):
    return Patient.objects.create(
        baby_name=baby_name,
        mother_name='Test Mother',
        bht=bht,
        institution=institution,
        gender='Male',
        dob_tob=timezone.now(),
        birth_weight=3000,
        ofc=33,
        mo_delivery='Normal vaginal delivery (NVD)',
        pog_wks=40,
        pog_days=0,
        tp_mobile='0771234570',
    )


STATIC_OVERRIDE = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)


@STATIC_OVERRIDE
class PatientMoveAccessTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.superadmin = make_superadmin()
        self.source = Institution.objects.create(name='Source Hospital', slug='source-hosp')
        self.patient = make_patient(self.source)
        self.url = reverse('institution:superadmin-patient-move', args=[self.patient.pk])

    def test_unauthenticated_redirects(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_superadmin_gets_preview(self):
        self.client.login(username='superadmin', password='testpass123')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'institution/superadmin_patient_move.html')
        self.assertEqual(response.context['step'], 'preview')

    def test_nonexistent_patient_is_denied(self):
        """Non-existent patient ID is a 404."""
        self.client.login(username='superadmin', password='testpass123')
        url = reverse('institution:superadmin-patient-move', args=[99999])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_non_superadmin_redirected(self):
        """L1: ADMIN must be redirected — 200 would mean a security bypass."""
        admin = User.objects.create_user(
            username='admin_mv', password='testpass123',
            email='admin_mv@test.com', first_name='Admin',
            position='Medical Officer', mobile_primary='0771234569',
            user_type=UserType.ADMIN, institution=self.source,
        )
        self.client.login(username='admin_mv', password='testpass123')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302,
            "ADMIN must be redirected from the patient move view (not 200)")


@STATIC_OVERRIDE
class PatientMoveFlowTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.superadmin = make_superadmin()
        self.source = Institution.objects.create(name='Source Hospital', slug='source-hosp')
        self.dest = Institution.objects.create(name='Destination Clinic', slug='dest-clinic')
        self.patient = make_patient(self.source, baby_name='Baby A', bht='BHT-001')
        self.url = reverse('institution:superadmin-patient-move', args=[self.patient.pk])
        self.client.login(username='superadmin', password='testpass123')

    def test_confirm_step_renders(self):
        response = self.client.post(self.url, {
            'step': 'confirm',
            'destination_institution_id': self.dest.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['step'], 'confirm')
        self.assertEqual(response.context['destination_institution'], self.dest)

    def test_execute_name_mismatch_rejected(self):
        """Wrong institution name in confirmation field blocks the move."""
        response = self.client.post(self.url, {
            'step': 'execute',
            'destination_institution_id': self.dest.pk,
            'institution_name_confirm': 'Wrong Name',
        })
        self.assertEqual(response.status_code, 200)
        # Patient should NOT have moved
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.institution, self.source)

    def test_execute_correct_name_moves_patient(self):
        """Correct institution name commits the atomic move and redirects."""
        response = self.client.post(self.url, {
            'step': 'execute',
            'destination_institution_id': self.dest.pk,
            'institution_name_confirm': self.dest.name,
        })
        self.assertEqual(response.status_code, 302,
            "Successful move must redirect (302), not re-render form (200)")
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.institution, self.dest)

    def test_execute_patient_appears_in_destination_scope(self):
        """AC #3: Patient is queryable under destination institution after move."""
        self.client.post(self.url, {
            'step': 'execute',
            'destination_institution_id': self.dest.pk,
            'institution_name_confirm': self.dest.name,
        })
        in_dest = Patient.objects.filter(institution=self.dest, pk=self.patient.pk).exists()
        in_src  = Patient.objects.filter(institution=self.source, pk=self.patient.pk).exists()
        self.assertTrue(in_dest,
            "AC #3: Moved patient must appear in destination institution scope")
        self.assertFalse(in_src,
            "AC #3: Moved patient must not appear in source institution scope")

    def test_execute_creates_move_log_records(self):
        """Two PatientMoveLog records are created: one for each institution."""
        log_count_before = PatientMoveLog.objects.count()

        self.client.post(self.url, {
            'step': 'execute',
            'destination_institution_id': self.dest.pk,
            'institution_name_confirm': self.dest.name,
        })

        new_logs = PatientMoveLog.objects.count() - log_count_before
        self.assertEqual(new_logs, 2)

        logs = PatientMoveLog.objects.filter(patient=self.patient)
        self.assertTrue(all(log.from_institution == self.source for log in logs))
        self.assertTrue(all(log.to_institution == self.dest for log in logs))

    def test_move_redirects_to_patient_list(self):
        """The active institution is still the source, which cannot open the patient."""
        response = self.client.post(self.url, {
            'step': 'execute',
            'destination_institution_id': self.dest.pk,
            'institution_name_confirm': self.dest.name,
        })
        self.assertRedirects(
            response,
            reverse('manage-patients'),
            fetch_redirect_response=False,
        )


@STATIC_OVERRIDE
class PatientMoveDestinationTest(TestCase):
    """R4: only an active institution other than the source is accepted."""

    def setUp(self):
        self.client.force_login(make_superadmin())
        self.source = Institution.objects.create(name='Source Hospital', slug='source-hosp')
        self.inactive = Institution.objects.create(
            name='Closed Clinic', slug='closed-clinic', is_active=False
        )
        self.patient = make_patient(self.source)
        self.url = reverse('institution:superadmin-patient-move', args=[self.patient.pk])

    def test_bad_destination_changes_nothing(self):
        cases = {
            'inactive': (self.inactive.pk, self.inactive.name),
            'same': (self.source.pk, self.source.name),
            'unknown': (99999, 'x'),
            'not a number': ('abc', 'x'),
            'empty': ('', ''),
        }
        for step in ('confirm', 'execute'):
            for label, (destination_id, name) in cases.items():
                with self.subTest(step=step, destination=label):
                    cache.clear()  # rate limit
                    response = self.client.post(self.url, {
                        'step': step,
                        'destination_institution_id': destination_id,
                        'institution_name_confirm': name,
                    })
                    self.assertRedirects(response, self.url, fetch_redirect_response=False)
                    errors = [str(m) for m in get_messages(response.wsgi_request)]
                    self.assertTrue(any('active institution' in m for m in errors), errors)
                    self.patient.refresh_from_db()
                    self.assertEqual(self.patient.institution, self.source)
                    self.assertFalse(PatientMoveLog.objects.exists())


class MediaMoveMixin:
    """A patient under the source institution, with a temporary MEDIA_ROOT."""

    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media_root = Path(media.name)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        # An upload would start a real process, which works on the normal database
        self.enterContext(mock.patch('video.metadata_jobs.launch_manage_command'))
        cache.clear()  # rate limit

        self.superadmin = make_superadmin()
        self.source = Institution.objects.create(name='Source Hospital', slug='source-hosp')
        self.dest = Institution.objects.create(name='Destination Clinic', slug='dest-clinic')
        self.patient = make_patient(self.source)
        self.url = reverse('institution:superadmin-patient-move', args=[self.patient.pk])
        self.client.force_login(self.superadmin)

    # ── helpers ──────────────────────────────────────────────────────────

    def write(self, name, content=b'data'):
        path = self.media_root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return name

    def files(self):
        return {
            p.relative_to(self.media_root).as_posix(): p.read_bytes()
            for p in self.media_root.rglob('*') if p.is_file()
        }

    def video(self, name, patient=None, title='Video'):
        # bulk_create: skips save(), which would validate and probe the fake file
        return Video.objects.bulk_create([Video(
            patient=patient or self.patient, title=title, video_file=name,
            recorded_on=timezone.now(),
        )])[0]

    def attachment(self, name, patient=None):
        return Attachment.objects.bulk_create([Attachment(
            patient=patient or self.patient, title='Scan', attachment=name,
            attachment_type='document',
        )])[0]

    def names(self):
        return (
            sorted(Video.objects.values_list('video_file', flat=True)),
            sorted(Attachment.objects.values_list('attachment', flat=True)),
        )

    def move(self):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {
                'step': 'execute',
                'destination_institution_id': self.dest.pk,
                'institution_name_confirm': self.dest.name,
            })

    def messages_of(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]

    def assert_access(self, name, dest_status=200, source_status=403):
        for institution, status in ((self.dest, dest_status), (self.source, source_status)):
            user, _ = User.objects.get_or_create(
                username=f'user-{institution.slug}',
                defaults={
                    'institution': institution, 'user_type': UserType.USER,
                    'mobile_primary': f'07712300{institution.pk:02d}',
                },
            )
            client = Client()
            client.force_login(user)
            response = client.get(f'/media/{name}')
            response.getvalue()  # reading to the end closes the file (Windows cannot delete open files)
            self.assertEqual(response.status_code, status, f'{institution.slug}: {name}')

    def assert_nothing_moved(self, response, names, files):
        self.assertRedirects(response, reverse('manage-patients'), fetch_redirect_response=False)
        self.assertIn('Patient move failed. Please try again.', self.messages_of(response))
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.institution, self.source)
        self.assertEqual(self.names(), names)
        self.assertEqual(self.files(), files)
        self.assertFalse(PatientMoveLog.objects.exists())

    def two_files(self):
        self.video(self.write('source-hosp/videos/a.mp4', b'video'))
        self.attachment(self.write('source-hosp/attachments/b.pdf', b'doc'))
        return self.names(), self.files()


@STATIC_OVERRIDE
class PatientMoveMediaTest(MediaMoveMixin, TestCase):
    """The patient's files move to the destination partition with the patient."""

    # ── R1, R2 ───────────────────────────────────────────────────────────

    def test_move_rehomes_media_and_access(self):
        self.two_files()

        response = self.move()

        self.assertRedirects(
            response, reverse('manage-patients'),
            fetch_redirect_response=False,
        )
        self.assertEqual(self.files(), {
            'dest-clinic/videos/a.mp4': b'video',
            'dest-clinic/attachments/b.pdf': b'doc',
        })
        self.assertEqual(
            self.names(),
            (['dest-clinic/videos/a.mp4'], ['dest-clinic/attachments/b.pdf']),
        )
        for name in self.files():
            self.assert_access(name)

    def test_files_outside_the_source_partition_move_too(self):
        old = [
            self.write('pending/videos/p.mp4'),
            self.write('videos/2023/old.mp4'),
            self.write('attachments/old.pdf'),
        ]
        self.video(old[0], title='One')
        self.video(old[1], title='Two')
        self.attachment(old[2])

        self.move()

        new = [
            'dest-clinic/videos/p.mp4',
            'dest-clinic/videos/old.mp4',
            'dest-clinic/attachments/old.pdf',
        ]
        self.assertEqual(sorted(self.files()), sorted(new))
        self.assertEqual(self.names(), (sorted(new[:2]), new[2:]))
        for name in new:
            self.assert_access(name)
        for name in old:
            self.assert_access(name, dest_status=403)

    def test_original_named_by_another_record_is_kept(self):
        shared = self.write('source-hosp/videos/shared.mp4')
        self.video(shared)
        other = self.video(shared, patient=make_patient(self.source, bht='BHT002'))

        self.move()

        other.refresh_from_db()
        self.assertEqual(other.video_file.name, shared)
        self.assertEqual(
            sorted(self.files()),
            ['dest-clinic/videos/shared.mp4', 'source-hosp/videos/shared.mp4'],
        )

    def test_originals_stay_until_commit(self):
        self.two_files()

        with self.captureOnCommitCallbacks() as callbacks:
            self.client.post(self.url, {
                'step': 'execute',
                'destination_institution_id': self.dest.pk,
                'institution_name_confirm': self.dest.name,
            })

        self.assertEqual(len(self.files()), 4)
        for callback in callbacks:
            callback()
        self.assertEqual(len(self.files()), 2)

    def test_copies_when_hard_links_are_unsupported(self):
        self.two_files()

        with mock.patch('institution.media_move.os.link', side_effect=OSError):
            self.move()

        self.assertEqual(self.files(), {
            'dest-clinic/videos/a.mp4': b'video',
            'dest-clinic/attachments/b.pdf': b'doc',
        })

    def test_original_that_cannot_be_removed_is_reported(self):
        self.two_files()

        with mock.patch(
            'django.core.files.storage.FileSystemStorage.delete', side_effect=PermissionError
        ), self.assertLogs('institution.media_move', 'ERROR'):
            self.move()

        self.patient.refresh_from_db()
        self.assertEqual(self.patient.institution, self.dest)
        self.assertEqual(len(self.files()), 4)

    # ── R3 ───────────────────────────────────────────────────────────────

    def test_name_collision_gets_a_new_name(self):
        basename = 'scan.2024.01.' + 'x' * 60 + '.mp4'
        old = f'source-hosp/videos/{basename}'
        taken = f'dest-clinic/videos/{basename}'
        self.assertLessEqual(len(taken), 100)
        self.video(self.write(old, b'mine'))
        self.write(taken, b'theirs')

        self.move()

        new = Video.objects.get().video_file.name
        self.assertNotEqual(new, taken)
        self.assertTrue(new.startswith('dest-clinic/videos/scan.'))
        self.assertTrue(new.endswith('.mp4'))
        self.assertLessEqual(len(new), 100)
        self.assertEqual(self.files(), {taken: b'theirs', new: b'mine'})

    def test_name_held_by_a_record_without_a_file_is_not_reused(self):
        taken = 'dest-clinic/attachments/b.pdf'
        other = self.attachment(taken, patient=make_patient(self.dest, bht='BHT002'))
        mine = self.attachment(self.write('source-hosp/attachments/b.pdf'))

        self.move()

        mine.refresh_from_db()
        other.refresh_from_db()
        self.assertNotEqual(mine.attachment.name, taken)
        self.assertEqual(other.attachment.name, taken)
        self.assertEqual(list(self.files()), [mine.attachment.name])

    # ── R5 ───────────────────────────────────────────────────────────────

    def test_second_file_failing_undoes_the_move(self):
        names, files = self.two_files()
        real_link = os.link
        calls = []

        def link(source, target):
            calls.append(target)
            if len(calls) == 2:
                raise OSError('no space')
            real_link(source, target)

        def copy(reader, writer):
            writer.write(b'partial')
            raise OSError('no space')

        with mock.patch('institution.media_move.os.link', side_effect=link), \
                mock.patch('institution.media_move.shutil.copyfileobj', side_effect=copy), \
                self.assertLogs('ndas.custom_codes.error_handlers', 'ERROR'):
            response = self.move()

        self.assertEqual(len(calls), 2)
        self.assert_nothing_moved(response, names, files)

    def test_file_that_cannot_be_examined_fails_the_move(self):
        names, files = self.two_files()
        real_stat = os.stat

        def stat(path, *args, **kwargs):
            if str(path).endswith('b.pdf'):
                raise PermissionError('denied')
            return real_stat(path, *args, **kwargs)

        with mock.patch('institution.media_move.os.stat', side_effect=stat), \
                self.assertLogs('ndas.custom_codes.error_handlers', 'ERROR'):
            response = self.move()

        self.assert_nothing_moved(response, names, files)

    def test_database_failure_undoes_the_move(self):
        names, files = self.two_files()

        with mock.patch.object(
            PatientMoveLog.objects, 'create', side_effect=IntegrityError('boom')
        ), self.assertLogs('ndas.custom_codes.error_handlers', 'ERROR'):
            response = self.move()

        self.assert_nothing_moved(response, names, files)

    # ── R6 ───────────────────────────────────────────────────────────────

    def test_missing_file_does_not_block_the_move(self):
        gone = 'source-hosp/videos/gone.mp4'
        self.video(gone)
        self.attachment(self.write('source-hosp/attachments/b.pdf'))

        with self.assertLogs('institution.media_move', 'WARNING'):
            response = self.move()

        self.patient.refresh_from_db()
        self.assertEqual(self.patient.institution, self.dest)
        self.assertEqual(
            self.names(), ([gone], ['dest-clinic/attachments/b.pdf'])
        )
        self.assertTrue(any(gone in m for m in self.messages_of(response)))


# Enough of an MP4 and a PDF header for the content-type checks
MP4 = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00' * 2048
PDF = b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n'


@STATIC_OVERRIDE
class PatientMoveConcurrencyTest(MediaMoveMixin, TestCase):
    """R7, R8: the move runs while another request is between its read and save."""

    def setUp(self):
        super().setUp()
        self.writer = User.objects.create_user(
            username='writer', password='testpass123', email='writer@test.com',
            first_name='Writer', position='Medical Officer',
            mobile_primary='0771234599', institution=self.source,
            user_type=UserType.USER, is_staff=True,
        )
        self.writer_client = Client()
        self.writer_client.force_login(self.writer)

    # ── helpers ──────────────────────────────────────────────────────────

    def moving_first(self, owner, attribute):
        """Patch `owner.attribute` so that the move runs before its first call."""
        real = getattr(owner, attribute)
        moved = []

        def hook(*args, **kwargs):
            if not moved:
                moved.append(True)
                self.assertEqual(self.move().status_code, 302)
                self.patient.refresh_from_db()
                self.assertEqual(self.patient.institution, self.dest)
            return real(*args, **kwargs)

        return mock.patch.object(owner, attribute, hook)

    def post(self, url_name, arg, data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.writer_client.post(reverse(url_name, args=[arg]), data)

    def video_data(self, title='New video', upload=False):
        data = {
            'title': title,
            'recorded_on': localtime().strftime('%Y-%m-%dT%H:%M'),
            'description': '',
        }
        if upload:
            data['video_file'] = SimpleUploadedFile('new.mp4', MP4, 'video/mp4')
        return data

    def attachment_data(self, upload=True):
        data = {'title': 'New scan', 'description': ''}
        if upload:
            data['attachment'] = SimpleUploadedFile('new.pdf', PDF, 'application/pdf')
        return data

    def own_video(self):
        video = self.video(self.write('source-hosp/videos/a.mp4', MP4))
        Video.objects.filter(pk=video.pk).update(added_by=self.writer)
        return video

    def assert_rehomed(self, name, folder):
        self.assertTrue(name.startswith(f'dest-clinic/{folder}/'), name)
        self.assertIn(name, self.files())
        self.assertFalse([f for f in self.files() if f.startswith('source-hosp/')])
        self.assert_access(name)

    # ── R7 ───────────────────────────────────────────────────────────────

    def test_video_uploaded_during_a_move(self):
        with self.moving_first(Video, 'save'):
            self.post('video:add', self.patient.pk, self.video_data(upload=True))

        self.assert_rehomed(Video.objects.get().video_file.name, 'videos')

    def test_video_replaced_during_a_move(self):
        video = self.own_video()

        with self.moving_first(Video, 'save'):
            self.post('video:edit', video.pk, self.video_data(upload=True))

        video.refresh_from_db()
        self.assertIn('new', video.video_file.name)
        # The replaced file was moved by the move and is not the record's any more
        self.assert_rehomed(video.video_file.name, 'videos')

    def test_attachment_uploaded_during_a_move(self):
        with self.moving_first(Attachment, 'save'):
            response = self.post('attachment-add', self.patient.pk, self.attachment_data())

        self.assertTrue(response.json()['success'], response.json())
        self.assert_rehomed(Attachment.objects.get().attachment.name, 'attachments')

    def test_attachment_replaced_during_a_move(self):
        attachment = self.attachment(self.write('source-hosp/attachments/b.pdf', PDF))
        # The form validates against the stored type; only the uploader may replace the file
        Attachment.objects.filter(pk=attachment.pk).update(attachment_type='pdf', added_by=self.writer)

        with self.moving_first(Attachment, 'save'):
            self.post('attachment-edit', attachment.pk, self.attachment_data())

        attachment.refresh_from_db()
        self.assertIn('new', attachment.attachment.name)
        self.assert_rehomed(attachment.attachment.name, 'attachments')

    def test_rehome_failure_does_not_fail_the_upload(self):
        # No files yet, so only the re-home of the upload places one
        with self.moving_first(Attachment, 'save'), \
                mock.patch(
                    'institution.media_move.PatientMediaMove._place',
                    side_effect=OSError('no space'),
                ), self.assertLogs('institution.media_move', 'ERROR'):
            response = self.post('attachment-add', self.patient.pk, self.attachment_data())

        self.assertTrue(response.json()['success'], response.json())
        name = Attachment.objects.get().attachment.name
        self.assertTrue(name.startswith('source-hosp/attachments/'), name)
        self.assertEqual(list(self.files()), [name])

    def test_rehome_moves_only_the_saved_record(self):
        first = self.attachment(self.write('source-hosp/attachments/a.pdf'))
        second = self.attachment(self.write('source-hosp/attachments/b.pdf'))
        video = self.video(self.write('source-hosp/videos/a.mp4'))
        Patient.objects.filter(pk=self.patient.pk).update(institution=self.dest)

        with self.captureOnCommitCallbacks(execute=True):
            rehome_if_moved(second)

        self.assertEqual(
            self.names(),
            ([video.video_file.name],
             ['dest-clinic/attachments/b.pdf', first.attachment.name]),
        )

    def test_rehome_skips_a_patient_without_an_institution(self):
        attachment = self.attachment(self.write('pending/attachments/a.pdf'))
        Patient.objects.filter(pk=self.patient.pk).update(institution=None)
        files = self.files()

        with self.captureOnCommitCallbacks(execute=True):
            rehome_if_moved(attachment)

        self.assertEqual(self.files(), files)

    # ── R8 ───────────────────────────────────────────────────────────────

    def assert_edit_kept_the_moved_name(self, owner, attribute):
        video = self.own_video()

        with self.moving_first(owner, attribute):
            response = self.post('video:edit', video.pk, self.video_data(title='Edited'))

        self.assertRedirects(
            response, reverse('video:view', args=[video.pk]), fetch_redirect_response=False
        )
        video.refresh_from_db()
        self.assertEqual(video.title, 'Edited')
        self.assertEqual(video.last_edit_by, self.writer)
        self.assertEqual(video.video_file.name, 'dest-clinic/videos/a.mp4')
        self.assert_rehomed(video.video_file.name, 'videos')

    def test_video_edit_saved_after_a_move(self):
        self.assert_edit_kept_the_moved_name(Video, 'save')

    def test_video_edit_validated_after_a_move(self):
        # The original file is already gone when the form is validated
        self.assert_edit_kept_the_moved_name(video_views.VideoForm, 'is_valid')

    def test_attachment_edit_validated_after_a_move(self):
        attachment = self.attachment(self.write('source-hosp/attachments/b.pdf', PDF))
        Attachment.objects.filter(pk=attachment.pk).update(attachment_type='pdf')

        with self.moving_first(patient_views.AttachmentkForm, 'is_valid'):
            response = self.post(
                'attachment-edit', attachment.pk, self.attachment_data(upload=False)
            )

        self.assertRedirects(
            response, reverse('attachment-view', args=[attachment.pk]),
            fetch_redirect_response=False,
        )
        attachment.refresh_from_db()
        self.assertEqual(attachment.title, 'New scan')
        self.assertEqual(attachment.attachment.name, 'dest-clinic/attachments/b.pdf')
        self.assert_rehomed(attachment.attachment.name, 'attachments')


class PatientMoveIdentifierClashTest(TestCase):
    """T12: identifiers are unique per institution, so a clashing move is refused."""

    def setUp(self):
        self.client.force_login(make_superadmin())
        self.source = Institution.objects.create(name='Source Hospital', slug='source-hosp')
        self.dest = Institution.objects.create(name='Dest Hospital', slug='dest-hosp')
        self.patient = make_patient(self.source, bht='SAME-1')
        self.url = reverse('institution:superadmin-patient-move', args=[self.patient.pk])

    def _post(self, step):
        cache.clear()  # rate limit
        return self.client.post(self.url, {
            'step': step,
            'destination_institution_id': self.dest.pk,
            'institution_name_confirm': self.dest.name,
        })

    def test_clash_refuses_move_and_changes_nothing(self):
        make_patient(self.dest, baby_name='Other Baby', bht='SAME-1')
        for step in ('confirm', 'execute'):
            with self.subTest(step=step):
                response = self._post(step)
                self.assertRedirects(response, self.url, fetch_redirect_response=False)
                errors = [str(m) for m in get_messages(response.wsgi_request)]
                self.assertTrue(any('same BHT' in m for m in errors), errors)
                self.patient.refresh_from_db()
                self.assertEqual(self.patient.institution, self.source)
                self.assertFalse(PatientMoveLog.objects.exists())

    def test_same_number_elsewhere_does_not_block_the_move(self):
        make_patient(self.dest, baby_name='Other Baby', bht='DIFFERENT')
        response = self._post('execute')
        self.assertEqual(response.status_code, 302)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.institution, self.dest)
