---
title: 'Fix Normal filter, Close Referral, cPanel media delivery and false scan status'
type: bugfix
ticket: ''
created: '2026-12-24'
status: built
baseline_revision: '5ee7a5348fa517a9e68aa0554b9d7438790c8f9a'
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Four defects mislead or block clinicians: the "Normal" filter lists every patient; Close Referral posts without a CSRF token; production media depends on a web server feature the cPanel host may lack, so files can arrive empty; and every attachment is labelled virus-free without a scan.

**Approach:** Route `normal` to `dx_normal`, put the close button in a CSRF-protected form, let Django stream authorized media itself, and stop claiming scans that never ran. The user chose to keep all four in one build.

**Success signal:** Each defect has a test that fails on the old code and passes on the new.

## Boundaries & Constraints

**Always:**
- Authorize every media request with `_can_access_media` before opening a file.
- Keep `infected` attachments blocked from preview.
- Keep the Nginx `X-Accel-Redirect` path available.

**Decided by the user (2026-12-24):**
- `MEDIA_SERVE_MODE` defaults to `django`; Nginx servers opt in with `x-accel`.
- No scanner is added. Files are labelled "Not scanned", and stored `clean` values are reset by migration.
- Unscanned files can be previewed and downloaded, with a visible notice.

**Never:**
- Reorder the `new` or `discharged` legacy routes: they redirect to their own URL and would loop.
- Exempt a view from CSRF, or change who may close a referral.
- Change middleware order.
- Add ClamAV or any other scanner dependency.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| F1 | Normal filter | GET `/manager/patient/normal/` | Redirect to `dx_normal`; only that filter's patients | None |
| F2 | Other legacy filters | GET `new/`, `discharged/` | 200, no redirect | None |
| C1 | Close with token | Sender posts the rendered token, CSRF enforced | Both records CLOSED | None |
| C2 | Close without token | Same post, no token | Records unchanged | 403 |
| M1 | Full file | Django mode, authorized | 200, bytes, `Accept-Ranges: bytes` | None |
| M2 | Seek | `bytes=2-4`, `bytes=2-`, `bytes=-3` | 206, exact bytes, `Content-Range` | None |
| M3 | Bad range | Start past the end | No bytes | 416, `Content-Range: bytes */size` |
| M4 | Malformed or multiple ranges, or `If-Range` | Django mode | 200, full file | Range ignored |
| M5 | Missing file | Authorized, not on disk | No body leak | 404 |
| M6 | Other institution's file | Either mode | No bytes, no redirect header | 403 |
| S1 | Upload or replace | No scanner has run | `is_scanned=False`, `pending`, shown as "Not scanned" | None |
| S2 | View unscanned file | `pending`, file on disk | Preview and download shown with a "not scanned" notice | None |
| S3 | View infected file | `infected` | Preview and download hidden | Blocked message |

</frozen-after-approval>

## Code Map

- `patients/urls.py:16-27` -- generic `<str:filter_type>` route shadows `normal/`
- `patients/views.py:204` `patient_manager` -- `FILTER_MAP`; unknown filters fall back to all (tested behavior, keep)
- `patients/tests/test_views.py:236` -- `dx_normal` fixtures to reuse
- `templates/referral/thread_panel.html:21` -- bare `hx-post` button; follow the form in `notification_panel.html:31`
- `referral/tests/test_lifecycle.py` -- `ClosureTest`; needs `Client(enforce_csrf_checks=True)`
- `institution/views.py:1007` `protected_media_view` -- DEBUG uses `static.serve` (no Range support); production sends `X-Accel-Redirect`
- `institution/tests/test_file_storage.py:292,366` -- production tests assert the header; pin them to x-accel mode
- `ndas/settings.py:170` -- media settings; `env files/*.example`; `DEPLOYMENT.md` 1.6.1, 2.6
- `patients/models.py:1694,1914` -- `is_safe_to_view` is defined twice; the second wins and requires `clean`
- `patients/models.py:1771,1869` -- fake scan; `_schedule_virus_scan` has no other caller
- `templates/attachment/view.html:13,53,193`, `edit.html:57-71` -- scan badges and warning
- `tests/test_integration.py:213` -- asserts the fake scan; update
- `backup/restore_import.py:416`, `backup/restore_apply.py:896` -- old archives can bring back false `clean` values

## Tasks & Acceptance

**Execution:**
- [x] `patients/urls.py`, `patients/tests/test_views.py` -- move only `normal/` above the generic route, with a comment; test F1-F2
- [x] `templates/referral/thread_panel.html`, `referral/tests/test_lifecycle.py` -- wrap the button in a form with `{% csrf_token %}`; test C1-C2
- [x] `ndas/settings.py`, `institution/media_serving.py`, `institution/views.py`, `institution/tests/test_file_storage.py` -- add `MEDIA_SERVE_MODE` (`django` or `x-accel`) and a chunked single-range file response; test M1-M6
- [x] `patients/models.py`, `patients/migrations/0012_*`, attachment templates, tests and `ndas/custom_codes/choice.py` -- remove the fake scan and the second `is_safe_to_view`, relabel `pending` "Not Scanned", reset stored false `clean` rows; test S1-S3 and the migration
- [x] `backup/restore_import.py`, `backup/restore_apply.py`, tests -- reset scan fields on restored attachments
- [x] `env files/*.example`, `DEPLOYMENT.md` -- document the media mode and the scan status

**Acceptance Criteria:**
- WHEN a sender opens an open thread, the system shall render the close button inside a form holding a CSRF token
- WHEN the migration runs, the system shall leave no attachment marked `clean` without a scan
- WHEN `MEDIA_SERVE_MODE` holds an unknown value, the system shall refuse to start with a clear error

## Implementation Notes

## Plan Change Log

## Review Triage Log

| # | Finding | Verdict | Route | Evidence |
|---|---------|---------|-------|----------|
| 1 | Migration 0012 makes earlier backup archives unrestorable; `DEPLOYMENT.md` 1.6.2 says the opposite | medium | patch (docs) | `_check_schema` compares a hash of all applied migrations, so an archive made before 0012 is refused. Every migration does this, and the migration itself was the user's decision; the wrong sentence and the missing warning are the defect. |
| 2 | Edit page links to an infected file through `ClearableFileInput` | medium | defer | Real: the widget renders the file URL without a scan check. It predates this change, and no code sets `infected`. |
| 3 | The inline PDF preview is blocked by `CSP_FRAME_SRC 'none'` and `X_FRAME_OPTIONS DENY` | medium | defer | Real, from reading the settings; both predate this change. Open in New Tab and Download are plain links and are unaffected. The fix relaxes a security policy, so it needs the user's decision. |
| 4 | In `django` mode a sync Gunicorn worker is killed at `--timeout`, cutting long transfers; docs say it "works", and the step comes after the restart | medium | patch (docs) | `DEPLOYMENT.md` 2.5 sets 300 s; the PostgreSQL example sets no timeout. The setting is step 10, after restart in step 7. |
| 5 | `django` mode sends no `Last-Modified` or `ETag`, so files are downloaded again each time | low | defer | Real, but not a production regression: cPanel relied on `X-Accel-Redirect` before, and Nginx keeps its own validators in `x-accel` mode. Ordinary validators make browsers send `If-Range`, which M4 answers with the whole file. |

## Design Notes

Streaming through Django holds a Passenger worker for the length of each transfer. Range support is required because some browsers, notably Safari, will not play video without it.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py makemigrations --check --dry-run` -- expected: no changes
- `venv/Scripts/python.exe manage.py test patients referral institution tests --noinput` -- expected: pass, apart from recorded baseline failures
- `venv/Scripts/python.exe manage.py test backup.tests.test_restore_import backup.tests.test_restore_apply --noinput` -- expected: pass

**Manual checks (if no CLI):**
- On the cPanel host, play and seek a known video while logged in; confirm the bytes arrive
