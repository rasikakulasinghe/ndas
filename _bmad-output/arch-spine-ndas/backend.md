---
title: "NDAS Backend Architecture"
status: final
created: "2026-12-24"
updated: "2026-12-31"
code_baseline: "main @ 5d8021b"
---

# NDAS Backend Architecture

Companion to the [system architecture](arch-spine-ndas.md). `AD-n` numbers refer to its decisions.

## Request pipeline

Middleware runs in this order (`ndas/settings.py`). Do not reorder it.

| # | Middleware | Job |
|---|---|---|
| 1 | `SecurityMiddleware` | HTTPS redirect, HSTS, nosniff |
| 2 | `WhiteNoiseMiddleware` | Static files |
| 3 | `CSPMiddleware` | Content Security Policy and script nonce; skips `/admin/` |
| 4 | `AdditionalSecurityHeadersMiddleware` | Referrer, opener, cross-domain and permissions headers (the only source of `Permissions-Policy`) |
| 5–8 | Session, Common, CSRF, Authentication | Django defaults |
| 9 | `UserActivityMiddleware` | Ends a session after `SESSION_COOKIE_AGE` without user activity; polls (`BACKGROUND_VIEWS`) do not count. Updates `UserSession.last_activity`, at most once a minute. Turns a redirect of an HTMX request into `HX-Redirect` |
| 10–12 | Messages, XFrameOptions, UserAgent | Flash messages, `DENY` framing (PDFs from `/media/` set `SAMEORIGIN`), device parsing |
| 13 | `SubscriptionCheckMiddleware` | Global subscription; does nothing when multi-institution mode is on |
| 14 | `InstitutionContextMiddleware` | Sets `request.institution`; enforces access and subscription |
| 15 | `RestoreWriteGuardMiddleware` | Refuses clinical writes (503) while a full restore of that institution is pending or running |
| 16 | `RatelimitMiddleware` | Turns a rate-limit refusal into the 429 page |

```mermaid
flowchart TD
    A[Authenticated request] --> E{"Exempt path?<br/>login, static, media, admin"}
    E -- yes --> V[View]
    E -- no --> S{"user_type is SUPERADMIN?"}
    S -- yes --> T{"Active institution in session?"}
    T -- "no, path under /institution/" --> V
    T -- "no, any other path" --> SEL[Redirect to institution selector]
    T -- yes --> V
    S -- no --> U{"Institution set and active?"}
    U -- no --> OUT[Log out, back to login]
    U -- yes --> Q{"Subscription"}
    Q -- EXPIRED --> EXP[Log out, subscription page]
    Q -- "GRACE, not GET, not /referral/" --> RO[Blocked with a warning]
    Q -- otherwise --> V
```

*How the tenant is settled with `MULTI_INSTITUTION_ENABLED=True`. Superusers pass the institution check.*

`GRACE` counts as `EXPIRED` from the day after `grace_period_end`; without a date it does not end. A super admin can change any institution under `/institution/`, so the restore write guard ignores the active institution there. `/media/` is exempt; `protected_media_view` repeats the access check and answers 403 instead of logging the user out.

A rate-limit refusal gives the 429 page, whatever the order of `@ratelimit` and `@handle_view_errors`: the decorator lets `Http404`, `PermissionDenied` and `Ratelimited` through.

## Shared code: `ndas/custom_codes/`

| Module | Provides |
|---|---|
| `Custom_abstract_class.py` | `TimeStampedModel`, `UserTrackingMixin` |
| `choice.py` | Every choice list and status enum |
| `custom_methods.py` | `get_scoped_institution`, `institution_scope`, `visible_bookmarks`, `get_ip_address`, `calculate_age_string`, `getPatientList`, dashboard statistics, `escape_excel_row`, video metadata extraction |
| `validators.py` | Field and file validators, text sanitizing, institution-partitioned upload paths |
| `sanitization.py` | Bleach-based HTML cleaning, one-line plain text |
| `text_repair.py` | One-time repair of text stored HTML-escaped; used by three migrations |
| `delete_helpers.py` | Delete permission, business rules, modal content, redirect targets, `delete_patient` (also removes the bookmarks) |
| `error_handlers.py` | `handle_view_errors` |
| `admin_mixins.py` | Base classes for Django admin pages of clinical records: author fields, institution limit, file rules |
| `detached.py` | `launch_manage_command` |
| `security_middleware.py` | The header middleware |
| `ndas_enums.py` | `PtStatus` patient filters |

## Applications

### patients

The clinical core and the root URL space.

- **Patient list.** `patient_manager` serves every filter through one view and `getPatientList(PtStatus)`. `Patient.objects.with_status_annotations()` computes the status badges in SQL to avoid a query per row, and `Patient.attach_diagnosis_lists()` loads the badge texts for the page. Ten patients per page.
- **Patient page.** `patient_view` loads each related type once as a list, shows the latest five by assessment date, and passes the same lists to `get_patient_timeline_events()`.
- **Assessments.** Five types with matching add, edit, view, manager and delete views. A GMA belongs to exactly one video and is reached from it. The others belong to the patient.
- **Attachments.** The model stores type, size, MIME type and original name on save. The extension of each new upload decides the type. Only the uploader or a superuser may replace the file, which is logged; everyone in the institution may correct the title and description. Content is checked against `ATTACHMENT_ALLOWED_MIMES`. For `.doc` this proves only an OLE container, so another old Office file renamed to `.doc` passes. There is no virus scanner: `scan_result` stays `pending` ("Not Scanned") and the page shows a notice. A file marked `infected` has no links and `/media/` refuses it. PDFs preview in an iframe on the attachment page.
- **Bookmarks.** A type string plus an object id, resolved through `Bookmark.MODEL_MAPPING`. There is no database foreign key to the target.
- **Help.** Articles with rich text and optional tutorial videos.

Clinical thresholds in code: HINE is normal above `HINEAssessment.NORMAL_ABOVE` (73 of 78) at every age; GMA is normal when `diagnosis_conclusion` is `NORMAL`; DA `is_dx_normal` is always computed, never set by the clinician: an area is abnormal only when its upper age is below the child's age (`age_in_months`, completed calendar months of corrected age), so a child ahead of their age is normal. It is recalculated when the birth date or gestation changes, and is null (incomplete) when no area has a full range or one has only one end. An incomplete DA counts as neither normal nor abnormal. A GMA conclusion of `NORMAL` is refused with any diagnosis outside `DiagnosisList.NORMAL_ABBREVIATIONS`. No assessment may be dated before the birth (`validate_not_before_birth`); forms get the record's patient through `PatientRecordFormMixin`. "Latest" means the newest assessment date, then the highest id. The score bands are `HINEAssessment.SCORE_BANDS` and the age ranges `DevelopmentalAssessment.AGE_RANGES`; do not repeat them in views or templates. In the patient list, any abnormal GMA, HINE or DA gives ABNORMAL; otherwise at least one of them with a result gives NORMAL, and none gives NOT ASSESSED. The Normal filter (`PtStatus.DX_NORMAL`) lists exactly the patients with the NORMAL badge; a video alone does not count.

Clinical rules decided on 2026-12-31 (story CR-15), all on `Patient`:

- **Corrected age** applies to a birth before 37 weeks, until 24 months after birth (`age_start_on`). Before term, pages show the postmenstrual age and the age for scoring is 0 months. Use `corrected_months_on(day)` and `corrected_weeks_on(day)`; do not calculate ages with 30-day months.
- **Referral message** (`isScreeningPositive`): the latest GMA is abnormal and the latest HINE is not normal or not done. An abnormal HINE alone gives no message.
- **Reminders** (`getRC`), in corrected age: writhing GMA before 9 weeks if no GMA exists; fidgety GMA from 9 to 20 completed weeks if no recording was made in that window; HINE from 3 months until 24 months if none exists.
- **Unrecorded birth data**: APGAR scores may be null ("Not recorded") and gestation has no default. `apgar_unconfirmed` marks the 10/10/10 rows that existed before this rule; correcting the scores or ticking the box in the edit form clears it.

### video

Upload, edit, playback and listing. Upload is an `XMLHttpRequest` with progress and a JSON reply. `Video.save()` records the file size only. Duration and resolution are filled later by `extract_video_metadata`, which also moves `processing_status` from `pending` through `processing` to `completed` or `failed`. A length that cannot be read stays empty; it is never guessed. Replacing the file clears these values and starts the job again. A failed save removes the uploaded file. The three lists share one filter function. `fix_video_durations` backfills any that were missed and corrects lengths guessed before December 2026. Upload limits and formats come from the settings, through `VideoForm`. `rehome_if_moved()` handles a patient who changed institution during the upload.

### problemlist

Problems with status, severity and a log of actions. Every status change is saved with its log entry through `_save_and_log_status`. There is also an analysis page with filters, a paged patient drill-down and Excel export.

### referral

Cross-institution referral threads and the notification bell. All referral notifications are created in `referral/signals.py`; `backup/notifications.py` adds job results to the same `Notification` table. Signal failures are logged and never break the action.

A clinician sees their own threads; an institution `ADMIN` sees, answers and (on the sending side) closes all threads of the institution. A thread address gives HTMX the panel and any other request a full page, so notification links work. Opening a thread marks its notifications read. Closing may record an outcome on both rows. Django admin shows referrals but cannot change them.

### reports

- **PDF:** ReportLab. `BasePDFGenerator` holds header, footer and institution branding; subclasses exist for the patient and each assessment type. PDFs are generated inside the request. Text goes through `text_paragraph()`, which picks a Noto font from `reports/fonts/` per word; `uharfbuzz` joins Sinhala and Tamil letters.
- **Excel:** `ExcelReportGenerator` builds one sheet per record type, with filters, optional removal of names and hospital numbers (not anonymous) and a statistics sheet. The filters select one patient group for all sheets. Always run as a detached job.
- **History:** lists the exports of the current session from the job files; the user can delete one early.

### institution

Selector and context switch for super admins, onboarding of an institution with its first admin, admin dashboard, clinician accounts, branding, cross-institution dashboard and reports, patient moves, and `protected_media_view`. `media_serving.py` sends the bytes in `django` mode, with single-range and ETag support; it does not check access itself.

### users

Login, email verification, password reset, profile, session list and termination, activity log, user administration and subscription. `admin_required` admits superusers and `ADMIN` or `SUPERADMIN` user types; `is_staff` alone is not enough. Account management is limited by institution and by privilege, so an admin cannot act on a protected account. Terminating a session, also from Django admin, removes the Django session.

Rights depend on role, institution and `added_by`; `is_staff` only opens Django admin and skips email verification. `/admin/login/` redirects to the app's login page, so the login limits and the email check apply there too. The receivers in `users/middleware.py` write the audit row, device and `UserSession` for every login and failed login. They also mail the owner when an account logs in with a browser, system and device type that none of its recorded logins had (`is_new_device` in `users/utils.py`); the first login of an account sends nothing, and versions and IP addresses do not count. A new account, or a changed address, gets a verification link by email; until it is opened the account cannot log in. A changed address also voids older links. Logout accepts only POST.

### backup

| Module | Responsibility |
|---|---|
| `views.py` | The only entry point: gate, scope, lock, disk check, launch |
| `middleware.py` | Write guard during a full restore |
| `job_lock.py` | Overlap rule and job creation |
| `services.py` | Export plan (13 models), archive writing, checksums |
| `restore_validation.py` | Staging and validation of uploads |
| `restore_preview.py` | Preview, digest, confirm, cancel |
| `restore_apply.py` | Full restore: verify, snapshot, preflight, replace, media. Resets archived scan results to `pending` unless `infected`, as does the import below |
| `restore_import.py` | Date-scoped additive import |
| `restore_liveness.py` | Heartbeat and committed marker of a running restore |
| `export_stream.py` | Streaming JSON reader |
| `restore_audit.py`, `notifications.py` | Audit record without patient data; user notification |

## Security model

| Threat | Control |
|---|---|
| Password guessing | Login limited to 5/min per username and 3/min per IP; passwords of 12 characters or more |
| Stolen or idle session | HttpOnly, SameSite=Lax cookies; one hour without user activity ends it, although pages poll; ends with the browser; user can end sessions |
| Cross-institution access | AD-102, AD-103, AD-104, with isolation tests in `institution`, `patients`, `reports` and `referral` |
| Cross-site scripting | Template escaping, input sanitizing, nonce-only scripts |
| Malicious files | Extension, size and content-type checks; `check --deploy` fails without libmagic (`ndas/checks.py`). No virus scan; files marked `infected` are refused |
| Formula injection | `escape_excel_row` |
| Request floods | `django-ratelimit`, counted in the default cache |
| Spoofed client IP | `get_ip_address` trusts only `CLIENT_IP_META_KEY`, then `REMOTE_ADDR` |

Audit trails: `UserActivityLog` (logins, failed logins, logouts and admin actions; deleted after 90 days), `InstitutionSwitchLog`, `PatientMoveLog`, `BackupJob.restore_audit`, and log lines for every deletion. Log lines hold record ids, but file names and error texts can name a patient, so `logs/` needs the same protection as the database.

### Upload limits

| Type | Limit |
|---|---|
| Video | 2 GB; mp4, mov, avi, mkv, webm |
| Image | 10 MB |
| Document or other attachment | 100 MB |
| Profile picture | 5 MB |
| Restore archive | 50 GiB by default |

Uploads above 5 MB spool to a temporary file. The web server's own body limit must also allow these sizes; the sample Nginx config allows 2 GB, which is less than the restore limit.

## Key runtime flows

### Video upload and playback

```mermaid
sequenceDiagram
    participant B as Browser
    participant D as Django
    participant J as Detached job
    participant W as Web server
    B->>D: POST /video/add/{patient} (XHR)
    D->>D: Scope patient, validate, save under slug/videos/
    D-->>J: extract_video_metadata, after commit
    D-->>B: JSON with redirect_url
    J->>J: Fill duration and resolution
    B->>W: GET /media/{slug}/videos/{file}
    W->>D: Proxy
    D->>D: protected_media_view checks the slug
    alt MEDIA_SERVE_MODE is django
        D-->>W: Bytes, with range support
    else MEDIA_SERVE_MODE is x-accel
        D-->>W: X-Accel-Redirect
        W->>W: Read file from the internal location
    end
    W-->>B: Bytes, with range support
```

*`django` is the default and the cPanel setting; `x-accel` is for Nginx.*

Media is sent with `Cache-Control: private, no-cache`, so a browser may keep a file but must ask again, and access is checked each time. In `django` mode an unchanged file then gets a 304. Plain range requests, which browsers use to play video, carry neither header, because an ETag made Chrome send about three times as many requests. In `x-accel` mode Nginx drops most of Django's headers, so its location must copy `X-Frame-Options` and `X-Content-Type-Options` back ([DEPLOYMENT.md](../../DEPLOYMENT.md) section 2.6).

### Referral

```mermaid
sequenceDiagram
    participant A as Sending clinician
    participant D as Django
    participant R as Receiving clinician
    A->>D: Submit referral
    D->>D: Build snapshot, then create Sent and Received atomically
    D-->>R: Notification, seen at the next 60 s poll
    R->>D: Reply
    D->>D: Both rows become REPLIED, message added
    D-->>A: Notification
    A->>D: Close
    D->>D: Both rows become CLOSED
```

*Replies and closes exclude `CLOSED` rows in the update itself, so a race cannot reopen a thread. Only the referring clinician or an admin of the sending institution can close.*

### Excel export

1. The view writes `<job_id>.json` under `private_reports/jobs/` and starts `run_report_export`.
2. The status page checks `<job_id>.status.json`. Only the same user in the same session may see it.
3. The command writes the workbook and marks the job `done`.
4. The download view makes the same check of user and session against the job file.
5. `purge_report_files` deletes everything after 24 hours. A job still active after one hour is reported as failed.

### Backup

1. An admin or super admin picks a scope and an optional date range. Admins always get their own institution.
2. The view checks free disk space and creates the `BackupJob` through the overlap lock.
3. `run_backup` streams 13 models and their media into `backups/<id>/<id>.zip`, hashing as it goes.
4. The archive hash is stored on the job. Each download re-checks it and refuses a corrupted file.

### Restore

```mermaid
flowchart LR
    U[Upload] --> V[Validate:<br/>zip, manifest, schema,<br/>origin, checksums]
    V --> P[Preview and<br/>acknowledged confirmation]
    P --> H[Re-hash and<br/>re-check digest]
    H --> S[Automatic snapshot<br/>of current data]
    S --> M{Date-scoped?}
    M -- no --> R["Replace 10 models<br/>in one transaction,<br/>then copy media"]
    M -- yes --> I["Import new patients,<br/>one transaction each"]
    R --> A[Audit and notify]
    I --> A
```

*Super admin only. Referral models and bookmarks are never restored.* A full restore clears the patient link of sent referrals, and the move history, of patients the archive does not hold. Both are kept in `restore_result` of the snapshot job, and restoring that snapshot on the same system brings them back.

A system-wide restore also empties institutions that the archive does not name. The preview lists them, and confirming needs a second acknowledgement.

### Patient move

In one transaction the patient's institution changes, files are linked or copied under the new slug, their records are updated and two `PatientMoveLog` rows are written. The super admin then lands on the patient list, because the active institution is still the source. Original files are removed only after commit. A failure removes the new copies. A move is refused when the destination already has one of the patient's identifiers.

## Management commands

| Command | Started by | Purpose |
|---|---|---|
| `run_backup`, `run_restore`, `validate_restore_upload` | `backup` views only | Backup and restore work |
| `run_report_export` | `reports` and `institution` views | Excel exports |
| `extract_video_metadata` | `video` views | Duration and resolution |
| `sweep_stale_jobs` | cron, every 15 min | Fails jobs with no progress for 30 minutes, frees their lock and removes their partial archive or import spool |
| `purge_report_files` | cron, hourly | Deletes expired reports |
| `purge_user_activity` | cron, daily | Deletes activity logs older than 90 days and session rows unused for 30 days; marks timed-out sessions inactive |
| `fix_video_durations` | by hand | Backfills video metadata, corrects or removes guessed lengths, sets the status |
| `repair_moved_patient_media` | by hand | Repairs files of patients moved by older versions. Exits with an error and lists the paths if old copies could not be removed |

## Testing

Tests live in `<app>/tests/` packages, except `problemlist/tests.py`, plus project-wide tests in `tests/`. The SQLite test database is a real file so that threaded lock tests behave correctly; only one test run may be active at a time. Commands and fixture rules are in [AGENTS.md](../../AGENTS.md).
