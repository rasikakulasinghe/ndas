"""
ndas/tests/test_delete_helpers.py

Regression tests for the has_delete_permission() Bookmark ownership fix.
Part of spec-fix-auth-permission-bypasses.

Previously, ANY staff user could delete ANY Bookmark regardless of ownership.
The fix scopes staff deletion of bookmarks to entity.owner == user, matching
the documented "staff delete own records" rule.
"""
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone

from django.template.defaultfilters import filesizeformat

from backup.models import BackupJob
from ndas.custom_codes.choice import BackupJobScopeType, BackupJobStatus, BackupJobType
from ndas.custom_codes.delete_helpers import (
    get_entity_detail_items, get_entity_warning_items, has_delete_permission,
)
from patients.models import Bookmark, Patient

User = get_user_model()


class HasDeletePermissionBookmarkTest(TestCase):
    def setUp(self):
        self.owner_staff = User.objects.create_user(
            username='dh_owner',
            password='Testpass1!',
            email='dh_owner@example.com',
            is_staff=True,
        )
        self.other_staff = User.objects.create_user(
            username='dh_other',
            password='Testpass1!',
            email='dh_other@example.com',
            is_staff=True,
        )
        self.superuser = User.objects.create_user(
            username='dh_super',
            password='Testpass1!',
            email='dh_super@example.com',
            is_staff=True,
            is_superuser=True,
        )
        # This test suite is about has_delete_permission()'s ownership logic,
        # not bookmarked-object existence — but Bookmark.save() runs that
        # validation regardless, so object_id must point at a real row.
        self.patient = Patient.objects.create(
            bht='BHT-DH-001',
            baby_name='Delete Helper Baby',
            mother_name='Delete Helper Mother',
            gender='Male',
            dob_tob=timezone.now(),
            mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=34,
            tp_mobile='0771234567',
            added_by=self.owner_staff,
        )
        self.bookmark = Bookmark.objects.create(
            title='Test Bookmark',
            bookmark_type='Patient',
            object_id=self.patient.pk,
            owner=self.owner_staff,
            added_by=self.owner_staff,
        )
        # added_by != owner (e.g. an admin created it on another user's behalf) —
        # regression case for the generic added_by branch leaking Bookmark
        # delete rights when it ran before the owner-specific check.
        self.bookmark_added_by_other = Bookmark.objects.create(
            title='Added By Other',
            bookmark_type='Patient',
            object_id=self.patient.pk,
            owner=self.owner_staff,
            added_by=self.other_staff,
        )

    def test_staff_deletes_own_bookmark_succeeds(self):
        """Given a staff user who owns the bookmark, expect permission granted."""
        self.assertTrue(has_delete_permission(self.owner_staff, self.bookmark))

    def test_non_staff_owner_can_delete_own_bookmark_only(self):
        """EDGE-23/ADV-53: ownership alone decides, whatever the staff status."""
        self.owner_staff.is_staff = False
        self.other_staff.is_staff = False
        self.assertTrue(has_delete_permission(self.owner_staff, self.bookmark))
        self.assertFalse(has_delete_permission(self.other_staff, self.bookmark))

    def test_who_added_a_record_decides_not_the_staff_flag(self):
        """F-004: accounts made under /institution/ never get is_staff."""
        for is_staff in (True, False):
            with self.subTest(is_staff=is_staff):
                self.owner_staff.is_staff = self.other_staff.is_staff = is_staff
                self.assertTrue(has_delete_permission(self.owner_staff, self.patient))
                self.assertFalse(has_delete_permission(self.other_staff, self.patient))

    def test_record_without_added_by_is_for_superusers_only(self):
        self.patient.added_by = None
        self.assertFalse(has_delete_permission(self.owner_staff, self.patient))
        self.assertTrue(has_delete_permission(self.superuser, self.patient))

    def test_staff_deletes_others_bookmark_fails(self):
        """Given a staff user who does NOT own the bookmark, expect permission denied (the fix)."""
        self.assertFalse(has_delete_permission(self.other_staff, self.bookmark))

    def test_superuser_deletes_any_bookmark_succeeds(self):
        """Given a superuser, expect permission granted regardless of ownership (unchanged)."""
        self.assertTrue(has_delete_permission(self.superuser, self.bookmark))

    def test_staff_added_by_but_not_owner_cannot_delete(self):
        """
        Regression: a staff user who is added_by on a bookmark they don't own
        must be denied — the owner check must run before (not after) the
        generic added_by branch, or this would incorrectly return True.
        """
        self.assertFalse(has_delete_permission(self.other_staff, self.bookmark_added_by_other))

    def test_owner_can_delete_even_when_added_by_someone_else(self):
        """The true owner can always delete, regardless of who added_by is."""
        self.assertTrue(has_delete_permission(self.owner_staff, self.bookmark_added_by_other))


class BackupJobDeleteModalItemsTest(TestCase):
    """Deferred-work batch 4: the BackupJob delete modal shows the archive
    size (as the history page sets it on each row) and, for a snapshot, the
    rollback-loss warning. Unsaved, system-scoped instances -- no DB needed."""

    def _job(self, **overrides):
        fields = dict(
            job_type=BackupJobType.BACKUP,
            status=BackupJobStatus.COMPLETED,
            scope_type=BackupJobScopeType.SYSTEM,
        )
        fields.update(overrides)
        return BackupJob(**fields)

    def test_size_detail_formatted_from_archive_size_bytes(self):
        job = self._job()
        job.archive_size_bytes = 2048
        self.assertEqual(get_entity_detail_items(job)['Size'], filesizeformat(2048))

    def test_size_unavailable_for_completed_job_without_archive(self):
        job = self._job()
        job.archive_size_bytes = None
        self.assertEqual(get_entity_detail_items(job)['Size'], 'unavailable')

    def test_size_omitted_for_failed_job(self):
        job = self._job(status=BackupJobStatus.FAILED)
        job.archive_size_bytes = None
        self.assertNotIn('Size', get_entity_detail_items(job))

    def test_size_omitted_when_attribute_never_set(self):
        """A caller that never measured the archive gets no Size line --
        absent is not the same as 'archive missing'."""
        self.assertNotIn('Size', get_entity_detail_items(self._job()))

    def test_failed_snapshot_has_no_rollback_warning(self):
        warnings = get_entity_warning_items(
            self._job(job_type=BackupJobType.PRE_RESTORE_SNAPSHOT, status=BackupJobStatus.FAILED)
        )
        self.assertFalse(any('roll back' in w for w in warnings))

    def test_snapshot_gets_rollback_warning(self):
        warnings = get_entity_warning_items(self._job(job_type=BackupJobType.PRE_RESTORE_SNAPSHOT))
        self.assertIn(
            "Deleting this snapshot permanently removes the ability to roll back to the pre-restore state",
            warnings,
        )

    def test_plain_backup_has_no_rollback_warning(self):
        warnings = get_entity_warning_items(self._job())
        self.assertFalse(any('roll back' in w for w in warnings))
