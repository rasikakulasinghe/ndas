---
title: 'ADV-33: build Excel exports outside the request'
type: feature
ticket: ''
created: '2026-12-17'
status: done
baseline_revision: '6109573'
route: full
route_source: auto
risk: medium
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The report-builder export (`reports/views.py`) and the superadmin per-institution / network exports (`institution/views.py`) build the workbook inside the request and can hit the worker timeout.

**Approach:** The view records the request and starts `manage.py run_report_export <job_id>` detached (the `backup` pattern); the user lands on a polling status page and downloads when done.

**Success signal:** POSTing an export returns a redirect at once; the status page turns to "ready" and the download serves the workbook, to its owner only.

</frozen-after-approval>

## Implementation Notes

- `reports/utils/export_jobs.py`: job state as JSON files under `PRIVATE_REPORTS_ROOT/jobs` (request spec + status), no migration; `launch()` mirrors backup's detached launch; a job untouched for 60 min reads as failed. `purge_report_files` (ADV-32) clears them.
- `reports/management/commands/run_report_export.py`: reads the spec, runs the right generator, writes terminal status; failures give a generic message only.
- Views `export_status` (page and `?json=1` poll; caches the `report_owner_*` key when done) and `export_download` (needs user, session, cache key; superadmin kinds need SUPERADMIN; path checked under the reports root). Superadmin jobs are served under `/institution/superadmin/reports/export/...` because `/reports/` bounces a superadmin without an active institution.
- Builder files still land in `temp/`, so history/delete keep working.
- Tests: `reports/tests/export_helpers.py` runs the command inline; new `ExportJobTest`; existing builder/superadmin/security tests follow POST -> status -> download.
- Not done: no per-user cap on concurrent exports (rate limits only).

## Verification

- `venv/Scripts/python.exe manage.py test reports institution.tests.test_superadmin_reports --noinput` -- 57 tests OK
