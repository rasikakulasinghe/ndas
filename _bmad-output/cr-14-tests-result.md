---
title: "CR-14 Tests"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "a2886e698e0cac2e4d8f24a74cb0bb2dad1b0a57"
---

# CR-14 Tests: result

All 5 items are done (F-185 was already in `0d02098`). Only tests and documents changed, no application code. The new tests found no fault in the application.

## Verification & AC Proof

"Fault" is a deliberate error in a throwaway copy of the code. The named tests must fail there.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-185 | Commit `0d02098` | `patients/tests/test_models.py` | pass |
| F-186 reference check | `backup/tests/test_restore_apply.py` | `test_record_of_a_missing_patient_rolls_everything_back` | pass; fails without the check |
| F-186 media checksums | same file | `test_media_that_fails_its_checksum_never_replaces_the_file` | pass; fails without the comparison |
| F-186 real rollback | same file | `test_apply_failure_rolls_back_and_names_the_snapshot_in_error` now fails after the load, not instead of it | pass; fails without the transaction |
| F-186 system and multi restore | same file, `WiderScopeRestoreTest` | Three full runs of `run_restore` | pass; two scope faults found |
| F-186 start limit | `backup/tests/test_restore_views.py` | `test_sixth_start_post_is_rejected` | pass; fails without the limit |
| F-187 refused deletes | `backup/tests/test_delete_views.py` | `assert_kept` checks the row and the archive; the race test attaches the restore during the request | pass; fails if the archive goes first or the check comes early |
| F-187 schema version | `backup/tests/test_services.py` | `test_schema_version_follows_the_applied_migrations` | pass; fails with a constant |
| F-188 | The files named in the report, and `test_feature_flag.py`, `test_isolation.py`, `test_institution_add.py`, `test_pdf_branding.py`, `test_superadmin_reports.py` (`institution`), `test_thread.py` (`referral`), `test_remaining_findings.py` (`ndas`) | Exact status codes, rows, PDF headers and query counts; migration 0002 is really run; two dead `suite()` functions removed; temporary folders | pass; faults in login limit, dashboard queries, migration, onboarding rollback, PDF header and referral dates found |
| F-188 real data | `institution/tests/test_patient_move.py` | Two older upload tests started a real `extract_video_metadata` process, which used the normal database and wrote to `private_reports/jobs/`. The start is now replaced | Full suite with every start of a background command blocked and recorded: none |
| F-189 between institutions | `institution/tests/test_cross_institution_404.py`, `referral/tests/test_thread.py` | 30 pages, 21 posts and 2 deletes by another institution; the owner sends the same requests and they work | pass; 5 views without their scope found |
| F-189 uploads | `video/tests/test_video_fixes.py` | Accepted upload, refused replacement. Wrong type, size, duplicate and replacement were already tested (CR-08) | pass |

Full suite after the last edit: 2,078 Django tests and 28 script tests pass (2 skipped, Linux only). `makemigrations --check` finds nothing. No test left a file in `media/` or `private_reports/`.

The tests ran in a separate environment made from `requirements-dev.txt` (Python 3.13), because the `venv` of the project held only `pip` (created 2026-12-30 19:12).

## Review

Level `low`, inline by the builder. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them. One defect found and fixed: two new `__init__.py` files in `scripts/` hid the top-level `tests` package in a plain `manage.py test`. They are removed.

## Rulings

- The script tests stay outside `manage.py test`, and `AGENTS.md` gives their command - as a package they hide `tests` - if wrong, rename the folder first.
- The delete endpoints of assessments and attachments are not repeated in the new test - `patients/tests/test_delete_gates.py` has them - none.

## Known limits

- Old test files are still in the real `media/` folder (for example `export-hosp-a/`, `manifest-hosp-a/`, `zero-hosp/`). They come from runs before CR-02. Check them before you delete them.
