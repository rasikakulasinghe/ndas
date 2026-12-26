# institution/migrations/0002_default_institution_data.py

import os
import shutil
import logging
from datetime import timedelta, date
from django.db import migrations
from django.conf import settings

logger = logging.getLogger(__name__)


# Status mapping: old Subscription.status (lowercase) → new SubscriptionStatus (uppercase)
_SUBSCRIPTION_STATUS_MAP = {
    'active': 'ACTIVE',
    'expired': 'EXPIRED',
    'grace_period': 'GRACE',
}


def migrate_to_default_institution(apps, schema_editor):
    """
    Atomic data migration: create default_institution from existing Subscription singleton,
    then assign all existing Patients, Users, and file records to it.

    Physical media files are moved to the institution-partitioned directory structure.
    File move failures are logged as warnings but do NOT abort the migration.
    """
    from django.db import transaction

    Institution = apps.get_model('institution', 'Institution')
    Subscription = apps.get_model('users', 'Subscription')
    Patient = apps.get_model('patients', 'Patient')
    CustomUser = apps.get_model('users', 'CustomUser')
    Video = apps.get_model('video', 'Video')
    Attachment = apps.get_model('patients', 'Attachment')

    with transaction.atomic():
        # ── Step A: Resolve default institution config ───────────────────────
        default_name = getattr(settings, 'DEFAULT_INSTITUTION_NAME', 'Default Institution')
        default_slug = getattr(settings, 'DEFAULT_INSTITUTION_SLUG', 'default')

        # ── Step B: Read Subscription singleton ──────────────────────────────
        sub = Subscription.objects.filter(pk=1).first()

        # Map subscription fields
        if sub:
            old_status = sub.status  # 'active', 'expired', 'grace_period'
            new_status = _SUBSCRIPTION_STATUS_MAP.get(old_status, 'ACTIVE')
            subscription_start = sub.start_date
            # grace_period_end = expiration_date + grace_period_days
            expiration = sub.start_date + timedelta(days=sub.duration_days)
            grace_period_end = expiration + timedelta(days=sub.grace_period_days)
        else:
            # No subscription record exists — use safe defaults
            new_status = 'ACTIVE'
            subscription_start = date.today()
            grace_period_end = None

        # ── Step C: Create the default institution ────────────────────────────
        default_institution = Institution.objects.create(
            name=default_name,
            slug=default_slug,
            subscription_status=new_status,
            subscription_start=subscription_start,
            grace_period_end=grace_period_end,
            is_active=True,
        )

        # ── Step D: Assign all Patients to default_institution ────────────────
        patient_count = Patient.objects.filter(institution__isnull=True).update(
            institution=default_institution
        )
        logger.info(f"[Migration 0002] Assigned {patient_count} patients to {default_slug}")

        # ── Step E: Assign all non-SUPERADMIN Users to default_institution ────
        user_count = CustomUser.objects.filter(
            institution__isnull=True,
        ).exclude(
            user_type='SUPERADMIN'
        ).exclude(
            is_superuser=True
        ).update(institution=default_institution)
        logger.info(f"[Migration 0002] Assigned {user_count} users to {default_slug}")

        # ── Step F: Update the file names in the database ─────────────────────
        pairs = (
            _rename_records(Video, 'video_file', 'videos', default_slug)
            + _rename_records(Attachment, 'attachment', 'attachments', default_slug)
        )

    # ── Step G: Move the files on disk ───────────────────────────────────────
    # A file move cannot be rolled back, and a migration is one transaction, so
    # the files wait for its commit.
    transaction.on_commit(
        lambda: _move_files(pairs, str(settings.MEDIA_ROOT)),
        using=schema_editor.connection.alias,
    )


def _rename_records(model, field, folder, slug):
    """
    Put every file name of `model` under '{slug}/{folder}/' in the database.

    '{folder}/2024/x' becomes '{slug}/{folder}/2024/x'. From any other folder only
    the file name is kept, with a number added if that name is taken. Names
    already under '{slug}/' are left unchanged. Returns (old name, new name) pairs.
    """
    names = {name for name in model.objects.values_list(field, flat=True) if name}
    taken = {name for name in names if name.startswith(f'{slug}/')}
    pairs = []
    # Names that keep their subfolders first, so that a number goes to the others
    for old_name in sorted(names - taken, key=lambda n: (not n.startswith(f'{folder}/'), n)):
        if old_name.startswith(f'{folder}/'):
            tail = old_name[len(folder) + 1:]
        else:
            tail = os.path.basename(old_name)
        root, ext = os.path.splitext(tail)
        new_name, number = f'{slug}/{folder}/{tail}', 1
        while new_name in taken:
            new_name, number = f'{slug}/{folder}/{root}_{number}{ext}', number + 1
        taken.add(new_name)
        model.objects.filter(**{field: old_name}).update(**{field: new_name})
        pairs.append((old_name, new_name))
    logger.info(f"[Migration 0002] Renamed {len(pairs)} file name(s) to {slug}/{folder}/")
    return pairs


def _move_files(pairs, media_root):
    """
    Move the files on disk to follow their records. Never overwrites a file, and
    never raises OSError: the database has already committed. Every file that is
    not where its record says is named in a warning.
    """
    moved = failed = 0
    for old_name, new_name in pairs:
        old_path = os.path.join(media_root, old_name)
        new_path = os.path.join(media_root, new_name)
        try:
            if os.path.exists(new_path):
                if not os.path.exists(old_path):
                    continue  # already moved
                raise FileExistsError(f"'{new_name}' already exists")
            os.makedirs(os.path.dirname(new_path), exist_ok=True)
            shutil.move(old_path, new_path)
            moved += 1
        except OSError as e:
            logger.warning(f"[Migration 0002] Could not move '{old_name}' to '{new_name}': {e}")
            failed += 1
    logger.info(f"[Migration 0002] Files: moved={moved}, failed={failed}")
    if failed:
        logger.warning(
            f"[Migration 0002] {failed} file(s) were not moved. The database holds the new "
            f"names; move each file listed above by hand."
        )


def reverse_migration(apps, schema_editor):
    """
    Reverse this migration — deletes the default_institution record.

    IMPORTANT: Physical file moves CANNOT be reversed automatically.
    Reversing will attempt to delete the Institution record. This will fail with
    a django.db.models.ProtectedError if any Patient or CustomUser still FK-references it.
    Run only in a clean test environment.
    """
    Institution = apps.get_model('institution', 'Institution')
    default_slug = getattr(settings, 'DEFAULT_INSTITUTION_SLUG', 'default')
    Institution.objects.filter(slug=default_slug).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('institution', '0001_initial'),
        ('patients', '0008_alter_diagnosislist_options_and_more'),
        ('patients', '0009_alter_attachment_attachment'),
        ('video', '0007_alter_video_video_file'),
        ('users', '0009_customuser_institution_customuser_user_type'),
    ]

    operations = [
        migrations.RunPython(
            migrate_to_default_institution,
            reverse_code=reverse_migration,
        ),
    ]
