"""
Institution forms, move and switch logs, the media repair command and the
data steps of migration 0002.
"""
import importlib
import tempfile
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from PIL import Image

from institution.forms import InstitutionOnboardingForm
from institution.models import Institution, InstitutionSwitchLog, PatientMoveLog
from institution.tests.test_institution_add import VALID_PAYLOAD
from institution.tests.test_patient_move import MediaMoveMixin
from institution.tests.test_subscription_and_context import PAGE_SETTINGS, InstitutionPagesBase
from patients.models import Attachment
from video.models import Video

def _png():
    buffer = BytesIO()
    Image.new('RGB', (1, 1)).save(buffer, 'PNG')
    return buffer.getvalue()


PNG = _png()


@PAGE_SETTINGS
class InstitutionEditTest(InstitutionPagesBase):
    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.edit_url = reverse('institution:superadmin-institution-edit', args=[self.hospital.pk])
        self.settings_url = reverse('institution:institution-settings')

    def edit(self, **data):
        self.client.force_login(self.superadmin)
        return self.client.post(self.edit_url, {
            'name': 'City Hospital', 'short_name': 'CH', 'subscription_status': 'ACTIVE', **data,
        })

    def test_missing_logo_file_does_not_block_an_edit(self):
        Institution.objects.filter(pk=self.hospital.pk).update(logo='city/logo/gone.png')
        self.edit(name='City General')  # is_active left out: deactivates
        self.hospital.refresh_from_db()
        self.assertEqual((self.hospital.name, self.hospital.is_active), ('City General', False))
        self.assertEqual(self.hospital.logo.name, 'city/logo/gone.png')

        self.edit(is_active='on')
        self.client.force_login(self.admin)
        self.client.post(self.settings_url, {'name': 'Admin Name', 'short_name': 'AN'})
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.name, 'Admin Name')

    def test_new_logo_is_still_checked(self):
        for name, stored in (('logo.gif', False), ('logo.png', True)):
            with self.subTest(name):
                self.edit(is_active='on', logo=SimpleUploadedFile(name, PNG, 'image/png'))
                self.hospital.refresh_from_db()
                self.assertEqual(bool(self.hospital.logo), stored)

    def test_oversized_logo_is_refused(self):
        with override_settings(FILE_UPLOAD_LIMITS={'IMAGE_MAX_SIZE': 10}):
            response = self.edit(is_active='on', logo=SimpleUploadedFile('l.png', PNG, 'image/png'))
        self.assertIn('logo', response.context['form'].errors)

    def test_edits_record_who_made_them(self):
        self.edit(is_active='on')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.last_edit_by, self.superadmin)

        self.client.force_login(self.admin)
        self.client.post(self.settings_url, {'name': 'City Hospital', 'short_name': 'CH'})
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.last_edit_by, self.admin)

    def test_active_checkbox_uses_the_class_its_markup_needs(self):
        self.client.force_login(self.superadmin)
        self.assertContains(
            self.client.get(self.edit_url),
            '<input type="checkbox" name="is_active" class="custom-control-input" id="id_is_active" checked>',
            html=True,
        )

    def test_logo_help_does_not_offer_gif(self):
        self.client.force_login(self.superadmin)
        self.assertNotContains(self.client.get(self.edit_url), 'GIF')
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(self.settings_url), 'GIF')


class OnboardingFormTest(TestCase):
    def errors(self, **changes):
        return InstitutionOnboardingForm({**VALID_PAYLOAD, **changes}).errors

    def test_valid_data_passes(self):
        self.assertEqual(self.errors(), {})
        self.assertEqual(self.errors(institution_slug='a' * 50, admin_mobile='+94771234567'), {})

    def test_bad_values_are_refused_on_their_field(self):
        for field, value in (
            ('admin_mobile', 'abc'),
            ('admin_mobile', '+1234567890123456'),
            ('admin_username', 'jane doe'),
            ('institution_slug', 'a' * 51),
            ('institution_slug', 'pending'),
            ('institution_slug', 'Pending'),
        ):
            with self.subTest(field=field, value=value):
                self.assertEqual(list(self.errors(**{field: value})), [field])


@PAGE_SETTINGS
class OnboardingPageTest(InstitutionPagesBase):
    def test_last_name_error_is_shown(self):
        self.client.force_login(self.superadmin)
        response = self.client.post(
            reverse('institution:institution-add'), {**VALID_PAYLOAD, 'admin_last_name': 'x' * 151})
        self.assertContains(response, 'at most 150 characters')

    def test_messages_appear_once(self):
        self.client.force_login(self.superadmin)
        response = self.client.post(
            reverse('institution:superadmin-reports'), {'scope': 'nonsense'})
        self.assertContains(response, 'Invalid report scope selected.', count=1)
        response = self.client.post(
            reverse('institution:institution-add'), VALID_PAYLOAD, follow=True)
        self.assertContains(response, 'successfully onboarded', count=1)


@PAGE_SETTINGS
class MoveAndSwitchLogTest(MediaMoveMixin, TestCase):
    def view_as(self, institution):
        self.client.post(reverse('institution:institution-switch', args=[institution.pk]))

    def test_move_ends_on_a_page_that_opens_and_shows_the_result(self):
        self.view_as(self.source)
        response = self.move()
        self.assertRedirects(response, reverse('manage-patients'), fetch_redirect_response=False)
        page = self.client.get(response.url)
        self.assertContains(page, 'successfully moved to')

    def test_move_page_says_the_move_is_immediate(self):
        from referral.models import ReferralSent
        ReferralSent.objects.create(
            patient=self.patient, from_institution=self.source, to_institution=self.dest,
            institution=self.source, from_clinician=self.superadmin, to_clinician=self.superadmin,
        )
        response = self.client.get(self.url)
        self.assertContains(response, 'open referral(s)')
        self.assertContains(response, 'The move takes effect at once')
        self.assertNotContains(response, 'before the move takes full effect')

    def test_move_log_survives_deletion_of_the_institution(self):
        self.move()
        source_id = self.source.pk
        self.source.delete()
        logs = list(PatientMoveLog.objects.all())
        self.assertEqual(len(logs), 2)
        for log in logs:
            self.assertIsNone(log.from_institution)
            self.assertEqual((log.from_institution_ref, log.from_institution_name),
                             (source_id, 'Source Hospital'))
            self.assertEqual((log.to_institution_ref, log.to_institution_name),
                             (self.dest.pk, 'Destination Clinic'))
            self.assertIn('Source Hospital → Destination Clinic', str(log))
            self.assertEqual((log.added_by, log.last_edit_by), (self.superadmin, self.superadmin))

    def test_switch_log_survives_deletion_of_the_institutions(self):
        self.view_as(self.source)
        self.view_as(self.dest)
        source_id, dest_id = self.source.pk, self.dest.pk
        self.patient.delete()
        self.source.delete()
        self.dest.delete()
        log = InstitutionSwitchLog.objects.first()  # newest first
        self.assertEqual((log.institution_ref, log.institution_name), (dest_id, 'Destination Clinic'))
        self.assertEqual((log.previous_institution_id, log.previous_institution_name),
                         (source_id, 'Source Hospital'))
        self.assertEqual((log.added_by, log.last_edit_by), (self.superadmin, self.superadmin))
        self.assertIn('Destination Clinic', str(log))


class RepairMovedMediaTest(MediaMoveMixin, TransactionTestCase):
    """The patient was moved to `dest`, but the files stayed under `source`.
    TransactionTestCase: originals are removed after a real commit."""

    def setUp(self):
        super().setUp()
        self.patient.institution = self.dest
        self.patient.save()
        PatientMoveLog.objects.create(
            patient=self.patient, from_institution=self.source, to_institution=self.dest)

    def repair(self):
        out, err = StringIO(), StringIO()
        try:
            call_command('repair_moved_patient_media', '--apply', stdout=out, stderr=err)
            failure = None
        except CommandError as error:
            failure = str(error)
        return out.getvalue(), err.getvalue(), failure

    def test_full_repair(self):
        self.two_files()
        out, err, failure = self.repair()
        self.assertIn('1 patient(s) repaired', out)
        self.assertEqual((err, failure), ('', None))
        self.assertEqual(set(self.files()), {'dest-clinic/videos/a.mp4', 'dest-clinic/attachments/b.pdf'})

    def test_original_left_behind_is_an_error(self):
        self.two_files()
        with mock.patch(
            'django.core.files.storage.FileSystemStorage.delete', side_effect=PermissionError
        ), self.assertLogs('institution.media_move', 'ERROR'):
            out, err, failure = self.repair()
        self.assertIn('source-hosp/videos/a.mp4', err)
        self.assertIn('source-hosp/attachments/b.pdf', err)
        self.assertIsNotNone(failure)
        self.assertNotIn('1 patient(s) repaired', out)

    def test_patient_whose_files_are_missing_is_not_counted_as_repaired(self):
        self.video('source-hosp/videos/gone.mp4')
        out, err, failure = self.repair()
        self.assertIn('source-hosp/videos/gone.mp4', err)
        self.assertIn('0 patient(s) repaired', out)
        self.assertIsNone(failure)


class DefaultInstitutionFilesTest(MediaMoveMixin, TestCase):
    """The file step of migration 0002, for a database that has not run it yet."""

    def test_files_follow_their_records_from_any_folder(self):
        migration = importlib.import_module('institution.migrations.0002_default_institution_data')
        self.video(self.write('videos/2024/a.mp4', b'A'))
        self.video(self.write('old/clip.mp4', b'B'))
        self.video(self.write('older/clip.mp4', b'C'))
        self.video(self.write('city/videos/done.mp4', b'D'))
        self.attachment(self.write('scans/report.pdf', b'E'))
        self.attachment('attachments/gone.pdf')
        before = {pk: name for pk, name in Video.objects.values_list('pk', 'video_file')}
        contents = {pk: self.files()[name] for pk, name in before.items()}

        pairs = (migration._rename_records(Video, 'video_file', 'videos', 'city')
                 + migration._rename_records(Attachment, 'attachment', 'attachments', 'city'))
        with self.assertLogs(migration.logger, 'WARNING') as logs:
            migration._move_files(pairs, str(self.media_root))

        names = dict(Video.objects.values_list('pk', 'video_file'))
        files = self.files()
        self.assertEqual({pk: files[name] for pk, name in names.items()}, contents)
        self.assertEqual(len(set(names.values())), 4)
        self.assertTrue(all(name.startswith('city/videos/') for name in names.values()))
        self.assertIn('city/videos/2024/a.mp4', names.values())
        self.assertEqual(files['city/attachments/report.pdf'], b'E')
        self.assertIn('attachments/gone.pdf', ' '.join(logs.output))
        self.assertEqual(len(files), 5)  # nothing left at an old path
