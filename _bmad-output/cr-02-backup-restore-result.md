---
title: "CR-02 Backup and restore"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "a191d0039f092472262dc21a3100fe87e344d463"
---

# CR-02 Backup and restore: result

All 20 findings are fixed. There is no new migration, so existing archives stay restorable.

## Decisions by the user

| ID | Decision |
|---|---|
| F-001 | Super admins only. Institution admins still see shared backups in the history |
| F-002 | Block saving during a full restore, and stop the restore if data changed |
| F-003 | Name the extra institutions and require a separate confirmation |
| F-011 | Detect likely duplicates and list them for review. Do not import them |
| F-024 | Hide snapshot rows (recommended option; the user was told, not asked) |

## Verification & AC Proof

Test modules are in `backup/tests/`. "Safety" is `test_restore_safety.py`.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-001 | `backup/views.py` `_own_archive`, `manager.html` | Safety `test_hospital_admin_sees_a_shared_backup_but_cannot_download_or_delete_it`, `test_super_admin_keeps_both_actions` | pass |
| F-002 | `backup/middleware.py`; `backup/restore_apply.py` `scope_fingerprint`, `_block_writers` | Safety `WriteGuardTest`, `WorkEnteredDuringRestoreTest`; live run | pass; live saves got 503 during the restore and 200 before and after |
| F-003 | `backup/restore_preview.py` `_institutions_not_in_archive`, `confirm_upload`; `restore_preview.html` | Safety `ExtraInstitutionsTest` | pass |
| F-011 | `backup/restore_validation.py` `_person_key`, `_existing_people` | `test_restore_validation.py` `DateScopeMatchTest` | pass |
| F-024 | `backup/views.py` `_recent_jobs_for` | `test_views.py` `test_pre_restore_snapshot_job_is_hidden_from_an_institution_admin` | pass |
| F-030 | `IsolatedBaseDirMixin` in 10 test modules | full `backup` suite, then `ls backups` | pass; folder still empty |
| F-031 | `backup/restore_apply.py` `execute_restore`, `close_or_return_upload`, `committed_note`; `sweep_stale_jobs.py` | Safety `CommittedRestoreTest` | pass |
| F-032 | `backup/services.py` `_copy_media_file`, `_drop_member`, `create_export` | `test_services.py` `test_file_shared_by_two_records_is_archived_once_and_stays_restorable`, `test_media_file_that_fails_while_being_read_leaves_no_partial_member` | pass |
| F-033 | `backup/services.py` `_consistent_read` | `test_services.py` `test_database_pass_runs_in_one_transaction_and_writes_nothing` | pass on SQLite; PostgreSQL statement NOT VERIFIED |
| F-034 | `backup/restore_validation.py` `_media_folder_ignores_case` | `test_restore_validation.py` `HardenedPathTest` | pass; Linux result simulated |
| F-035 | `backup/restore_validation.py` `_match_patients_against_target` | `test_restore_validation.py` `test_identifier_held_by_a_patient_in_another_institution_is_imported_and_flagged` | pass |
| F-077 | `create.html` | Safety `test_date_error_names_the_field_and_not_the_form` | pass |
| F-078 | `restore_status_partial.html` | Safety `test_restore_cut_off_after_its_commit_is_not_shown_as_finished` | pass |
| F-079 | `restore_preview.html` | Safety `test_date_scoped_preview_does_not_say_replaced` | pass |
| F-080 | `backup/restore_validation.py` `_check_origin` | Safety `test_snapshot_is_verified_and_brings_back_links_and_move_history` | pass |
| F-081 | `backup/job_lock.py` `serialize_job_changes` | Safety `JobLockTest` | pass with a mocked cursor; on PostgreSQL NOT VERIFIED |
| F-082 | `sweep_stale_jobs.py` `_remove_leftovers` | Safety `test_sweep_removes_the_import_spool`, `test_sweep_removes_a_partial_archive_but_not_the_log` | pass |
| F-083 | `backup/restore_apply.py` `_advance_sequences`, `_dangling_bookmarks` | `test_restore_apply.py` `AdvanceSequencesTest`; Safety `test_bookmarks_left_without_a_record_are_reported` | pass with a mocked cursor; on PostgreSQL NOT VERIFIED |
| F-084 | `backup/restore_apply.py` `_fix_references`, `_reapply_links` | Safety `SnapshotRoundTripTest` | pass |
| F-190 | `restore_status_partial.html` | Safety `test_date_filter_without_the_applied_flag_is_not_called_a_full_export` | pass |

Live run: a separate copy of the app, its own SQLite database, a real server and real background commands, 3,000 patients. Backup, upload, validation (`verified`), confirmation and full restore all finished, and an edit made after the backup was reverted.

## Review

Level `low`, two passes inline by the builder. No separate reviewer.

Fixed during review:

- The PostgreSQL table lock did not include many-to-many tables.
- An institution admin's settings page was blocked by another institution's restore.
- The "Restore in progress" page was empty (wrong template block). A test found it.

## Known limits

- NOT VERIFIED on PostgreSQL: `psycopg` is not installed. Do a test restore on a copy before the first restore on a PostgreSQL server.
- On SQLite, saves wait while a backup reads the database (not while it copies media). They fail only after 120 seconds.
- A process killed in the instant between the database commit and the marker file is still reported as not applied.
- Referral links cleared by restores before this change were not recorded and cannot be brought back.
