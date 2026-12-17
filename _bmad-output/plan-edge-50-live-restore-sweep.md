---
title: 'EDGE-50: stale-job sweep must not fail a live restore'
type: bugfix
ticket: ''
created: '2026-12-17'
status: done
baseline_revision: 'bdaa40fc071894f99cd6cf4bcd04c0aeef521b21'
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

**Problem:** `sweep_stale_jobs` judges a restore by `updated_at` alone. A live restore with a long silent stage is marked failed, its lock freed and its upload sent back to `confirmed`; a retry can then re-import patients the first run already committed.

**Approach:** A heartbeat file the running restore touches, which the sweep honours; and a committed marker, after which the sweep closes the upload (`applied`) instead of reverting it.

**Success signal:** a stale-looking job with a fresh heartbeat stays `running`; a stale job with committed patients ends `failed` with its upload `applied`, never `confirmed`.

</frozen-after-approval>

## Implementation Notes

- New `backup/restore_liveness.py`: `Heartbeat` context manager (daemon thread, 60 s, file in the upload dir), `mark_committed`/`has_committed`, `heartbeat_is_fresh`. No migration, no DB write, so it works while SQLite holds a long write lock.
- `run_restore.py` wraps the import/apply in `Heartbeat`; `restore_import._import_all` writes the marker after the first committed patient.
- `sweep_stale_jobs.py` skips a job (and an orphaned upload) with a fresh heartbeat, and for a committed restore appends an explanation to the job message and calls `mark_applied`.
- Not covered: a non-date-scoped full restore that commits and dies before its terminal save is still reverted to `confirmed` (pre-existing; a full restore replaces data, so a retry does not duplicate).
- Tests: `LiveRestoreSweepTest` in `backup/tests/test_sweep_stale_jobs.py`.

## Verification

- `venv/Scripts/python.exe manage.py test backup.tests.test_sweep_stale_jobs backup.tests.test_restore_command backup.tests.test_restore_import backup.tests.test_management --noinput` -- OK
- `backup.tests.test_restore_apply backup.tests.test_restore_views` -- 148 tests OK
