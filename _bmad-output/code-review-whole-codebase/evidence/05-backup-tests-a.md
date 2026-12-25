# 05-backup-tests-a: backup tests and templates

- **Backup tests write to and delete the checkout's real `backups/<id>/` directories**
  - Where: `backup/tests/test_views.py:70-75` (same teardown at 237-239, 331-333, 386-388), `backup/tests/test_download_views.py:100-105,130-132`, `backup/tests/test_management.py:49-51,84-90,276-279`. Lateral siblings with the same pattern: `test_history_views.py:107`, `test_delete_views.py:122`, `test_services.py:154` and others.
  - Trigger: run `manage.py test backup` (or just one of these modules) in a checkout that holds real in-app backups. The test database is separate, but the archive path is not, and test job ids restart from low numbers.
  - Outcome: the tests overwrite `backups/N/N.zip`, then `rmtree` the whole `backups/N/`, for each low N they use. Real archives and pre-restore snapshots with those ids are destroyed with no warning (`ignore_errors=True`).
  - Evidence: `backup/services.py:42-44` `return settings.BASE_DIR / "backups" / str(job.id)`; teardown `for job in BackupJob.objects.all(): shutil.rmtree(get_archive_dir(job), ignore_errors=True)`. None of these classes uses `IsolatedBaseDirMixin` (`restore_helpers.py:113-128`), which exists for this and is used by the restore tests.
  - Fix: add `IsolatedBaseDirMixin` to every backup test base class that creates jobs, drop the manual `rmtree` teardowns, and correct the `test_services.py` fixtures the same way.

- **Date-scoped matching treats patient identifiers as globally unique; the tests lock in the wrong rule**
  - Where: `backup/tests/test_restore_validation.py:794-823` (`test_identifier_held_by_a_patient_in_another_institution_is_a_skip`, `test_matches_across_institutions_are_still_ambiguous_together`); code `backup/restore_validation.py:678-720`; user text `backup/templates/backup/restore_preview.html:87-92`.
  - Trigger: hospital A's date-scoped archive holds patient BHT `123`, who is missing here; hospital B has a different patient with BHT `123`.
  - Outcome: A's patient is put in the skip-set ("Already exists on this system") or excluded as ambiguous, so the restore reports success without restoring that patient.
  - Evidence: the matcher docstring says "The five identifiers are globally unique" and queries `Patient.objects.all_institutions().filter(**{f'{field}__in': chunk})`. The live schema is `UniqueConstraint(fields=["institution", f], ...)` (`patients/models.py:420-428`, migration `0011_per_institution_identifier_uniqueness`). The full restore was updated (`restore_apply.py:738` "Identifiers are unique per institution, not globally"); this path was not. The architecture spine states the per-institution rule too.
  - Fix: match only against patients of the resolved `target`; if a cross-institution hit is worth showing (for example a patient moved since the backup), surface it as a separate warning/decision rather than a silent skip. Rewrite the two tests and the preview sentence.

- **A date-range error on the backup form renders the entire form inside the error alert**
  - Where: `backup/templates/backup/create.html:35`.
  - Trigger: any submitter posts an end date before the start date, or an unparsable date.
  - Outcome:
    - An institutional admin is shown the super-admin-only scope radios and the name of every active institution, because the whole `BackupScopeForm` is printed.
    - Every input and id is duplicated inside the same `<form>`. For a super admin, unticking an institution in the lower list does not remove it, since the alert's still-ticked copy is also submitted: the backup then covers an institution the user deselected. Dates corrected in the upper copy are ignored, because the lower field is the last value.
  - Evidence: `<strong>{{ scope_form|default:field }}</strong> -- `. `default` returns its argument only for a falsy value, and a form instance is always truthy, so the form itself is rendered.
  - Test gap: `test_views.py:735-756` only checks that the message and dates appear, which the duplicate copy also satisfies. `test_views.py:130-136` checks the hidden radios on GET only.
  - Fix: print the field name/label (`{{ field }}`) or drop the prefix. Add assertions on the invalid POST that a non-superadmin sees no `name="mode"`/`name="institutions"` and that `name="start_date"` occurs once.

- **Any institutional admin can download (and delete) system-wide and multi-institution archives; the boundary is untested** [Spec conflict: AD-102]
  - Where: `backup/tests/test_download_views.py:168-246` and 266-274 (only the refused multi case); code `backup/views.py:241-245,636-638` and, for delete, `743-747`.
  - Trigger: a super admin runs a system-wide backup; an ADMIN of one hospital opens Backup History and clicks Download.
  - Outcome: that admin receives every hospital's patient records and media, or, with their own password, deletes the shared archive.
  - Evidence: `| Q(scope_type=BackupJobScopeType.SYSTEM)` in both querysets, and `get_object_or_404(_history_jobs_for(institution, is_superadmin), pk=pk, status=COMPLETED)`. No download or delete test covers a permitted `SYSTEM` job or a `MULTI` job that includes the admin's own institution. `test_history_views.py:159` asserts the listing as intended, but AD-102 exists to prevent "one hospital reading another's patients".
  - Fix: restrict download and delete of system jobs, and of multi jobs covering any other institution, to super admins (the row may stay visible without actions). Add tests for those cases on both endpoints.

- **"Your data is unchanged" is shown after a full restore that had already committed**
  - Where: `backup/templates/backup/restore_status_partial.html:83,94`; related test `backup/tests/test_restore_views.py:998-1007`.
  - Trigger: `run_restore` is killed after the full-scope transaction commits (for example while copying media), and the stale-job sweep later handles the job.
  - Outcome: the upload returns to `confirmed` and the page says "no data has been changed" and "Your data is unchanged", although all data in scope was replaced. The admin may keep working, then start the restore again and overwrite that newer work (recoverable only from the second pre-restore snapshot).
  - Evidence: `restore_liveness.mark_committed` is called only from `restore_import.py:724`; `restore_apply.execute_restore` commits in `apply_restore`, then runs `restore_media`, with no marker. `sweep_stale_jobs.py:154-158` calls `revert_upload_to_confirmed` when `has_committed` is false. The view test only uses a hand-written rolled-back message.
  - Fix: write the committed marker right after the full-scope transaction commits, so the sweep closes the upload, and adjust the sweep message for full scope. Add a sweep test for a full restore killed after commit. Until then the template must not claim unchanged data for a stalled job.

- **An import closed by the sweep is displayed as a finished restore**
  - Where: `backup/templates/backup/restore_status_partial.html:149-186`.
  - Trigger: a date-scoped import commits some patients, its process dies, and the sweep marks the job `failed` and the upload `applied`.
  - Outcome: the page shows a green "Applied" badge, a 100% bar, "Restore applied with warnings" and "The archive was restored by restore job N", although only part was imported. The stall message appears only as small text below.
  - Evidence: the `applied` branch never checks `restore_job.status`. `restore_result` is null in this case (only the command's success path writes it), so `{% if restore_job.restore_result.mode == 'date_scoped' %}` falls through to the full-scope wording. `test_sweep_stale_jobs.py:293-304` checks statuses only, and `StatusPageTest` never renders `applied` with a failed job.
  - Fix: add a branch for `restore_job.status == 'failed'` under `applied` with "Restore stopped partway" wording, plus a render test.

- **Retry advice duplicates patients that have no identifiers**
  - Where: `backup/templates/backup/restore_status_partial.html:163,168` and `restore_preview.html:162-163`; tests `backup/tests/test_restore_import.py:625-643`, `test_restore_validation.py:676-682`.
  - Trigger: a date-scoped import commits a patient with none of BHT/NNC/PTC/PC/PIN (all five are nullable) while another patient fails; the admin follows the page and uploads the archive again.
  - Outcome: the identifier-less patient is imported a second time, with duplicate assessments, videos and problems.
  - Evidence: the page promises "the imported patients will then be skipped", but the matcher puts a patient with no matched field in the import list ("including a patient with none of the five fields set -> import"). The re-upload test uses only patients with a BHT.
  - Fix: detect likely duplicates for identifier-less patients (for example on name, mother, birth time and institution) and exclude or flag them. At minimum, warn in both templates. Add a re-upload test with an identifier-less patient.

- **The date-scoped preview tells the admin that existing data will be "Replaced"**
  - Where: `backup/templates/backup/restore_preview.html:167-195,237-240`.
  - Trigger: open the preview of a confirmable date-scoped archive.
  - Outcome: the page contradicts itself. The match section says "Existing patients are never changed", while the per-model table marks ten models "Replaced" and the required acknowledgement says they "would be replaced by the archive's contents". The admin has to acknowledge something the import will not do.
  - Evidence: `row.restored` comes from `action_for(key)` (`restore_preview.py:98-99`), which ignores the date filter; `restore_import` only inserts. The only assertion on this label (`test_restore_preview.py:749`) is for a full-scope archive.
  - Fix: when `preview.date_scope_match` is set, show "New patients added" and a matching acknowledgement. Changing the template alone keeps existing digests valid, since `actions` is part of the digest. Add a date-scoped render assertion.

- **The status page calls a date-scoped archive a "full export" when only a bound is set**
  - Where: `backup/templates/backup/restore_status_partial.html:213-219`.
  - Trigger: an archive whose manifest has `applied: false` but a `start` or `end` value. The validator accepts it and deliberately treats it as date-scoped. NDAS's own exporter should not produce this, so it affects foreign or edited archives.
  - Outcome: the status page says "None (full export)" while the preview shows the range and a "Date-scoped" badge for the same upload.
  - Evidence: the template tests raw `summary.date_filter.applied`; `_is_date_scoped` (`restore_validation.py:551-558`) and `build_preview` (`restore_preview.py:187-192`) both also count the bounds. `test_restore_validation.py:898-907` covers the engine, not the page.
  - Fix: pass the normalised date filter from `_restore_status_context`, or test `applied or start or end` in the template.

- **The status fragment shows super-admin-only snapshot jobs to institutional admins, and a test asserts it**
  - Where: `backup/tests/test_views.py:1004-1009`; code `backup/views.py:205`.
  - Trigger: a super admin restores hospital A; hospital A's ADMIN opens the backup page.
  - Outcome: the "Recent Backup Jobs" card lists the pre-restore snapshot, which the history page hides from the same user. Only the row and its message are exposed; downloading it is still refused.
  - Evidence: `_recent_jobs_for` returns `BackupJob.objects.filter(scope=institution)` with no `job_type` filter, while `_history_jobs_for` documents that a snapshot row is "never shown -- AD-14: super-admin-only". The test fetches the fragment as `self.admin`, an institutional ADMIN.
  - Fix: exclude `PRE_RESTORE_SNAPSHOT` for non-superadmins, move the label test to a super admin, and add a negative test. If the visibility is wanted, correct the `_history_jobs_for` comment instead.

- **The restore-start rate limit has no test**
  - Where: `backup/tests/test_restore_views.py:685-751`.
  - Trigger: the 5/m limit on `restore_start` (`backup/views.py:1294`), the endpoint that launches the destructive job, is removed or loosened.
  - Outcome: the suite still passes. Upload, status page, fragment, preview, confirm and cancel each have a live 429 test; start does not.
  - Evidence: no `429` assertion in `backup/tests` targets `backup:restore-start`.
  - Fix: add a sixth-POST test using an upload that is not `confirmed`, so each request is refused but still counted.

Checked: backup/tests/test_restore_import.py, backup/tests/test_views.py, backup/tests/test_restore_views.py, backup/tests/test_restore_validation.py, backup/tests/test_restore_command.py, backup/tests/test_download_views.py, backup/tests/test_management.py, backup/tests/test_job_lock.py, backup/tests/__init__.py (empty), backup/templates/backup/create.html, manager.html, restore.html, restore_authenticity_alert.html, restore_preview.html, restore_status.html, restore_status_partial.html, status.html. Dependencies read in full: backup/views.py, urls.py, forms.py, job_lock.py, restore_import.py, restore_validation.py, restore_liveness.py, run_backup / run_restore / validate_restore_upload commands, tests/restore_helpers.py. Read in part: backup/models.py, restore_preview.py, restore_apply.py, services.py, sweep_stale_jobs.py, patients/models.py, and the history, delete, sweep, preview and apply tests. Rule files: AGENTS.md, CLAUDE.md and most of the architecture spine; DEPLOYMENT.md and .bmad-loop/policy.toml only by excerpt; requirements.txt only its first 60 lines. Findings come from reading code; no test was run and no page rendered.
