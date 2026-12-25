# 04-backup-core findings

- **Any institution's admin can download (and delete) system-wide and multi-institution archives holding other hospitals' patients** `[Spec conflict]`
  - Where: `backup/views.py:241-245` (`_history_jobs_for`), used by `backup_download` at `:636-638`; `backup/views.py:743-747` (`_deletable_jobs_for`), used by `backup_delete` at `:825`.
  - Trigger: a super admin completes a `system` backup, or a `multi` backup of hospitals A and B. An `ADMIN` of hospital A opens `/backup/history/` and clicks Download on it.
  - Outcome: the unfiltered archive (all patients, videos, attachments of every institution) is streamed to a single-tenant admin. The same admin can also permanently delete the shared archive with only their own password.
  - Evidence: the non-superadmin branch is `Q(scope_type=SINGLE, scope=institution) | Q(scope_type=MULTI, scopes=institution) | Q(scope_type=SYSTEM)`. `backup_download` adds only `status=COMPLETED`, and `_backup_download_body` streams the whole file; there is no later scope guard. The listing is intended (`backup/tests/test_history_views.py:159` asserts it), but it conflicts with AD-102 ("Prevents: one hospital reading another's patients") and the role table (institution admin: "Own institution ... backups").
  - Fix: for non-superadmins, allow download and delete only for `scope_type=SINGLE, scope=institution`. If the row should stay visible, list it without the two actions. Add download and delete tests for SYSTEM and multi-including-own-institution jobs.

- **Edits made while a full restore is snapshotting are deleted without any copy**
  - Where: `backup/restore_apply.py:1137-1144` (`execute_restore`), with `backup/services.py:424-477`.
  - Trigger: a full restore starts. `create_export` reads all rows first, then copies every media file (up to 2 GB each), hashes the finished zip, and `preflight` streams the archive again. A clinician saves an assessment or adds a patient during that period.
  - Outcome: `apply_restore` then deletes the live scope, including the new row. It is in neither the snapshot (its DB pass was already over) nor the archive, so it cannot be recovered from the feature's own safety net. The window grows with media size.
  - Evidence: `take_snapshot(...)` -> `preflight(...)` -> `apply_restore(...)`, where `_delete_scope(plan)` re-evaluates live querysets. The only lock is `create_job_unless_overlapping`, which covers jobs, not clinical writes. No app outside `backup` checks for an active restore.
  - Fix: refuse non-GET clinical requests for the restore's scope while its job is pending/running (a small middleware check), or, inside the apply transaction before the delete, compare the scope's row counts and max `updated_at` with values taken at the snapshot and abort if they changed.

- **A full restore killed after its commit is reported as "Your data is unchanged" and handed back for retry or cancel**
  - Where: `backup/management/commands/sweep_stale_jobs.py:103,154-158`; `backup/restore_apply.py:1144-1151`; the marker is written only at `backup/restore_import.py:722-724`.
  - Trigger: the `run_restore` process dies (OOM, reboot) during `restore_media`, which runs after the database commit and can be long.
  - Outcome: no committed marker exists for a full restore, so the sweep marks the job failed, writes a `failed` audit record with zero counts and returns the upload to `confirmed`. `restore_status_partial.html:94` then says "Your data is unchanged. You can start the restore again or cancel it", while the rows have been replaced and media is only partly copied. Cancelling deletes the staged archive, so the missing media is never restored. Retrying later replaces everything entered since the commit.
  - Evidence: `sweep_stale_jobs.py:14-15` claims "the transaction never committed, so the data is unchanged"; `mark_committed` has one production caller, in the additive import.
  - Fix: call `restore_liveness.mark_committed(upload, job.id)` right after `apply_restore` returns, and give the sweep a full-restore message ("data was replaced; media may be incomplete") that keeps the archive and allows a media-only or full re-run. Correct the template text and the audit outcome. Add a sweep test for a committed full restore.

- **The sweep's second pass reverts an already-applied upload to `confirmed`**
  - Where: `backup/management/commands/sweep_stale_jobs.py:174-182`; related ordering at `backup/management/commands/run_restore.py:171-175`.
  - Trigger: `run_restore` saves its job as `completed` and dies before `mark_applied`, or `mark_applied`'s save fails (it is logged and swallowed, `restore_apply.py:442-447`). The same happens if the sweep itself dies between `_claim_and_fail` and `mark_applied`.
  - Outcome: the upload is `applying` with no active job, so 30 minutes later it is reverted to `confirmed`. If the staged file is still there, a date-scoped restore can be started again with its stale partition, and patients with no identifiers are imported twice (no unique constraint stops them).
  - Evidence: the query is `filter(status=APPLYING, updated_at__lt=cutoff).exclude(restore_jobs__status__in=ACTIVE_STATUSES)`. Neither a completed restore job nor `has_committed` is consulted, although `restore_liveness.py:14-16` says such an upload "must never go back to `confirmed`".
  - Fix: in the second pass, call `mark_applied` when any related restore job is `completed` or has a committed marker; revert only otherwise. Add a test for each case.

- **A system-wide restore deletes institutions created after the backup, and the preview does not count them**
  - Where: `backup/restore_apply.py:220-225,208-209,868-883`; `backup/restore_preview.py:108-117,216,238-244`.
  - Trigger: a system backup is taken, hospital C is onboarded and adds patients (no migration in between), and the system backup is restored.
  - Outcome: every patient, video row and assessment of hospital C is deleted and nothing replaces them. The preview lists only the institutions named in the manifest, and "Currently in this system" counts only those, so the super admin confirms without seeing C. Current patients with no institution are left out of the count too. Only the pre-restore snapshot still has the rows.
  - Evidence: for a system job `scope_args` returns `None, True, []`, so the delete set is `Patient.objects.all_institutions()`; `build_preview` calls `_live_counts([existing[s] for s in slugs if s in existing])`.
  - Fix: for `scope_type == system`, compute live counts with `_model_export_plan(system_wide=True)`, list the institutions that hold data but are absent from the archive, and block or require a separate acknowledgement.

- **The date-scoped match treats identifiers as globally unique, so patients are wrongly skipped**
  - Where: `backup/restore_validation.py:678-720` (also `:656-660`, `:782-783`).
  - Trigger: hospital A restores a date-scoped archive containing a lost patient with BHT `123`; hospital B has an unrelated patient with BHT `123`.
  - Outcome: the archived patient is put in `skip` ("Already exists on this system") or `excluded` and never imported. The restore still completes, so the missing patient is easy to overlook. The partition is final and cannot be overridden.
  - Evidence: the lookup is `Patient.objects.all_institutions().filter(**{f'{field}__in': chunk})`, justified by "The five identifiers are globally unique". The model says otherwise: `patients/models.py:418-436`, "Identifiers are unique per institution", with constraints on `["institution", f]`. The full-restore preflight already uses the per-institution rule (`restore_apply.py:738-744,768-783`). `test_restore_validation.py:794-807` locks in the old rule.
  - Fix: match against `Patient.objects.for_institution(target)` (`target` is never `None` on this path), update the docstrings, the preview text ("in any institution") and those tests.

- **An export taken while users are working can produce a "completed" backup that cannot be restored**
  - Where: `backup/services.py:431-455`.
  - Trigger: a patient is added, with a video or problem, after the export has passed `patients.patient` but before it reaches the child model. The same applies to a video added between the Video and GMAssessment passes.
  - Outcome: the child row is exported without its parent. Validation passes because it checks hashes, not references. A full restore then fails at `check_constraints` ("Applying the archive failed and was rolled back ... (IntegrityError)"), so the entire archive is unusable, discovered only when it is needed. The pre-restore snapshot has the same weakness.
  - Evidence: each queryset is evaluated separately with `qs.iterator()` in autocommit mode, and child querysets re-run the live `patient__in=patient_qs` subquery; there is no surrounding transaction. `settings.py` sets PostgreSQL to `read committed`.
  - Fix: run the DB pass from one consistent view (PostgreSQL: a `REPEATABLE READ` read-only transaction; SQLite: one read transaction, with progress saves handled outside it), or drop child records whose parent was not exported and report them.

- **Media names differing only in case make a completed backup unrestorable on Linux**
  - Where: `backup/restore_validation.py:271-280`; names come from `ndas/custom_codes/validators.py:728,738`.
  - Trigger: on a case-sensitive host, two attachments of one institution are uploaded as `Report.pdf` and `report.pdf`. Both land in the flat folder `<slug>/attachments/`, and `sanitize_filename` keeps the case.
  - Outcome: the export succeeds with both files, but every restore of that archive, including one from a pre-restore snapshot, is rejected with `DUPLICATE_MEMBER`. One such pair blocks the whole institution's recovery.
  - Evidence: `folded = info.filename.casefold(); if folded in seen: raise RestoreRejection(Code.DUPLICATE_MEMBER, ...)`. The exporter compares exact names only (`services.py:465`).
  - Fix: reject exact duplicates always, and case-folded ones only when the target filesystem is case-insensitive; or have the exporter detect the collision and store the second file under a distinct mapped name.

- **A media file that fails mid-copy, or a repeated media name, leaves the zip in a state validation always rejects**
  - Where: `backup/services.py:314-324` and `:465-472`.
  - Trigger: a read error partway through one media file (bad sector, dropped network mount), or two rows that refer to the same stored file.
  - Outcome: the job is `completed` with "media file(s) skipped", but the archive can never be restored. The partial member stays in the zip and is not in the manifest (`FILE_NOT_LISTED`); the repeated name is written twice (`DUPLICATE_MEMBER`).
  - Evidence: on `OSError`, `with ... zf.open(arcname, "w") as dest` still finalises the member (checked with a stdlib-only in-memory zip: the member remains in `namelist()`). For repeats, `_copy_media_file` has already written the file before `elif arcname in checksums` runs. The docstring says a skipped file "was never written to the zip". `test_duplicate_media_arcname_...` mocks the copy, so it does not see this.
  - Fix: skip an `arcname` that is already written before calling `_copy_media_file`. For a mid-copy failure, record the partial member's hash in the manifest and mark it as damaged, or copy to a temp file first and add it to the zip only when complete. Add a round-trip test (export, then `validate_restore_archive`) for both.

- **Pre-restore snapshots can only be restored as "unverified", and their recorded checksum is never compared**
  - Where: `backup/restore_validation.py:475-496`.
  - Trigger: after a bad restore, a super admin downloads the pre-restore snapshot and uploads it to undo the restore.
  - Outcome: it is rejected with "This system has no completed backup record with a checksum for backup job N", which is false. The admin must tick "Allow unverified origin", described as being for archives from a different system. With the box ticked, an altered or different file claiming that job id is accepted although `take_snapshot` stored a checksum that would expose it.
  - Evidence: `BackupJob.objects.filter(pk=job_id, job_type=BackupJobType.BACKUP, status=COMPLETED)`; snapshots are stored as `PRE_RESTORE_SNAPSHOT` with `archive_checksum` set (`restore_apply.py:590-597`).
  - Fix: use `job_type__in=(BACKUP, PRE_RESTORE_SNAPSHOT)` and add a snapshot round-trip test.

- **The job-creation mutex is released before a restore's job is committed (PostgreSQL)**
  - Where: `backup/job_lock.py:72-77`, called inside `backup/restore_apply.py:375-397`.
  - Trigger: on PostgreSQL, a restore start and a backup trigger for the same institution arrive together.
  - Outcome: `start_restore` wraps the call in its own `transaction.atomic()`, so the inner block is only a savepoint. The `finally: cache.delete(_MUTEX_KEY)` runs while the new job is still uncommitted; the second request takes the mutex, sees no active job under READ COMMITTED and creates an overlapping one. That is what AD-110 is meant to prevent. This happens even with a shared Redis cache, so it is separate from OQ-5 (per-process cache). SQLite's write lock prevents it there.
  - Evidence: `job_lock.py:42` explicitly allows this: "The caller may wrap this in a larger `transaction.atomic()` block".
  - Fix: release the mutex with `transaction.on_commit` plus release on rollback, or, on PostgreSQL, take `pg_advisory_xact_lock` inside the transaction, which also resolves OQ-5 for this lock.

- **Downloading a large backup hashes the whole archive before sending the first byte**
  - Where: `backup/views.py:679-692`.
  - Trigger: an admin downloads an archive of tens of GB (videos may be 2 GB each; the restore limit is 50 GiB).
  - Outcome: the worker is busy and silent for the whole hash. With the documented 300 s Gunicorn and Nginx timeouts (`DEPLOYMENT.md:659,737`), an archive that takes longer than that to read can never be downloaded, and each retry occupies another worker. For 50 GiB this means anything slower than about 180 MB/s.
  - Evidence: `while chunk := archive_file.read(COPY_CHUNK_SIZE): hasher.update(chunk)` completes before `FileResponse` is created.
  - Fix: keep the integrity check but run it outside the request (a detached verify step), caching the result against the file's size and mtime; the request then only compares those.
  - Cannot verify from diff: actual disk throughput and archive sizes on the deployed host.

- **Jobs that die leave partial archives and patient data on disk**
  - Where: `backup/management/commands/sweep_stale_jobs.py:110-131,154-158`; `backup/restore_import.py:698,735-737`.
  - Trigger: a backup, snapshot or date-scoped import process is killed.
  - Outcome: the sweep marks the job failed but leaves the partial `backups/<id>/<id>.zip`, potentially many GB, until someone deletes the row; `run_backup` removes it on an ordinary failure (`run_backup.py:89-92`). A killed import also leaves `import-spool-<job>/spool.sqlite3`, an unencrypted copy of patient records, until the upload is cancelled or replaced: `mark_applied` deletes only the zip.
  - Fix: after the sweep fails a backup or snapshot job, unlink `get_archive_path(job)`. For a restore job, also remove its `import-spool-*` directory. Log and ignore `OSError` in both.

## Notes

- Archive path traversal: no defect found. Member names are checked in `_unsafe_path_reason`, symlinks and unexpected members are rejected, and both media writers confine targets with `safe_join` and verify the SHA-256 before placing a file.
- Migrations 0001-0016: the chain is linear and additive, and I saw no destructive operation. Cannot verify from diff: `makemigrations --check` under Django 5.2 (the files were generated by 6.0).
- Cannot verify from diff: whether the `sweep_stale_jobs` cron entry is installed on each host. Without it, a dead job blocks its scope indefinitely.

Checked: backup/__init__.py, backup/apps.py, backup/export_stream.py, backup/forms.py, backup/job_lock.py, backup/models.py, backup/notifications.py, backup/restore_apply.py, backup/restore_audit.py, backup/restore_import.py, backup/restore_liveness.py, backup/restore_preview.py, backup/restore_validation.py, backup/services.py, backup/urls.py, backup/views.py, backup/management/__init__.py, backup/management/commands/__init__.py, backup/management/commands/run_backup.py, backup/management/commands/run_restore.py, backup/management/commands/sweep_stale_jobs.py, backup/management/commands/validate_restore_upload.py, backup/migrations/0001_initial.py, backup/migrations/0002_alter_backupjob_progress_pct.py, backup/migrations/0003_backupjob_scope_type_backupjob_scopes.py, backup/migrations/0004_alter_backupjob_scope.py, backup/migrations/0005_backupjob_archive_checksum.py, backup/migrations/0006_alter_backupjob_archive_checksum.py, backup/migrations/0007_backupjob_date_filter_end_and_more.py, backup/migrations/0008_alter_backupjob_date_filter_end_and_more.py, backup/migrations/0009_backupjob_trigger_institution.py, backup/migrations/0010_restoreupload.py, backup/migrations/0011_restoreupload_confirmed_at_and_more.py, backup/migrations/0012_restoreupload_restore_confirmed_has_snapshot.py, backup/migrations/0013_backupjob_pre_restore_snapshot_and_more.py, backup/migrations/0014_restoreupload_match_summary.py, backup/migrations/0015_backupjob_restore_result.py, backup/migrations/0016_backupjob_restore_audit.py, backup/migrations/__init__.py.
Dependencies inspected in part: ndas/custom_codes/{detached,choice,validators}.py, patients/institution/referral models, ndas/settings.py (database, cache, upload limits), backup templates (restore_preview, restore_status_partial, status), selected backup/tests, DEPLOYMENT.md and arch-spine-ndas.md (backup sections).
