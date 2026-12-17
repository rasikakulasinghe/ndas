---
title: 'ADV-23: extract video metadata outside the request'
type: refactor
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

**Problem:** `Video.save()` ran moviepy/ffprobe synchronously (up to 30 s) inside the upload request.

**Approach:** `save()` no longer extracts; `video_add` starts `manage.py extract_video_metadata <id>` detached after the upload commits.

**Success signal:** saving a video never calls the extractors; after the command runs, the video has its duration and resolution.

</frozen-after-approval>

## Implementation Notes

- `Video.save()`: extraction block and its helpers (`_get_video_file_path`, temp-file copy, estimation fallbacks) removed; file size is still set there.
- New `video/management/commands/extract_video_metadata.py` (extraction, then the existing estimate fallback; only fills empty fields) and `video/metadata_jobs.py` (`schedule` = `transaction.on_commit` + best-effort detached launch; a failed launch is logged, never breaks the upload).
- New shared `ndas/custom_codes/detached.py::launch_manage_command`; `reports/utils/export_jobs.py` (ADV-33) now uses it. `backup/views.py` keeps its own copy (tests patch it).
- Until the command finishes a new video shows no duration. Videos saved elsewhere (admin) are not scheduled; `fix_video_durations` backfills them.
- Not tested: the `video_add` view wiring (upload tests are skipped project-wide for MIME reasons).
- Tests: `video/tests/test_metadata_jobs.py`.

## Verification

- `venv/Scripts/python.exe manage.py test video reports.tests.test_report_flow --noinput`
