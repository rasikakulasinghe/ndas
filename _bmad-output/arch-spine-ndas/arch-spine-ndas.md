---
title: "NDAS System Architecture"
template: arch-spine
label: "Architecture Spine"
version: 1.0.0
status: final
created: "2026-12-24"
updated: "2026-12-31"
code_baseline: "main @ 5d8021b"
companions:
  - backend.md
  - data-model.md
  - frontend.md
  - routes.md
sources:
  - ../../CLAUDE.md
  - ../../AGENTS.md
  - ../../DEPLOYMENT.md
---

# NDAS System Architecture

This is the living, as-built architecture of NDAS (Neurodevelopmental Assessment System). It describes the code at the `code_baseline` in the frontmatter. It is not a plan: anything not built yet appears only under [Explicitly deferred decisions](#explicitly-deferred-decisions) or [Open questions](#open-questions).

| Document | Read it for |
|---|---|
| This file | System shape, binding decisions, conventions, stack, deployment, known gaps |
| [backend.md](backend.md) | Each Django app, shared code, request pipeline, security, runtime flows, background work |
| [data-model.md](data-model.md) | Entity diagrams, delete behaviour, state machines, every field |
| [frontend.md](frontend.md) | Page shell, templates, JavaScript, HTMX, CSS, CSP rules |
| [routes.md](routes.md) | Every URL with its view, auth, methods and rate limits |

## Table of Contents

- [Context and inherited invariants](#context-and-inherited-invariants): purpose, users, scope
- [Design paradigm and boundaries](#design-paradigm-and-boundaries): monolith, containers, app dependencies
- [Invariants and decisions](#invariants-and-decisions): the `AD-n` rules that bind all work
- [Consistency conventions](#consistency-conventions): naming, data, errors, dates
- [Stack](#stack): pinned versions
- [Structural seed and operations](#structural-seed-and-operations): folders, environments, jobs, config, core ERD
- [Contract index](#contract-index): JSON and file formats shared between modules
- [Capability map](#capability-map): feature to module to decision
- [Explicitly deferred decisions](#explicitly-deferred-decisions): not built, and what reopens each
- [Open questions](#open-questions): verified gaps that need a decision
- [Keeping this document current](#keeping-this-document-current): update procedure and change log

## Context and inherited invariants

NDAS stores infant patient records, videos and structured neurodevelopmental assessments. Clinicians use it to record and review General Movements (GMA), HINE, developmental (DA), CDIC and general paediatric (GPA) assessments. Several hospitals ("institutions") share one installation and must not see each other's data, except through an explicit referral.

| Role | Stored as | Reach |
|---|---|---|
| Clinician | `user_type = USER` | Own institution's patients |
| Institution admin | `user_type = ADMIN` | Own institution, plus its users, settings and backups. System-wide and multi-institution backups are listed for them, but only a super admin can download or delete one |
| Super admin | `user_type = SUPERADMIN` (always set when `is_superuser`) | All institutions, one selected at a time, plus restore, onboarding and patient moves |

The project is maintained by one person on a single `main` branch with no CI. No product requirements document or numeric service targets exist, so the decisions below cite no OKRs. The working rules in [CLAUDE.md](../../CLAUDE.md) and [AGENTS.md](../../AGENTS.md) remain binding; this document explains the system they apply to.

> **Decision numbers start at `AD-101`.** Comments in `backup/` still cite `AD-3`, `AD-7`, `AD-14` and `AD-15` from an earlier backup spine that is no longer in the repository. Those numbers are retired and must not be reused.

## Design paradigm and boundaries

NDAS is a **server-rendered modular monolith**: one Django process, one relational database, one local media folder. Django renders HTML. HTMX swaps fragments for a few live areas. There is no REST API, no single-page app, no build step and no message queue. Work too long for a request runs in a detached `manage.py` process.

```mermaid
flowchart TB
    B["Browser<br/>AdminLTE, HTMX, Video.js"]
    P["Web server<br/>Nginx on VPS, or cPanel + Passenger"]
    subgraph HOST["Application host"]
        D["Django 5.2 (WSGI)<br/>middleware, views, templates"]
        J["Detached manage.py jobs<br/>backup, restore, export, video metadata"]
        C["Cron commands<br/>sweep, purge, clear sessions"]
        DB[("Database<br/>SQLite or PostgreSQL")]
        M[("MEDIA_ROOT<br/>videos, attachments, logos")]
        X[("Private folders<br/>backups, restore_uploads, private_reports")]
        K[("Cache<br/>LocMem or Redis")]
    end
    S["SMTP server"]
    B -->|HTTPS| P --> D
    P -.->|"x-accel mode only, after Django authorizes"| M
    D --> DB
    D --> M
    D --> K
    D --> X
    D -->|"starts, does not wait"| J
    J --> DB
    J --> M
    J --> X
    C --> DB
    C --> X
    D --> S
```

*Runtime containers. The browser never reaches the private folders directly.*

### Layers inside each app

| Layer | Location | Owns |
|---|---|---|
| Routing | `<app>/urls.py` | URL names. Root `patients` routes are included after `institution` and `backup` |
| View | `<app>/views.py` (function-based) | Auth, rate limit, institution scope, orchestration, response |
| Form | `<app>/forms.py` | Input validation and sanitization |
| Service | `backup/*.py`, `reports/utils/`, `referral/utils.py`, `institution/media_move.py`, `patients/timeline_utils.py` | Logic too large for a view |
| Model | `<app>/models.py` | Fields, `clean()`, derived clinical properties |
| Shared | `ndas/custom_codes/` | Base models, choices, validators, scoping, delete rules, error handling. Some helpers import `patients` and `video` models inside functions |

### App dependencies

```mermaid
flowchart LR
    patients --> institution
    patients --> video
    video --> patients
    video --> institution
    video --> reports
    problemlist --> patients
    referral --> patients
    referral --> problemlist
    referral --> institution
    reports --> patients
    reports --> institution
    backup --> institution
    backup --> patients
    backup --> referral
    institution --> patients
    institution --> video
    institution --> referral
    institution --> reports
    users --> institution
```

*Main Python imports between apps. Links to `users` and `ndas/custom_codes` are left out because almost every app has them.*

`patients`, `video` and `institution` import each other. The cycles work only because some imports sit inside functions. Treat those three as one core; do not add new cycles. `backup` reads the other apps' models through `apps.get_model`.

### Ownership

| Entity | Owner app | Tenant key |
|---|---|---|
| Patient and assessments, attachments, bookmarks, help | `patients` | `Patient.institution`; children inherit through `patient`; bookmarks through `owner` |
| Video | `video` | through `patient` |
| Problem, ProblemAction | `problemlist` | through `patient` |
| ReferralSent, ReferralReceived, Notification | `referral` | own `institution` field |
| Institution, move and switch logs | `institution` | is the tenant |
| CustomUser, sessions, activity log | `users` | `CustomUser.institution` |
| BackupJob, RestoreUpload | `backup` | `scope` / `scopes`; a restore upload belongs to its uploader |
| ReportTemplate, ReportConfig | `reports` | global |

## Invariants and decisions

All entries are `[ADOPTED]`: the code already follows them, except where [Open questions](#open-questions) lists a deviation.

### AD-101 — One server-rendered monolith
- **Binds:** all
- **Prevents:** a second frontend stack or service that duplicates auth and tenancy.
- **Rule:** Views return HTML pages, HTML fragments for HTMX, or small JSON replies for upload and delete calls. New features are Django apps or views in this project.
- **Why:** One maintainer, shared hosting, no build pipeline.

### AD-102 — Institution isolation goes through named helpers
- **Binds:** all
- **Prevents:** one hospital reading another's patients.
- **Rule:** Read the tenant with `get_scoped_institution(request)`. Scope patients with `Patient.objects.for_institution(...)`, and patient-linked rows with `institution_scope(request, ...)`. Use `for_institution_or_none()` wherever "no institution" must mean "no rows".
- **Why:** `for_institution(None)` deliberately returns every row, for single-institution mode. `get_scoped_institution()` raises `PermissionDenied` rather than let that happen by accident.

### AD-103 — Middleware settles the tenant before any view
- **Binds:** all
- **Prevents:** views that each invent their own tenant or subscription check.
- **Rule:** `InstitutionContextMiddleware` sets `request.institution`: the user's own institution, or `session['active_institution_id']` for a super admin. It logs out users whose institution is missing, inactive or `EXPIRED`, and blocks non-GET requests during `GRACE` (except `/referral/`, where `referral_initiate` itself refuses new referrals). `GRACE` counts as `EXPIRED` after `grace_period_end` (`Institution.current_subscription_status`). `/institution/` pages follow the same rules, except that a super admin may open them with no active institution. `RestoreWriteGuardMiddleware` runs after it (AD-111). The middleware order in `ndas/settings.py` is fixed.

### AD-104 — All media passes through an authorizing view
- **Binds:** all file features and deployments
- **Prevents:** patient videos readable by URL.
- **Rule:** `/media/<path>` always routes to `protected_media_view`, which denies by default. The institution slug in the path decides access, and an attachment marked `infected` is refused for everyone. After the check, `MEDIA_SERVE_MODE` decides who sends the bytes: `django` (default, any web server) or `x-accel` (Nginx with the internal `/x-accel-media/` location). Never alias `/media/` to disk.
- **Trade-off:** `django` mode holds one worker for each transfer; `x-accel` frees it but returns empty files on a server without that location.
- **Consequence:** Moving a patient must also move that patient's files (`institution/media_move.py`).

### AD-105 — Files with patient data that are not media live outside MEDIA_ROOT
- **Binds:** `reports`, `backup`, future exports
- **Prevents:** generated reports or archives reachable by URL.
- **Rule:** Write to `private_reports/`, `backups/` or `restore_uploads/` and serve only through a view that checks ownership. Report exports are checked against the user and the session hash in the job file (`_owned_job()`), not against the cache, which each worker may have for itself. Job files never hold the session key.

### AD-106 — Long work runs in a detached management command
- **Binds:** any work that can outlast a request
- **Prevents:** worker timeouts, and features that depend on a queue that does not exist.
- **Rule:** The view records the job, starts it with `launch_manage_command` and returns. The command writes its own final state. A status page polls. Every job type needs a rule for dead processes. There is no task queue: Celery is not installed.
- **Trade-off:** No retry and no concurrency limit, in exchange for no broker on shared hosting.

### AD-107 — Record authorship is explicit
- **Binds:** every create and edit view
- **Prevents:** records nobody can delete, and "Unknown" in timelines.
- **Rule:** Models inherit `TimeStampedModel, UserTrackingMixin`. The view sets `added_by` on create and `last_edit_by` on create and edit. Nothing sets them automatically.

### AD-108 — Deletion is permission-checked and password-confirmed
- **Binds:** clinical records, videos, attachments, users, backups
- **Prevents:** accidental or unauthorized loss of clinical data.
- **Rule:** The browser sends `DELETE` with the user's password as JSON. The view calls `has_delete_permission()` and `validate_can_delete()`, checks the password, deletes and logs. Superusers may delete anything; everyone else only what they added (`is_staff` does not count); a bookmark's owner may delete it. A video used by an assessment cannot be deleted.

### AD-109 — Referrals copy data; they do not share it
- **Binds:** `referral`, any cross-institution feature
- **Prevents:** a referral becoming a hole in tenant isolation.
- **Rule:** Sending writes a `ReferralSent` and a `ReferralReceived` row in one transaction, linked by `referral_uuid`. Each holds a frozen `snapshot_data` JSON copy without file contents. The receiver never reads the live patient, so a snapshot that cannot be built completely stops the referral. Snapshots are never changed: `snapshot_sections()` must keep showing every older schema version.

### AD-110 — One overlapping backup or restore at a time
- **Binds:** `backup`
- **Prevents:** a restore replacing rows while a backup reads them.
- **Rule:** Trigger views create jobs only through `create_job_unless_overlapping()`. A system-wide job overlaps everything; other jobs overlap when they share an institution. An `atomic()` block that creates a job calls `serialize_job_changes()` first: the database lock lasts until that transaction ends, the cache mutex does not. An export reads the database in one transaction and writes nothing in it.

### AD-111 — An uploaded archive is untrusted
- **Binds:** `backup` restore
- **Prevents:** zip bombs, path traversal and silent data loss.
- **Rule:** Only super admins restore. The archive is validated, previewed, confirmed against a digest, re-hashed and preceded by a snapshot. A full restore replaces data in one transaction. A date-scoped restore only adds patients.
- **Work entered meanwhile:** `RestoreWriteGuardMiddleware` refuses (503) every write to an institution under a full restore, except accounts, backup and report pages. A new write path that changes restored records must not be under one of its exempt prefixes. `apply_restore` compares the scope with its state before the snapshot and stops if it differs, so a background command cannot lose data either.
- **After the commit:** the job's committed marker decides what a failure says. Data that was replaced is never reported as unchanged, and its upload is closed, not returned for a retry.
- **Matching:** patient identifiers are unique per institution, so a date-scoped archive is compared only with its own institution. A patient without identifiers who looks the same (names and time of birth) is listed as a likely duplicate and not imported.

### AD-112 — Scripts need a nonce; assets are self-hosted
- **Binds:** all templates
- **Prevents:** injected scripts, and pages that need the internet to load.
- **Rule:** Every inline `<script>` carries `nonce="{{ request.csp_nonce }}"`. No inline event handlers. No CDN: third-party assets go in `static/vendor/`.

### AD-113 — Free text is neutralized at input and at each output format
- **Binds:** forms, Excel and PDF generators
- **Prevents:** stored XSS and live formulas in exported sheets.
- **Rule:** Forms use `sanitize_text_input()`, which stores plain text that templates escape; only a field shown as HTML uses `sanitize_html()`. Excel rows pass through `escape_excel_row()`. ReportLab text is escaped before it becomes a `Paragraph`. Attachments are checked by content type, not extension alone.

### AD-114 — UI framework is frozen at Bootstrap 4.6 and AdminLTE 3.2
- **Binds:** all UI
- **Prevents:** two incompatible component sets on one page.
- **Rule:** Do not add another CSS framework or change the Bootstrap major version without replacing this decision.

## Consistency conventions

| Concern | Convention |
|---|---|
| Views | Function-based. `@login_required(login_url="user-login")`, a method guard, `@ratelimit`, then optionally `@handle_view_errors` |
| Lookups | `get_object_or_404` on an already scoped queryset, so another institution's record looks like a missing one |
| `handle_view_errors` | `Http404`, `PermissionDenied` and `Ratelimited` pass through to the 404, 403 and 429 pages. Other errors become a message and a redirect |
| Template names | `manager.html` list, `add.html`, `edit.html`, `view.html`; fragments in `partials/` or prefixed with `_` |
| URL names | Older apps use flat names (`view-patient`). `video`, `referral`, `reports`, `backup` and `institution` are namespaced. Use a namespace in new apps |
| Choices | `ndas/custom_codes/choice.py`, never inline |
| Field names | Existing spellings are final (`indecation_for_gma`, `dob_tob`, `ofc`). See [data-model.md](data-model.md) |
| Primary keys | `BigAutoField`; UUID only for referral threads and export jobs |
| Time | Stored in UTC (`USE_TZ`), shown in `Asia/Colombo`. Convert with `localtime()` before taking a date |
| Uniqueness | Patient identifiers are unique per institution, not globally |
| Historical ids | Plain integer, not a foreign key, when the id must outlive the row |
| Atomic cache use | `cache.add()`, never `get()` then `set()` |
| JSON replies | `{"success": bool, "message" or "msg": str, "redirect_url": str}`; `errors` holds field errors on upload |
| Logging | Module loggers write to `logs/django.log`; `django.security.*` and `users.middleware` write to `logs/security.log` |
| Settings | Read with `decouple.config()`. A real environment variable silently overrides `.env` |

## Stack

Versions come from `requirements.txt`, the installed environment and the vendored file headers on 2026-12-24.

| Layer | Name | Version |
|---|---|---|
| Runtime | Python | 3.13.1 in development; 3.11 on the cPanel hosts |
| Framework | Django (LTS) | `~=5.2.0`, 5.2.20 installed |
| Database | SQLite, or PostgreSQL 12+ | PostgreSQL driver is in `requirements-vps.txt` |
| Cache | LocMem, or Redis | Redis client is in `requirements-vps.txt` |
| Static files | WhiteNoise | 6.9.0 |
| Security | django-csp / django-ratelimit / bleach | 3.8 / 4.1.0 / 6.4.0 |
| Files | python-magic / django-cleanup / Pillow | 0.4.27 (`python-magic-bin` 0.4.14 on Windows) / 7.0.0 / 13.0.0 |
| Reports | ReportLab / openpyxl | 4.4.3 / 3.1.5 |
| Video metadata | imageio-ffmpeg (brings its own ffmpeg), with optional system `ffprobe` | 0.6.0 |
| UI | AdminLTE / Bootstrap / jQuery / Font Awesome | 3.2.0 / 4.6.2 / 3.6.4 / 6.4.0 |
| UI behaviour | HTMX / Video.js / Chart.js / Select2 | 1.9.12 / 8.10.0 / 4.4.0 / 4.1.0-rc.0 |

Django 6.0 needs Python 3.12 or later, which the cPanel hosts did not offer when `requirements.txt` was pinned.

## Structural seed and operations

### Repository layout

```text
ndas/              project settings, root URLs, custom_codes/, templatetags/
patients/          patients, five assessment types, attachments, bookmarks, search, help
video/             video upload, playback, metadata jobs
problemlist/       problems, actions, analysis
referral/          cross-institution referrals, notification bell
reports/           PDF and Excel generation, export jobs
backup/            backup and restore engine
institution/       tenancy, onboarding, media access, patient moves
users/             accounts, login, sessions, audit log, subscription
templates/ static/ shared templates; project and vendored assets
scripts/           switch_env.py, deploy_backup.py (used by deploy.sh), benchmark_dashboard.py
_bmad-output/      BMad documents, including this one
media/  private_reports/  backups/  restore_uploads/  logs/   runtime data, never commit
```

### Core entities

```mermaid
erDiagram
    INSTITUTION ||--o{ USER : employs
    INSTITUTION ||--o{ PATIENT : owns
    PATIENT ||--o{ VIDEO : has
    PATIENT ||--o{ ASSESSMENT : has
    VIDEO ||--o| GMASSESSMENT : "is assessed by"
    PATIENT ||--o{ ATTACHMENT : has
    PATIENT ||--o{ PROBLEM : has
    PATIENT ||--o{ REFERRALSENT : "is referred in"
    INSTITUTION ||--o{ REFERRALRECEIVED : receives
    INSTITUTION ||--o{ BACKUPJOB : scopes
```

*Names and relationships only; `ASSESSMENT` stands for the five types. Details are in [data-model.md](data-model.md).*

### Environments

| | Development | cPanel (demo.ndas.lk, ndas.lk) | VPS option |
|---|---|---|---|
| Server | `runserver` | Passenger, one app root per domain | Nginx and Gunicorn, 3 workers |
| Database | SQLite | SQLite | PostgreSQL |
| Cache and sessions | LocMem, database sessions | LocMem, database sessions | Redis for both |
| Media bytes (`MEDIA_SERVE_MODE`) | Django (`django`) | Django (`django`) | Nginx internal location (`x-accel`) |
| Profile | `scripts/switch_env.py development` | `production-demo` or `production-live` | `production-postgresql` |

Full steps are in [DEPLOYMENT.md](../../DEPLOYMENT.md). The settings that change behaviour most:

| Setting | Default | Effect |
|---|---|---|
| `MULTI_INSTITUTION_ENABLED` | `True` | `False` returns to single-institution mode with one global subscription |
| `DEBUG` | `False` | Selects static storage, email backend and HTTPS defaults |
| `MEDIA_SERVE_MODE` | `django` | Who sends authorized media: `django` or `x-accel`. Any other value stops the app at startup |
| `DB_ENGINE` | unset | Unset means SQLite |
| `REDIS_URL` | unset | Unset means a cache private to each process |
| `CLIENT_IP_META_KEY` | `REMOTE_ADDR` | Behind a proxy, set it to a header the proxy overwrites; otherwise audit IPs and rate limits are wrong |
| `RATELIMIT_ENABLE` | `True` | Off in the development profile |
| `RESTORE_ARCHIVE_MAX_SIZE` | 50 GiB | Upload ceiling for restore archives |

### Operational envelope

| Concern | Current state |
|---|---|
| Scheduled jobs | `sweep_stale_jobs` every 15 min, `purge_report_files` hourly, `clearsessions` and `purge_user_activity` daily, database copy daily |
| Backups | Cron database copies for disaster recovery; `deploy.sh backup` and `update` save the database and `MEDIA_ROOT` through `scripts/deploy_backup.py` and stop if that fails; the in-app backup for admin export and restore. The in-app archive leaves out users, institutions and bookmarks |
| Retention | Reports 24 h. In-app backup archives stay until someone deletes them. In production logrotate rotates the logs (`DEPLOYMENT.md`); in development they rotate at 15 MB with 10 kept |
| Tests | About 2,080 test methods, about 810 of them in `backup`. Run by hand, one run at a time |
| Monitoring | Log files only. No error tracker, metrics or health endpoint |
| Metered services | None; SMTP is the only external dependency |

## Contract index

These formats cross a module, process or browser boundary. Change the producer and every consumer together.

| Contract | Status | Owner | Canonical path |
|---|---|---|---|
| Backup archive: `db_export.json`, `media/`, `manifest.json` (`manifest_version` 1) | live | `backup` | `backup/services.py` `create_export` |
| Restore confirmation snapshot (`SNAPSHOT_VERSION` 1) | live | `backup` | `backup/restore_preview.py` |
| Restore audit record (`AUDIT_VERSION` 1) | live | `backup` | `backup/restore_audit.py` |
| Referral patient snapshot (`SNAPSHOT_SCHEMA_VERSION` 2; 1 is still shown) | live | `referral` | `referral/utils.py` |
| Export job files `<job_id>.json` and `.status.json` | live | `reports` | `reports/utils/export_jobs.py` |
| Delete request and reply JSON | live | `ndas` | `static/js/delete-confirmation.js` and each `*_delete` view |
| Media path `{slug}/videos`, `/attachments`, `/logo` | live | `institution` | `ndas/custom_codes/validators.py`, `institution/views.py` |
| Bookmark type map | live | `patients` | `Bookmark.MODEL_MAPPING` in `patients/models.py` |

A backup archive restores only into the same database schema. Any new migration therefore makes older archives fail validation with `schema_mismatch`, so take a new in-app backup after each migration.

## Capability map

| Capability | Location | Governing decisions |
|---|---|---|
| Patient record, search, timeline, print | `patients/` | AD-102, AD-107, AD-108 |
| GMA, HINE, DA, CDIC and GPA assessments | `patients/` | AD-102, AD-107, AD-108 |
| Video upload and playback | `video/`, `static/js/video-manager.js` | AD-104, AD-106, AD-112 |
| Attachments | `patients/` | AD-104, AD-113 |
| Problem list and analysis | `problemlist/` | AD-102, AD-113 |
| PDF and Excel reports | `reports/` | AD-105, AD-106, AD-113 |
| Referrals and notifications | `referral/` | AD-109 |
| Institutions, onboarding, branding, moves | `institution/` | AD-102, AD-103, AD-104 |
| Backup and restore | `backup/` | AD-102, AD-103, AD-106, AD-110, AD-111 |
| Accounts, sessions, audit, subscription | `users/` | AD-103, AD-107 |

## Explicitly deferred decisions

No epic owns these yet. The owner is the maintainer.

| Deferred | State in code | Revisit when |
|---|---|---|
| Task queue | None; detached commands (AD-106) | Jobs need retries, or run on more than one host |
| Virus scanning of attachments | No scanner. Files stay `pending`, shown as "Not Scanned", and open with a notice. Nothing sets `infected`, but it is enforced if set | Before anyone relies on `scan_result` |
| Team and department attachment access | Not enforced and no longer shown. The `access_level` column stays in the database, unused. Everyone in the institution can open an attachment | Departments become a real concept |
| Object storage for media | Media moves and backups assume a local filesystem | Video outgrows the host disk |
| Public or mobile API | None | A client other than the browser is needed |
| Video transcoding | Helper paths and quality choices exist; nothing transcodes | Playback problems with `avi` or `mkv` uploads |
| Notifications for patient moves | A `TODO` in `superadmin_patient_move` | Admins ask for it |

## Open questions

Each item was confirmed in the code on 2026-12-24 unless it says otherwise. The maintainer decides.

| ID | Question | Evidence and effect |
|---|---|---|
| OQ-4 | Should clinicians reach the report builder? | The sidebar shows Reports to admins only, but `report_builder` requires only login. Data stays inside the user's institution |
| OQ-5 | Is a per-process cache acceptable with several workers? | Without Redis, rate limits, report ownership keys and the backup creation mutex are not shared. A report download can be refused by another worker |
| OQ-7 | Should in-app backups expire? | Admins can delete an archive by hand, but nothing prunes old folders under `backups/` automatically |
| OQ-10 | Do video seeking and the PDF preview work in Safari and Firefox? | Media delivery changed on 2026-12-24 and was tried in Chrome only. `institution/media_serving.py` handles ranges and ETags itself |

## Keeping this document current

**When to update.** Update in the same commit when a change does any of these:

| Change | Update |
|---|---|
| New app, external service, storage folder or background job | This file, [backend.md](backend.md) |
| Model or migration | [data-model.md](data-model.md) |
| Route, permission or rate limit | [routes.md](routes.md) |
| Layout, shared script or vendored library | [frontend.md](frontend.md), Stack |
| New rule, or a rule replaced | Invariants and decisions |

**How to update.** Ask: *"Winston, update the NDAS architecture document for &lt;change&gt;"*. The BMad update mode edits this folder in place. Then:

1. Set `updated` and `code_baseline` in the frontmatter of the files touched.
2. Keep `AD-n` numbers stable. Amend a decision in place. To retire one, mark it `[RETIRED]` and name its replacement. The next free number is `AD-115`.
3. Remove an open question once it is settled, and record the outcome in the change log. Do not reuse its number; the next free one is `OQ-11`.
4. Trust the code over this document when they disagree, then fix the document.

| Date | Baseline | Change |
|---|---|---|
| 2026-12-24 | `c198f07` | First version, written from the code |
| 2026-12-24 | `b9962f8` | Media delivery through `MEDIA_SERVE_MODE`, false `clean` scan results reset, infected files refused, inline PDF preview. Settled: OQ-1 (Django sends the bytes on cPanel, so `X-Accel-Redirect` is not needed), OQ-2 (the Normal filter works), OQ-8 (Close Referral posts from a form with a CSRF token). Added OQ-10 |
| 2026-12-25 | `9f30147` | Without Redis, sessions are read from the database only, so a session ended by one worker ends in all of them. Settled: OQ-9 (`CLAUDE.md` lists `RatelimitMiddleware`, `AGENTS.md` no longer says `db.sqlite3` is tracked, and `DEPLOYMENT.md` describes the current Redis cache and session settings) |
| 2026-12-26 | `a191d00` | Backup and restore after the code review (CR-02): write guard during a full restore, change check before the delete, shared archives for super admins only, matching per institution, committed marker for full restores |
| 2026-12-26 | `8ce36bd` | Institutions and subscriptions after the code review (CR-06): subscription rules and tenant on `/institution/` pages, grace period end enforced, move and switch logs keep institution ids and names |
| 2026-12-26 | `792497b` | Patient pages after the code review (CR-03): latest results by assessment date, one definition of the HINE bands and age ranges, admission, discharge and problems on the patient form, `/print/` removed. Then: the Normal filter lists exactly the patients with the NORMAL badge |
| 2026-12-26 | `f18c9ae` | Assessment pages after the code review (CR-04): incomplete state for developmental results, no preselected GMA conclusion, no assessment before birth, shared list search and page links |
| 2026-12-26 | `0219ea7` | Accounts, login and audit after the code review (CR-05): rights follow role, institution and authorship instead of `is_staff`, one login page also for `/admin/`, login audit from signals, email verification mail on creation and on address change, daily activity purge, logout by POST |
| 2026-12-26 | `580032a` | Referrals and notifications after the code review (CR-07): complete snapshot (schema 2), thread as a full page, institution admins see all threads, no new referrals during `GRACE`, closure outcome, read-only referrals in Django admin. Sessions end after an hour without user activity, although pages poll |
| 2026-12-26 | `6ca73e4` | Video, attachments and record admin after the code review (CR-08): length is read from the file or left empty, never guessed; `processing_status` is set by the metadata job; only the uploader or a superuser replaces a file; Django admin follows institution and authorship and never deletes videos or attachments |
| 2026-12-29 | `8de91e3` | Deployment, settings and documents after the code review (CR-13): requirements split into the app, `requirements-vps.txt` and `requirements-dev.txt`; PostgreSQL connections no longer send an isolation option, which the server refused; VPS services run as `www-data` with the socket in `/run/ndas`; unused settings removed from the templates; `security_audit.py` removed. Settled: OQ-6 (pinned in `requirements-vps.txt`) |
| 2026-12-30 | `5706b52` | Video length and size are read with the ffmpeg program of `imageio-ffmpeg`; `moviepy` and NumPy removed; Pillow 13; only one of `python-magic` and `python-magic-bin` is installed |
| 2026-12-31 | `5d8021b` | Code cleanup after the code review (CR-16): unused templates, scripts, helpers and settings removed; one `sanitize_filename`, in `validators.py`; a mail to the owner about a login from a new device. Settled: OQ-3 (`/test-js-fixes/` removed) |
| 2027-01-02 | `d6a79fc` | Help text and report header and footer are plain text fields (F-217): the `/djrichtextfield/` route, which always failed, is removed. `django-richtextfield` stays only for two old migrations |
