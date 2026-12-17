---
title: 'ADV-32: purge generated report files'
type: chore
ticket: ''
created: '2026-12-17'
status: done
baseline_revision: 'bdaa40fc071894f99cd6cf4bcd04c0aeef521b21'
route: oneshot
route_source: auto
risk: low
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Files generated under `PRIVATE_REPORTS_ROOT` (patient data) are never deleted; the only cleanup, `reports/tasks.py::cleanup_old_reports`, is unwired (no Celery).

**Approach:** A cron-run management command deletes files older than a retention setting.

**Success signal:** `manage.py purge_report_files` removes files older than `REPORT_FILE_RETENTION_HOURS` from every subfolder and keeps newer ones.

</frozen-after-approval>

## Implementation Notes

Oneshot: new command `reports/management/commands/purge_report_files.py` (`--hours`, `--dry-run`, symlinks skipped), setting `REPORT_FILE_RETENTION_HOURS = 24`, cron line in `DEPLOYMENT.md`, tests in `reports/tests/test_purge_report_files.py`. Expired downloads already return 404. `reports/tasks.py` left untouched (dead code, out of scope).

## Verification

- `venv/Scripts/python.exe manage.py test reports --noinput` -- 29 tests OK
