# 06-backup-tests-b: findings

Static review only; no tests were run. "Not covered" means a grep of `backup/tests/` plus a read of the assigned files found no such test.

- **Backup tests overwrite and delete real backup archives, and leave files in the real media folder**
  - `backup/tests/test_services.py:153-154, 312-313, 571-572, 623-624` (and the `finally` blocks at 368-974); `backup/tests/test_delete_views.py:100-105, 120-122`; `backup/tests/test_history_views.py:105-107, 240-245`; `backup/tests/test_sweep_stale_jobs.py:33, 181`. Same pattern outside this assignment: `test_views.py:75`, `test_download_views.py:132`, `test_management.py:51`.
  - Trigger: run the `backup` suite in any checkout that has real in-app backups.
  - Path and outcome: these classes do not use `IsolatedBaseDirMixin`, so `settings.BASE_DIR` is the real project root. The test database starts empty, so test jobs get ids 1, 2, 3 and so on. `create_export` opens `backups/<id>/<id>.zip` with `mode="w"`, and teardown removes the whole directory. A developer's or admin's real `backups/1/`, `backups/2/`... are lost; their rows in the real database remain and show "unavailable".
  - Media: fixture videos and attachments go to the real `MEDIA_ROOT` and are never removed. This checkout already has `media/export-hosp-a/` (1,514 files), `manifest-hosp-a/`, `datefilter-hosp/`, `df-multi-a/`, `df-multi-c/`, `estimate-hosp/` and `zero-hosp/`, all test slugs. `backups/` here is empty; whether tests emptied it cannot be told statically.
  - Sweep: `StaleRestoreJobTest` also reads the real `restore_uploads/<id>/restore.heartbeat`, so a real live restore with the same id can fail it.
  - Evidence: `services.py:44` `return settings.BASE_DIR / "backups" / str(job.id)`; `test_delete_views.py:121-122` `for job in BackupJob.objects.all(): shutil.rmtree(get_archive_dir(job), ignore_errors=True)`. `ndas/settings.py` has no test-time override of `BASE_DIR` or `MEDIA_ROOT`.
  - Fix: add `IsolatedBaseDirMixin` first in the bases of every backup test class that touches files (it already isolates `BASE_DIR`, `MEDIA_ROOT` and `STATIC_ROOT`) and drop the manual `rmtree` teardowns. Clean the leaked `media/*-hosp*` test folders separately, after checking the slugs.

- **A backup that "completes with warnings" can be impossible to restore; the test hides it by mocking the copy**
  - `backup/tests/test_services.py:250-268`; production `backup/services.py:314-322, 459-474`; `backup/restore_validation.py:271-280, 510-515`.
  - Trigger A: two exported rows point at the same file name. Trigger B: reading a media file fails part-way (disk, network or lock error).
  - Path and outcome: in A, `_copy_media_file` has already written a second member with the same name before `create_export` calls it "skipped". Validation then rejects the archive as `DUPLICATE_MEMBER`. In B, the `OSError` is caught after `zf.open(arcname, "w")` created the member, so a partial member stays in the zip without a checksum and validation rejects the archive as `FILE_NOT_LISTED`. The job, or the pre-restore snapshot, is still marked completed, so the failure appears only when the backup is needed.
  - Evidence: `services.py:467-468` "Both remain physically in the zip (zipfile permits duplicate member names)"; `restore_validation.py:274-275` `if folded in seen: raise RestoreRejection(Code.DUPLICATE_MEMBER`. The test replaces `_copy_media_file` with `side_effect=[...]`, so no duplicate is ever written, and nothing validates the result. The "copy failed" branch has no test.
  - Fix: skip an arcname already in `checksums` before copying (one entry is enough, the file is shared). For a mid-copy error, fail the export, or copy to a temp file first and add it to the zip only when complete. Replace the mock with two rows sharing one real file, and pass the archive to `validate_restore_archive`. Add a mid-read `OSError` test.

- **System-wide restore: the preview understates what will be deleted, and no test applies a system or multi restore**
  - `backup/restore_preview.py:108-117, 216`; `backup/restore_apply.py:188-194, 868-883`; tests `backup/tests/test_restore_preview.py:193-194`, `backup/tests/test_restore_apply.py:604-619`.
  - Trigger: take a system backup, then onboard a new institution (or have patients with no institution), then preview and run a restore of that backup.
  - Path and outcome: the preview's "current count" is `_live_counts([...institutions named in the manifest])`. The apply step uses `_model_export_plan(None, system_wide=True)`, which is every patient on the system. Patients of the new institution, and patients with no institution, are deleted but never counted on the page the super admin confirms. The pre-restore snapshot does hold them.
  - Evidence: `_live_counts` runs `_model_export_plan(list(existing_institutions))` whatever the scope; `_restore_plan` runs `_model_export_plan(scope_arg, system_wide=system_wide)`.
  - Coverage: preview tests only check that `system` is not blocked. The only system-scope use in `test_restore_apply.py` is a preflight call. `export_archive` accepts `MULTI`, but no test uses it. No test runs `apply_restore` or `run_restore` for either scope.
  - Fix: for `scope_type == system`, count with `system_wide=True`, and list or block on institutions present here but absent from the archive. Add end-to-end system and multi restore tests, including an institution created after the backup, a patient without an institution, and (multi) an untouched third institution.

- **Stale-job sweep reports a committed full restore as failed and safe to re-run; the case is untested**
  - `backup/management/commands/sweep_stale_jobs.py:98-108, 136-142, 154-158, 174-182`; `backup/restore_apply.py:1144-1151`; tests `backup/tests/test_sweep_stale_jobs.py:190-202, 293-311`.
  - Trigger A: `run_restore` for a full-scope archive is killed during `restore_media`, after `apply_restore` committed. Trigger B: a date-scoped import's process is killed between the job's terminal save and `mark_applied`, or the sweep itself is killed between its claim and `mark_applied`.
  - Outcome A: `mark_committed` is called only from `restore_import.py:724`, so a full restore leaves no marker. The sweep writes a `failed` audit with zero counts, says the job "can be safely re-run", and returns the upload to `confirmed`. The data has in fact been replaced and some media may be missing. A later retry deletes anything entered since.
  - Outcome B: the job is no longer active, so the second pass picks up the `applying` upload and calls `revert_upload_to_confirmed` without checking for a committed marker. `restore_import._stop_early` says this must never happen, because "a retry would import committed patients again".
  - Evidence: `for upload in orphaned_uploads: restore_apply.revert_upload_to_confirmed(upload)`. The module docstring says "the transaction never committed, so the data is unchanged", which is false in case A. The committed-marker test covers only the first pass and writes the marker by hand.
  - Fix: call `mark_committed` right after `apply_restore` returns, and reword the message by restore type. In the second pass, close the upload with `mark_applied` when any `restore-*.committed` marker exists or its latest job is `completed`. Add a test for each case.

- **Full-scope apply: the dangling-reference check and media integrity checks are untested**
  - `backup/restore_apply.py:991, 1030-1032, 1053-1054`; `backup/tests/test_restore_apply.py:637-773, 821-940`.
  - Trigger: a change removes or narrows `connection.check_constraints(...)`, or drops the SHA-256 comparison in `_restore_one_media`.
  - Outcome: no assertion targets either. The only rollback test uses an unknown field name (`not_a_real_field`), which fails during deserialization, before the constraint check. "checksum mismatch" and "not listed" are asserted only for the separate copy in `restore_import._place_media` (`test_restore_import.py:889, 979, 1006`). Corrupt media could overwrite good files without a failing test.
  - Fix: add an apply test where a video references a patient missing from the archive, expecting `RestoreError` and unchanged rows. Add media tests with a wrong and a missing manifest checksum, asserting the warning, the unchanged target file and no leftover `.restore.tmp`.

- **`test_apply_failure_rolls_back_and_names_the_snapshot_in_error` does not test a rollback**
  - `backup/tests/test_restore_apply.py:1101-1116` (same limit at 1212-1220).
  - Trigger: any regression in the transaction inside `apply_restore`.
  - Outcome: the test replaces `apply_restore` with a mock that raises, so no row is ever deleted or loaded. `assertEqual(patient.baby_name, 'RollbackMe')` cannot fail. The snapshot-name and status assertions are valid. A real rollback is checked only by calling `apply_restore` directly (line 647), never through `run_restore`.
  - Evidence: `mock.patch('backup.restore_apply.apply_restore', side_effect=RestoreError('kaboom mid apply'))`.
  - Fix: patch `_fix_references` (which runs after the delete and load) to raise instead, and keep the assertions.

- **Delete-refusal tests never check that the archive survived**
  - `backup/tests/test_delete_views.py:208-216, 274-289, 341-359, 371-379`; production `backup/views.py`, `backup_delete`.
  - Trigger: a refactor moves `shutil.rmtree(archive_dir)` above the password, scope or snapshot-in-use check.
  - Outcome: the archive is destroyed while the request is refused, and every test still passes because each asserts only that the `BackupJob` row exists. `test_wrong_password_refused_401_nothing_deleted_and_logged` claims "nothing deleted".
  - Fix: add `self.assertTrue(get_archive_path(job).exists())` to each refusal test that created an archive.

- **The snapshot "TOCTOU" delete test cannot detect the race it describes**
  - `backup/tests/test_delete_views.py:306-339`.
  - Trigger: the in-use check is moved back to the start of `backup_delete`, which is the regression the docstring names.
  - Outcome: still passes. The pending restore is created before the DELETE request is sent, so a check anywhere in the view sees it. It is effectively `test_snapshot_in_use_refused_400` with `PENDING` instead of `RUNNING`. The "fetch" the docstring describes is only an ORM `exists()` call, not a page load.
  - Fix: attach the restore during the request, for example from a wrapper around `backup.views.get_archive_dir` (called after the early guards and before the atomic block), and assert 400 with the row and archive intact.

- **Schema fingerprint tests would pass if the fingerprint were a constant**
  - `backup/tests/test_services.py:336, 437-456`; `backup/tests/restore_helpers.py:34-36`.
  - Trigger: `_compute_schema_version` stops reflecting the applied migrations.
  - Outcome: the tests check only a length of 64 and that two calls with no change between them agree. The restore helpers build manifests by calling the same function, and mismatch tests use made-up values such as `'a' * 64`. Restore's only schema compatibility check could stop working unnoticed.
  - Fix: patch `MigrationRecorder.applied_migrations` with two different sets and assert different fingerprints, plus the same set in a different order giving the same one.

Checked: backup/tests/test_restore_apply.py, backup/tests/test_restore_preview.py, backup/tests/test_services.py, backup/tests/test_restore_audit.py, backup/tests/test_delete_views.py, backup/tests/test_history_views.py, backup/tests/test_sweep_stale_jobs.py, backup/tests/test_notifications.py, backup/tests/restore_helpers.py (all in full). Dependencies read in full or in the relevant parts: backup/services.py, restore_apply.py, restore_preview.py, restore_audit.py, restore_liveness.py, notifications.py, restore_validation.py (stages 1-5), restore_import.py (driver), views.py (scope, history, delete), management/commands/run_restore.py and sweep_stale_jobs.py. Searched only: the other backup tests, templates/backup/restore_preview.html, ndas/settings.py, DEPLOYMENT.md, arch-spine-ndas.md. AGENTS.md and CLAUDE.md were already in context before Pass 1. requirements.txt was not opened. Checks needing prior history: Cannot verify from diff (NO_VCS).
