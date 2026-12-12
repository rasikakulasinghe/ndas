---
title: 'ADV-01/ADV-02: deny-by-default media access and private report storage'
type: bugfix
ticket: ''
created: '2026-12-12'
status: built
baseline_revision: '8b622c45aa6af78108b7e464a7d29eca9fc37867'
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

**Problem:** `/media/` checks the institution only when the second path segment is `videos`, `attachments` or `logo`, so `x/../other-slug/videos/f.mp4` skips the check (ADV-01). Everything else under `MEDIA_ROOT`, including generated patient PDFs and Excel exports and the `pending/` uploads, is served to any logged-in user who has the path (ADV-02).

**Approach:** Make `protected_media_view` deny by default, serving only paths it can positively authorize. Write generated reports outside `MEDIA_ROOT`, where only the existing download views can reach them.

**Success signal:** a clinician gets 403 for every traversal variant, generated-report path and out-of-scope pending file, while own-institution media, shared images and all report downloads work as before.

## Boundaries & Constraints

**Always:**
- Authorize before either serving branch (DEBUG bytes, production `X-Accel-Redirect`).
- Check the institution partition before the shared-folder list, so an institution whose slug equals a shared folder name stays protected.
- Keep the slug rule for `{slug}/videos|attachments|logo/`: own institution, or `SUPERADMIN` user type.
- Shared with every logged-in user: `profile_pictures/`, `developer_logos/`, `tutorials/`, `institution_logos/` (old logo location) and `reports/logos/`.
- Keep the `report_owner_{file_id}_{session_key}` check and the 24-hour expiry.

**Never:**
- Do not move media or change access when a patient moves institution (T19).
- Do not add a purge or in-memory PDFs (ADV-32), and do not fix export contents (T8, T9).
- Do not delete existing files under `media/`; document the cleanup instead.
- Do not change middleware, or how Nginx and Django share media serving.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| M1 | Own file | Clinician A, `hospital-a/videos/f.mp4` | Served | 404 if missing (DEBUG) |
| M2 | Other institution | Clinician A, `hospital-b/videos/f.mp4` | 403 | Superadmin is served |
| M3 | Traversal | Any user; `x/../hospital-b/videos/f.mp4`, also `\` separators, `.` or empty segments | 403 | None |
| M4 | Near-miss folder | Clinician A, `hospital-b/videos./f.mp4` (Windows opens it as `videos`) | 403 | None |
| M5 | Generated report | Any user, superadmin included; `reports/temp/x.pdf`, `exports/network/x.xlsx` | 403 | None |
| M6 | Shared image | Any logged-in user, `profile_pictures/2025/08/p.jpg` | Served | None |
| M7 | Pending or legacy file, in scope | `pending/videos/f.mp4` or `videos/2025/f.mp4`; a Video or Attachment row holds that exact name and its patient is in the user's institution, or the user is a superadmin or has no institution | Served | None |
| M8 | Pending or legacy file, out of scope | Same, but no row, or the patient is in another or no institution and the user has one | 403 | None |
| M9 | Report generated and downloaded | `report_builder`, then `reports:download` in the same session | 200; file is under `PRIVATE_REPORTS_ROOT`, not `MEDIA_ROOT` | Other session: 403 |

</frozen-after-approval>

## Code Map

- `institution/views.py:901` -- `protected_media_view`; `_inst` falls back to `request.user.institution` because the middleware exempts `/media/`. Keep that, so do not call `institution_scope(request)` here (it raises `PermissionDenied`).
- `ndas/custom_codes/validators.py:707-745` -- upload paths; slug is `pending` when the patient has no institution. Read only.
- `video/models.py:66` `Video.video_file`, `patients/models.py:1544` `Attachment.attachment` -- names to match; both reach the institution through `patient__institution`.
- `reports/utils/pdf_generator.py:188` `get_temp_path`; `reports/utils/excel_generator.py:750, 969, 1085`; `reports/views.py:222, 491`; `reports/tasks.py:189` (dead code, keep in step) -- every reports/exports path under `MEDIA_ROOT`.
- `institution/views.py:426-450` -- superadmin export streams the returned path; needs no change.
- `backup/restore_validation.py:132` -- precedent: private storage at `BASE_DIR / 'restore_uploads'`, gitignored.
- `institution/tests/test_file_storage.py` -- existing view tests and request helpers; must pass unchanged.
- `reports/tests/test_security.py:192` -- writes into the old temp folder; must use the new one.

## Tasks & Acceptance

**Execution:**
- [x] `ndas/settings.py`, `.gitignore` -- add `PRIVATE_REPORTS_ROOT = BASE_DIR / 'private_reports'` and ignore `private_reports/` -- storage no URL maps to.
- [x] `reports/utils/storage.py` (new) -- `get_reports_dir(*parts)` creates and returns a folder under `PRIVATE_REPORTS_ROOT` as a string -- one definition instead of six.
- [x] `reports/utils/pdf_generator.py`, `reports/utils/excel_generator.py`, `reports/views.py`, `reports/tasks.py` -- use it with `'temp'`, `'institution'`, `'network'`; drop unused imports.
- [x] `institution/views.py` -- extract `_can_access_media(user, institution, path)` and call it before serving; update the docstring.
- [x] `institution/tests/test_file_storage.py` -- cover M3-M8; run M3 and M5 with DEBUG on and off, and send M3 through the test client with `%2e%2e` as well.
- [x] `reports/tests/test_security.py` -- use the new folder; add M9 with both roots set to temporary folders.
- [x] `DEPLOYMENT.md` -- say where reports are stored, and that `media/reports/temp` and `media/exports` left by older versions hold patient data and should be deleted after upgrading.
- [x] `CODE_REVIEW_FINDINGS.md` -- strike the ADV-01 and ADV-02 headings.

**Acceptance Criteria:**
- WHEN any PDF or Excel generator runs without an explicit output path, the system shall create no file under `MEDIA_ROOT`.
- WHEN `/media/` is requested without login, the system shall redirect to login.
- IF a path matches no partition, shared folder or in-scope record, THEN the system shall return 403 without reading the file.

## Implementation Notes

## Plan Change Log

## Review Triage Log

| Lens | Location | Finding | Verdict | Route | Evidence |
|------|----------|---------|---------|-------|----------|
| quick | `reports/utils/storage.py` docstring | Names `MEDIA_ROOT`, so the third verification check fails once the file is tracked | low | patch | Confirmed: `git grep` skips untracked files, which hid the match. Wording only, direct correction. |
| quick | `DEPLOYMENT.md` Update Procedure, step 8 | Private folder is created after the restart, so report generation and downloads fail in between | medium | patch | Confirmed: `/opt/ndas` belongs to the deploying user and Gunicorn runs as `www-data`; `get_reports_dir()` would raise `PermissionError`, including from `get_validated_report_path()`. |
| quick | `DEPLOYMENT.md` 1.8.2 (shared hosting) | No permission step for `private_reports/`, unlike the VPS section | medium | patch | Confirmed: the app root is set to 755 and `os.makedirs` follows the umask, so other accounts may be able to read patient reports unless the home directory blocks them. |

## Design Notes

Reject unsafe paths instead of normalizing them: no legitimate media URL contains `..`, and normalizing here could disagree with Django's or Nginx's own normalization.

```python
parts = path.split('/')
if '\\' in path or any(p in ('', '.', '..') for p in parts):
    return False
if len(parts) >= 3 and parts[0] != 'pending' and parts[1].lower() in PARTITIONS:
    return is_superadmin or (institution is not None and institution.slug == parts[0])
if path.startswith(SHARED_MEDIA_PREFIXES):  # each ends with '/'
    return True
# pending/ and pre-partition uploads: the owning record decides
```

The record lookup filters by `patient__institution` only when the user is not a superadmin and has an institution. This matches how the app already scopes lists, so a file is reachable exactly when its record is.

## Verification

Delete any stale `test_db.sqlite3*` first, and run one command at a time.

**Commands:**
- `venv/Scripts/python.exe manage.py test institution.tests.test_file_storage reports --noinput` -- expected: all pass
- `venv/Scripts/python.exe manage.py test institution.tests.test_superadmin_reports --noinput` -- expected: all pass
- `git grep -n "MEDIA_ROOT" -- reports` -- expected: matches only in tests
