"""
What a restore may never do silently: lose work entered while it runs, empty a
hospital the archive does not name, misreport a restore that was cut off, or
drop links that the pre-restore snapshot cannot bring back.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from backup import job_lock, restore_apply, restore_import, restore_liveness, restore_preview
from backup.models import BackupJob, RestoreUpload
from backup.restore_apply import RestoreError
from backup.restore_validation import get_upload_dir, get_upload_path
from backup.services import get_archive_path
from backup.tests.test_restore_apply import RestoreApplyTestBase
from institution.models import Institution, PatientMoveLog
from ndas.custom_codes.choice import (
    BackupJobScopeType,
    BackupJobStatus,
    BackupJobType,
    RestoreAuthenticity,
    RestoreUploadStatus,
    UserType,
)
from patients.models import Bookmark, IndicationsForGMA, Patient
from referral.models import ReferralSent

User = get_user_model()
DATE_SCOPED = {'date_filter': {'applied': True, 'start': '2026-01-01', 'end': None}}


class WorkEnteredDuringRestoreTest(RestoreApplyTestBase):
    """F-002: a change between the snapshot and the delete stops the restore."""

    def restore_while(self, change):
        self.patient = self.make_patient(self.inst, baby_name='Before', bht='W-1')
        job = self.start(self.build_and_confirm(self.inst))
        real = restore_apply.take_snapshot

        def snapshot_then_change(*args, **kwargs):
            result = real(*args, **kwargs)
            change()
            return result

        with mock.patch('backup.restore_apply.take_snapshot', snapshot_then_change):
            return self.run_restore_command(job)

    def assertStopped(self, job):
        self.assertEqual(job.status, BackupJobStatus.FAILED)
        self.assertIn('changed after the restore began', job.error_message)
        job.restore_upload.refresh_from_db()
        self.assertEqual(job.restore_upload.status, RestoreUploadStatus.CONFIRMED)

    def test_new_patient_stops_the_restore_and_is_kept(self):
        self.assertStopped(self.restore_while(lambda: self.make_patient(self.inst, baby_name='Late', bht='W-2')))
        self.assertTrue(Patient.objects.filter(bht='W-2').exists())

    def test_edited_patient_stops_the_restore_and_keeps_the_edit(self):
        self.assertStopped(self.restore_while(
            lambda: Patient.objects.filter(pk=self.patient.pk).update(baby_name='Corrected'),
        ))
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.baby_name, 'Corrected')

    def test_changed_many_to_many_stops_the_restore(self):
        indication = IndicationsForGMA.objects.create(title='Preterm')
        self.assertStopped(self.restore_while(lambda: self.patient.indecation_for_gma.add(indication)))

    def test_change_at_another_hospital_does_not_stop_it(self):
        job = self.restore_while(lambda: self.make_patient(self.inst2, baby_name='Elsewhere', bht='W-3'))
        self.assertEqual(job.status, BackupJobStatus.COMPLETED)

    def test_postgresql_locks_every_restored_table_before_comparing(self):
        cursor = mock.MagicMock()
        opened = mock.MagicMock()
        opened.__enter__.return_value = cursor
        opened.__exit__.return_value = False
        with mock.patch.object(connection, 'vendor', 'postgresql'), \
                mock.patch.object(connection, 'cursor', return_value=opened):
            restore_apply._block_writers(self.make_job(self.inst))
        sql = cursor.execute.call_args.args[0]
        self.assertIn('IN SHARE ROW EXCLUSIVE MODE', sql)
        self.assertIn('"patients_patient"', sql)
        self.assertIn(f'"{Patient.indecation_for_gma.through._meta.db_table}"', sql)


class CommittedRestoreTest(RestoreApplyTestBase):
    """F-031: once the data is replaced, no failure may call it unchanged."""

    def test_failure_after_the_commit_closes_the_upload(self):
        self.make_patient(self.inst, bht='C-1')
        job = self.start(self.build_and_confirm(self.inst))
        with mock.patch('backup.restore_apply.restore_media', side_effect=RuntimeError('killed')):
            self.run_restore_command(job)

        job.restore_upload.refresh_from_db()
        self.assertEqual(job.status, BackupJobStatus.FAILED)
        self.assertEqual(job.restore_upload.status, RestoreUploadStatus.APPLIED)
        self.assertIn('already replaced', job.error_message)
        self.assertIn(f'snapshot job {job.pre_restore_snapshot_id}', job.error_message)
        self.assertNotIn('unchanged', job.error_message)

    def test_failure_before_the_commit_returns_the_upload(self):
        self.make_patient(self.inst, bht='C-2')
        job = self.start(self.build_and_confirm(self.inst))
        with mock.patch('backup.restore_apply._load_records', side_effect=RestoreError('bad record')):
            self.run_restore_command(job)
        job.restore_upload.refresh_from_db()
        self.assertEqual(job.restore_upload.status, RestoreUploadStatus.CONFIRMED)

    def applying_upload(self, **kwargs):
        upload = RestoreUpload.objects.create(
            uploaded_by=self.user, status=RestoreUploadStatus.APPLYING, confirmed_at=timezone.now(), **kwargs,
        )
        get_upload_dir(upload).mkdir(parents=True, exist_ok=True)
        return upload

    def age(self, *objects):
        for obj in objects:
            type(obj).objects.filter(pk=obj.pk).update(updated_at=timezone.now() - timedelta(hours=2))

    def test_sweep_closes_an_upload_whose_job_had_completed(self):
        upload = self.applying_upload(confirmed_snapshot={'digest': 'd'})
        self.make_job(self.inst, status=BackupJobStatus.COMPLETED, restore_upload=upload)
        self.age(upload)
        call_command('sweep_stale_jobs')
        upload.refresh_from_db()
        self.assertEqual(upload.status, RestoreUploadStatus.APPLIED)

    def test_sweep_names_the_date_scoped_case(self):
        upload = self.applying_upload(confirmed_snapshot={'digest': 'd', **DATE_SCOPED})
        job = self.make_job(self.inst, restore_upload=upload)
        restore_liveness.mark_committed(upload, job.id)
        self.age(job, upload)
        call_command('sweep_stale_jobs')
        job.refresh_from_db()
        self.assertIn('already been imported', job.error_message)

    def test_sweep_removes_the_import_spool(self):
        """F-082: it holds unencrypted patient records."""
        upload = self.applying_upload(confirmed_snapshot={'digest': 'd', **DATE_SCOPED})
        job = self.make_job(self.inst, restore_upload=upload)
        spool = restore_import.spool_dir(upload, job.id)
        spool.mkdir()
        (spool / 'spool.sqlite3').write_bytes(b'patient records')
        self.age(job)
        call_command('sweep_stale_jobs')
        self.assertFalse(spool.exists())

    def test_sweep_removes_a_partial_archive_but_not_the_log(self):
        job = self.make_job(self.inst, job_type=BackupJobType.BACKUP)
        archive = get_archive_path(job)
        archive.parent.mkdir(parents=True)
        archive.write_bytes(b'half a zip')
        log = archive.parent / 'run_backup.log'
        log.write_text('why it died')
        self.age(job)
        call_command('sweep_stale_jobs')
        self.assertFalse(archive.exists())
        self.assertTrue(log.exists())

    def test_sweep_spares_the_snapshot_of_a_live_restore(self):
        upload = self.applying_upload(confirmed_snapshot={'digest': 'd'})
        snapshot = self.make_job(self.inst, job_type=BackupJobType.PRE_RESTORE_SNAPSHOT)
        self.make_job(self.inst, restore_upload=upload, pre_restore_snapshot=snapshot)
        self.age(snapshot)
        with restore_liveness.Heartbeat(upload):
            call_command('sweep_stale_jobs')
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.status, BackupJobStatus.RUNNING)


class SnapshotRoundTripTest(RestoreApplyTestBase):
    """F-080 and F-084: restoring the snapshot undoes the restore."""

    def restore(self, archive_path):
        job = self.run_restore_command(self.start(self.stage_and_confirm(archive_path)))
        self.assertEqual(job.status, BackupJobStatus.COMPLETED, job.error_message)
        return job

    def test_snapshot_is_verified_and_brings_back_links_and_move_history(self):
        _job, empty_archive, _checksum = self.export_archive(self.inst)
        patient = self.make_patient(self.inst, baby_name='Added later', bht='L-1')
        referral = self.make_referral(self.inst, patient)
        log = self.make_move_log(patient, self.inst)

        first = self.restore(empty_archive)
        referral.refresh_from_db()
        self.assertIsNone(referral.patient_id)
        self.assertFalse(PatientMoveLog.objects.filter(pk=log.pk).exists())

        undo = self.restore(get_archive_path(first.pre_restore_snapshot))

        self.assertEqual(undo.restore_upload.authenticity, RestoreAuthenticity.VERIFIED)
        referral.refresh_from_db()
        self.assertEqual(referral.patient_id, patient.pk)
        restored = PatientMoveLog.objects.get(pk=log.pk)
        self.assertEqual((restored.patient_id, restored.moved_by_id), (patient.pk, self.user.pk))
        self.assertLess(abs(restored.created_at - log.created_at), timedelta(milliseconds=2))

    def test_newer_referral_link_is_not_overwritten(self):
        _job, empty_archive, _checksum = self.export_archive(self.inst)
        patient = self.make_patient(self.inst, bht='L-2')
        referral = self.make_referral(self.inst, patient)
        first = self.restore(empty_archive)
        other = self.make_patient(self.inst2, bht='L-3')
        ReferralSent.objects.filter(pk=referral.pk).update(patient=other)
        self.restore(get_archive_path(first.pre_restore_snapshot))
        referral.refresh_from_db()
        self.assertEqual(referral.patient_id, other.pk)

    def test_bookmarks_left_without_a_record_are_reported(self):
        _job, empty_archive, _checksum = self.export_archive(self.inst)
        patient = self.make_patient(self.inst, bht='L-4')
        Bookmark.objects.bulk_create([Bookmark(
            title='Follow up', bookmark_type='Patient', object_id=patient.pk, owner=self.user,
        )])
        job = self.restore(empty_archive)
        self.assertIn('1 bookmark(s) point to records', job.error_message)


class ExtraInstitutionsTest(RestoreApplyTestBase):
    """F-003: hospitals a system-wide archive does not name."""

    def setUp(self):
        super().setUp()
        self.make_patient(self.inst, bht='S-1')
        _job, self.system_archive, _checksum = self.export_archive(self.inst, scope_type=BackupJobScopeType.SYSTEM)
        self.newer = Institution.objects.create(name='Newer Hosp', slug='newer-hosp', created_by=self.user)

    def validated_upload(self):
        with mock.patch('backup.restore_preview.confirm_upload', return_value=mock.Mock(ok=True)):
            return self.stage_and_confirm(self.system_archive)

    def test_preview_counts_every_row_and_names_the_extra_hospital(self):
        self.make_patient(self.newer, bht='S-2')
        self.make_patient(self.newer, bht='S-3')
        self.make_patient(None, bht='S-4')
        preview = restore_preview.build_preview(self.validated_upload())
        rows = {row['key']: row for row in preview['models']}
        self.assertEqual(rows['patients.patient']['current_count'], 4)
        self.assertEqual(
            preview['extra_institutions'], [{'slug': 'newer-hosp', 'name': 'Newer Hosp', 'patients': 2}],
        )

    def test_confirming_needs_the_second_acknowledgement(self):
        self.make_patient(self.newer, bht='S-2')
        upload = self.validated_upload()
        digest = restore_preview.build_preview(upload)['digest']

        refused = restore_preview.confirm_upload(upload.id, self.user, digest, True)
        self.assertEqual((refused.ok, refused.code), (False, restore_preview.NOT_ACKNOWLEDGED))
        self.assertIn('Newer Hosp', refused.message)
        self.assertTrue(restore_preview.confirm_upload(upload.id, self.user, digest, True, True).ok)

    def test_hospital_that_gains_patients_after_the_preview_changes_the_digest(self):
        upload = self.validated_upload()
        before = restore_preview.build_preview(upload)['digest']
        self.make_patient(self.newer, bht='S-2')
        self.assertNotEqual(restore_preview.build_preview(upload)['digest'], before)

    @override_settings(MULTI_INSTITUTION_ENABLED=True, RATELIMIT_ENABLE=False)
    def test_page_shows_the_hospital_and_posts_the_second_box(self):
        self.make_patient(self.newer, bht='S-2')
        upload = self.validated_upload()
        client = Client()
        client.force_login(self.user)
        session = client.session
        session['active_institution_id'] = self.inst.id
        session.save()
        page = client.get(reverse('backup:restore-preview', args=[upload.pk]))
        self.assertContains(page, 'These institutions are not in the archive')
        self.assertContains(page, 'name="acknowledge_extra"')
        data = {'digest': restore_preview.build_preview(upload)['digest'], 'acknowledge': 'on'}
        url = reverse('backup:restore-confirm', args=[upload.pk])
        client.post(url, data)
        upload.refresh_from_db()
        self.assertEqual(upload.status, RestoreUploadStatus.VALIDATED)
        client.post(url, {**data, 'acknowledge_extra': 'on'})
        upload.refresh_from_db()
        self.assertEqual(upload.status, RestoreUploadStatus.CONFIRMED)


@override_settings(MULTI_INSTITUTION_ENABLED=True, RATELIMIT_ENABLE=False)
class WriteGuardTest(RestoreApplyTestBase):
    """F-002: nobody can save into a hospital that is being restored."""

    def setUp(self):
        super().setUp()
        self.doctor = self.staff('guard_a', self.inst, '0770000611')
        self.other_doctor = self.staff('guard_b', self.inst2, '0770000612')
        self.add_url = reverse('add-patient')

    def staff(self, name, institution, mobile):
        return User.objects.create_user(
            username=name, password='x', position='Medical Officer', mobile_primary=mobile,
            user_type=UserType.USER, institution=institution,
        )

    def post(self, user, url=None, **headers):
        client = Client()
        client.force_login(user)
        return client.post(url or self.add_url, {}, **headers)

    def restore_job(self, **kwargs):
        upload = RestoreUpload.objects.create(
            uploaded_by=self.user, status=RestoreUploadStatus.APPLYING, confirmed_at=timezone.now(),
            confirmed_snapshot=kwargs.pop('confirmed_snapshot', {'digest': 'd'}),
        )
        return self.make_job(kwargs.pop('institution', self.inst), restore_upload=upload, **kwargs)

    def test_save_is_refused_while_a_full_restore_is_pending_or_running(self):
        for status in (BackupJobStatus.PENDING, BackupJobStatus.RUNNING):
            with self.subTest(status):
                job = self.restore_job(status=status)
                response = self.post(self.doctor)
                self.assertEqual(response.status_code, 503)
                self.assertContains(response, 'Nothing was saved', status_code=503)
                self.assertIn('Retry-After', response)
                job.delete()

    def test_reading_another_hospital_and_a_finished_restore_are_not_affected(self):
        job = self.restore_job()
        client = Client()
        client.force_login(self.doctor)
        self.assertEqual(client.get(self.add_url).status_code, 200)
        self.assertNotEqual(self.post(self.other_doctor).status_code, 503)
        BackupJob.objects.filter(pk=job.pk).update(status=BackupJobStatus.COMPLETED)
        self.assertNotEqual(self.post(self.doctor).status_code, 503)

    def test_multi_and_system_restores_cover_their_hospitals(self):
        job = self.restore_job(scope_type=BackupJobScopeType.MULTI, institutions=[self.inst2])
        self.assertNotEqual(self.post(self.doctor).status_code, 503)
        self.assertEqual(self.post(self.other_doctor).status_code, 503)
        job.delete()
        self.restore_job(scope_type=BackupJobScopeType.SYSTEM)
        self.assertEqual(self.post(self.doctor).status_code, 503)

    def test_date_scoped_restore_and_plain_backup_block_nothing(self):
        self.restore_job(confirmed_snapshot={'digest': 'd', **DATE_SCOPED})
        self.make_job(self.inst, job_type=BackupJobType.BACKUP)
        self.assertNotEqual(self.post(self.doctor).status_code, 503)

    def test_dead_restore_stops_blocking_without_the_sweep(self):
        job = self.restore_job()
        BackupJob.objects.filter(pk=job.pk).update(updated_at=timezone.now() - timedelta(minutes=31))
        self.assertNotEqual(self.post(self.doctor).status_code, 503)
        with restore_liveness.Heartbeat(job.restore_upload):
            self.assertEqual(self.post(self.doctor).status_code, 503)

    def test_script_requests_get_json(self):
        self.restore_job()
        response = self.post(self.doctor, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.json()['success'])

    def test_logout_and_backup_pages_still_work(self):
        self.restore_job()
        for name in ('user-logout', 'backup:backup-create'):
            with self.subTest(name):
                self.assertNotEqual(self.post(self.doctor, reverse(name)).status_code, 503)

    def test_institution_pages_are_blocked_only_by_the_admins_own_restore(self):
        admin = User.objects.create_user(
            username='guard_admin', password='x', position='Administrator', mobile_primary='0770000613',
            user_type=UserType.ADMIN, institution=self.inst2,
        )
        self.restore_job()
        self.assertNotEqual(self.post(admin, '/institution/settings/').status_code, 503)
        self.restore_job(institution=self.inst2)
        self.assertEqual(self.post(admin, '/institution/settings/').status_code, 503)

    def test_super_admin_without_an_institution_is_covered_too(self):
        self.restore_job()
        self.assertEqual(self.post(self.user, '/admin/patients/patient/add/').status_code, 503)


class JobLockTest(RestoreApplyTestBase):
    """F-081"""

    def test_postgresql_takes_the_transaction_lock_before_reading(self):
        cursor = mock.MagicMock()
        opened = mock.MagicMock()
        opened.__enter__.return_value = cursor
        opened.__exit__.return_value = False
        with mock.patch.object(connection, 'vendor', 'postgresql'), \
                mock.patch.object(connection, 'cursor', return_value=opened):
            job_lock.serialize_job_changes()
        self.assertIn('pg_advisory_xact_lock', cursor.execute.call_args.args[0])

    def test_both_job_creators_take_it(self):
        self.make_patient(self.inst, bht='J-1')
        upload = self.build_and_confirm(self.inst)
        with mock.patch('backup.restore_apply.serialize_job_changes') as outer, \
                mock.patch('backup.job_lock.serialize_job_changes') as inner:
            self.start(upload)
        outer.assert_called_once()
        inner.assert_called_once()


@override_settings(MULTI_INSTITUTION_ENABLED=True, RATELIMIT_ENABLE=False)
class BackupPagesTest(RestoreApplyTestBase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            username='pages_admin', password='Testpass1!', position='Administrator', mobile_primary='0770000621',
            user_type=UserType.ADMIN, institution=self.inst,
        )

    def client_for(self, user):
        client = Client()
        client.force_login(user)
        if user == self.user:
            session = client.session
            session['active_institution_id'] = self.inst.id
            session.save()
        return client

    def shared_jobs(self):
        for scope_type in (BackupJobScopeType.MULTI, BackupJobScopeType.SYSTEM):
            job = self.make_job(
                self.inst, scope_type=scope_type, institutions=[self.inst, self.inst2],
                job_type=BackupJobType.BACKUP, status=BackupJobStatus.COMPLETED,
                error_message='video.mp4 of the other hospital is missing',
            )
            archive = get_archive_path(job)
            archive.parent.mkdir(parents=True, exist_ok=True)
            archive.write_bytes(b'every hospital')
            yield job, archive

    def test_hospital_admin_sees_a_shared_backup_but_cannot_download_or_delete_it(self):
        """F-001"""
        client = self.client_for(self.admin)
        for job, archive in self.shared_jobs():
            with self.subTest(job.scope_type):
                download = reverse('backup:backup-download', args=[job.pk])
                delete = reverse('backup:backup-delete', args=[job.pk])
                page = client.get(reverse('backup:backup-history'))
                self.assertContains(page, 'Super admin only')
                self.assertNotContains(page, download)
                self.assertNotContains(page, delete)
                self.assertNotContains(page, 'of the other hospital')
                self.assertEqual(client.get(download).status_code, 404)
                response = client.delete(delete, data='{"password": "Testpass1!"}', content_type='application/json')
                self.assertEqual(response.status_code, 404)
                self.assertTrue(archive.exists())
                self.assertTrue(BackupJob.objects.filter(pk=job.pk).exists())

    def test_super_admin_keeps_both_actions(self):
        client = self.client_for(self.user)
        for job, _archive in self.shared_jobs():
            download = reverse('backup:backup-download', args=[job.pk])
            self.assertContains(client.get(reverse('backup:backup-history')), download)
            response = client.get(download)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b''.join(response.streaming_content), b'every hospital')

    def test_date_error_names_the_field_and_not_the_form(self):
        """F-077"""
        response = self.client_for(self.user).post(
            reverse('backup:backup-create'), {'mode': 'single', 'start_date': 'nonsense'},
        )
        self.assertContains(response, '<strong>Start date</strong> -- Enter a valid date.')

    def status_page(self, job_status, snapshot, date_filter=None):
        upload = RestoreUpload.objects.create(
            uploaded_by=self.user, status=RestoreUploadStatus.APPLIED, confirmed_at=timezone.now(),
            confirmed_snapshot=snapshot,
            manifest_summary={'scope_type': 'single', 'institutions': [self.inst.slug], 'record_counts': {},
                              'date_filter': date_filter or {'applied': False, 'start': None, 'end': None}},
        )
        self.make_job(self.inst, status=job_status, restore_upload=upload, error_message='It was killed.')
        return self.client_for(self.user).get(reverse('backup:restore-status', args=[upload.pk]))

    def test_restore_cut_off_after_its_commit_is_not_shown_as_finished(self):
        """F-078 and F-031"""
        for snapshot, note in (({'digest': 'd'}, 'has been replaced'),
                               ({'digest': 'd', **DATE_SCOPED}, 'Existing patients were not changed')):
            with self.subTest(note):
                page = self.status_page(BackupJobStatus.FAILED, snapshot)
                self.assertContains(page, 'Restore stopped partway')
                self.assertContains(page, note)
                self.assertNotContains(page, 'Restore applied')

    def test_finished_restore_is_still_shown_as_applied(self):
        page = self.status_page(BackupJobStatus.COMPLETED, {'digest': 'd'})
        self.assertContains(page, 'Restore applied')
        self.assertNotContains(page, 'stopped partway')

    def test_date_filter_without_the_applied_flag_is_not_called_a_full_export(self):
        """F-190"""
        page = self.status_page(
            BackupJobStatus.COMPLETED, {'digest': 'd'}, {'applied': False, 'start': '2026-01-01', 'end': None},
        )
        self.assertNotContains(page, 'full export')

    def preview_page(self, **summary):
        upload = RestoreUpload.objects.create(
            uploaded_by=self.user, status=RestoreUploadStatus.VALIDATED, authenticity=RestoreAuthenticity.VERIFIED,
            archive_sha256='a' * 64, size_bytes=6,
            manifest_summary={'scope_type': 'single', 'institutions': [self.inst.slug], 'schema_version': 'f',
                              'record_counts': {}, 'date_filter': {'applied': False, 'start': None, 'end': None},
                              **summary},
            match_summary={
                'institution_slug': self.inst.slug, 'target_institution_id': self.inst.id, 'skip': [],
                'import': [{'archive_pk': 1, 'matched_fields': [], 'identifiers': {'bht': 'B-1'},
                            'identifiers_elsewhere': ['bht']}],
                'excluded': [{'archive_pk': 2, 'matched_fields': [], 'identifiers': {},
                              'reason': 'likely-duplicate', 'existing_patient_ids': [9]}],
            } if summary else None,
        )
        get_upload_dir(upload).mkdir(parents=True, exist_ok=True)
        get_upload_path(upload).write_bytes(b'staged')
        return self.client_for(self.user).get(reverse('backup:restore-preview', args=[upload.pk]))

    def test_date_scoped_preview_does_not_say_replaced(self):
        """F-079, F-011 and F-035"""
        page = self.preview_page(**DATE_SCOPED)
        self.assertContains(page, 'New patients added')
        self.assertContains(page, 'Likely duplicate')
        self.assertContains(page, 'another institution has a patient with the same bht')
        self.assertNotContains(page, 'Replaced')
        self.assertNotContains(page, 'loses its link')

    def test_full_preview_says_replaced_and_explains_the_referral_links(self):
        page = self.preview_page()
        self.assertContains(page, 'Replaced')
        self.assertContains(page, 'loses its link')
