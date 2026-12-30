"""
Story 1.6 — Default institution data migration (0002) tests.
"""
import importlib
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

from django.apps import apps
from django.db import connection
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from institution.models import Institution
from patients.models import Patient, Attachment
from video.models import Video
from ndas.custom_codes.choice import UserType, SubscriptionStatus

User = get_user_model()


@override_settings(
    DEFAULT_INSTITUTION_NAME='Test Hospital',
    DEFAULT_INSTITUTION_SLUG='test-hospital',
)
class DefaultInstitutionMigrationTest(TestCase):
    """Run the forward function of migration 0002 on records of the old kind."""

    def setUp(self):
        self.media = Path(tempfile.mkdtemp(prefix='ndas_migration_'))
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=str(self.media)))
        self.other = Institution.objects.create(name='Already There', slug='already-there')
        self.patient = self.make_patient('OLD-1', None)
        self.kept_patient = self.make_patient('NEW-1', self.other)
        self.video, self.attachment = (
            model.objects.bulk_create([model(patient=self.patient, title='Old', **fields)])[0]
            for model, fields in (
                (Video, {'video_file': 'videos/2025/01/old.mp4', 'recorded_on': timezone.now()}),
                (Attachment, {'attachment': 'attachments/old.pdf'}),
            )
        )
        for name in ('videos/2025/01/old.mp4', 'attachments/old.pdf'):
            (self.media / name).parent.mkdir(parents=True, exist_ok=True)
            (self.media / name).write_text(name)

    @staticmethod
    def make_patient(bht, institution):
        return Patient.objects.create(
            bht=bht, baby_name='Baby', mother_name='Mother', dob_tob=timezone.now(), gender='Male',
            pog_wks=38, pog_days=2, birth_weight=3000, ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)', tp_mobile='0711234567', institution=institution,
        )

    @staticmethod
    def make_user(username, **fields):
        return User.objects.create_user(username=username, password='x', **fields)

    def migrate(self):
        migration = importlib.import_module('institution.migrations.0002_default_institution_data')
        with self.captureOnCommitCallbacks(execute=True):
            migration.migrate_to_default_institution(apps, SimpleNamespace(connection=connection))
        return Institution.objects.get(slug='test-hospital')

    def test_records_without_an_institution_get_the_default_one(self):
        user = self.make_user('old_user')
        kept_user = self.make_user('kept_user', institution=self.other)
        super_admin = self.make_user('old_super', user_type=UserType.SUPERADMIN, is_superuser=True)

        default = self.migrate()

        self.assertEqual(default.name, 'Test Hospital')
        self.assertTrue(default.is_active)
        for record, institution in (
            (self.patient, default), (self.kept_patient, self.other),
            (user, default), (kept_user, self.other), (super_admin, None),
        ):
            with self.subTest(record=str(record)):
                record.refresh_from_db()
                self.assertEqual(record.institution, institution)

    def test_file_names_and_files_move_to_the_institution(self):
        self.migrate()

        self.video.refresh_from_db()
        self.attachment.refresh_from_db()
        for new, old in (
            (self.video.video_file.name, 'videos/2025/01/old.mp4'),
            (self.attachment.attachment.name, 'attachments/old.pdf'),
        ):
            with self.subTest(old):
                self.assertEqual(new, f'test-hospital/{old}')
                self.assertEqual((self.media / new).read_text(), old)
                self.assertFalse((self.media / old).exists())


class MigrationPathHelperTest(TestCase):
    """
    Unit tests for the path-update logic used by migration 0002.
    These use the real migration helper functions directly.
    """

    def setUp(self):
        self.institution = Institution.objects.create(
            name='Path Test Hospital',
            slug='path-test',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        # Create a patient to attach media objects to
        self.patient = Patient.objects.create(
            bht='MIG001',
            baby_name='Migration Baby',
            mother_name='Test Mother',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=38,
            pog_days=2,
            birth_weight=3000,
            ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234567',
            institution=self.institution,
        )

    @staticmethod
    def _load_migration_helpers():
        """Load helper functions from the 0002 migration (digit-prefixed module)."""
        import importlib
        mod = importlib.import_module('institution.migrations.0002_default_institution_data')
        return (
            lambda model, slug: mod._rename_records(model, 'video_file', 'videos', slug),
            lambda model, slug: mod._rename_records(model, 'attachment', 'attachments', slug),
        )

    def test_migration_helper_video_path_old_prefix(self):
        """_rename_records converts 'videos/...' to '{slug}/videos/...'"""
        _migrate_video_paths, _ = self._load_migration_helpers()

        from django.apps import apps
        VideoModel = apps.get_model('video', 'Video')
        video = VideoModel.objects.create(
            patient=self.patient,
            video_file='videos/2025/01/test_video.mp4',
            title='Test Video',
            recorded_on=timezone.now().date(),
        )

        _migrate_video_paths(VideoModel, 'path-test')

        video.refresh_from_db()
        self.assertTrue(
            video.video_file.name.startswith('path-test/videos/'),
            f"Expected path-test/videos/..., got: {video.video_file.name}",
        )

    def test_migration_helper_attachment_path_old_prefix(self):
        """_rename_records converts 'attachments/...' to '{slug}/attachments/...'"""
        _, _migrate_attachment_paths = self._load_migration_helpers()

        # Use bulk_create to bypass Attachment.save() / full_clean() which validates the file exists
        AttachmentModel = Attachment
        att = AttachmentModel(
            patient=self.patient,
            attachment='attachments/report.pdf',
            title='Test Report',
        )
        AttachmentModel.objects.bulk_create([att])
        att = AttachmentModel.objects.filter(
            patient=self.patient,
            title='Test Report',
        ).first()

        _migrate_attachment_paths(AttachmentModel, 'path-test')

        att.refresh_from_db()
        self.assertTrue(
            att.attachment.name.startswith('path-test/attachments/'),
            f"Expected path-test/attachments/..., got: {att.attachment.name}",
        )

    def test_migration_helper_idempotent_already_migrated(self):
        """Path migration is idempotent — already-migrated paths are not changed."""
        _migrate_video_paths, _ = self._load_migration_helpers()

        from django.apps import apps
        VideoModel = apps.get_model('video', 'Video')
        video = VideoModel.objects.create(
            patient=self.patient,
            video_file='path-test/videos/2025/01/already_migrated.mp4',
            title='Already Migrated',
            recorded_on=timezone.now().date(),
        )
        original_name = video.video_file.name

        # Running again should not change the path
        _migrate_video_paths(VideoModel, 'path-test')

        video.refresh_from_db()
        self.assertEqual(video.video_file.name, original_name)
