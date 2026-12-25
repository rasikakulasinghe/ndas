---
title: 'CR-01: secrets, media exposure and server security'
type: bugfix
ticket: ''
created: '2026-12-25'
status: built
baseline_revision: '43c6f9b1a81a2431fd50adbff282ae7e14ca83d0'
route: 'full'
route_source: 'auto'
risk: 'high'
review: quick
review_source: pinned
lenses_ran: ['quick']
review_loop_iteration: 0
context: ['AGENTS.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Story CR-01 of `CODE_REVIEW_REPORT.md` (F-026, F-027, F-028, F-029, F-074, F-075, F-076): the deployment templates, scripts and guide expose secrets and patient files. A mail password is committed, cPanel media sits in the public web folder, demo runs with `DEBUG=True`, and production starts with a published `SECRET_KEY`.

**Approach:** Make templates, scripts and docs safe by default, and make settings refuse to start in production with a placeholder key. Success signal: the new tests pass, and no cPanel profile or guide step puts patient files under `public_html`.

## Boundaries & Constraints

**Always:**
- Never print or copy the committed password or any real key into output, tests, docs or this plan. Tests check shape, not the old value.
- Keep AD-104 (media only through the authorizing view) and `MEDIA_SERVE_MODE` as they are.
- Static files must stay readable by Apache/Nginx after any umask or chmod change.
- Decision (2026-12-25): production also refuses the committed development key (F-212), even though a site still using it will not start until it gets a new key.
- `switch_env.py` stays stdlib only. Keep each file's current line endings.

**Never:**
- Open `.env` or `db.sqlite3`, rewrite git history, or touch a live server.
- Change `SECURE_PROXY_SSL_HEADER` (F-213, deferred), logging (CR-10), or other deployment docs faults (CR-13).
- Block startup because of `MEDIA_ROOT`: that would take existing sites down before their files are moved.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| F-029a | Placeholder key in production | `DEBUG=False`, `SECRET_KEY` from any production template or doc sample, any letter case | Startup stops | `ImproperlyConfigured` that says how to generate a key and does not echo the value |
| F-212 | Committed development key in production | `DEBUG=False`, key from `.env.development.example` | Startup stops, same message | `ImproperlyConfigured` |
| F-029b | Random key in production | `DEBUG=False`, generated key | Starts | None |
| F-029c | Placeholder key in development | `DEBUG=True` | Starts | None |
| F-076a | HSTS not set, or set to N | `DEBUG=False` | 3600, or N; subdomains and preload stay False by default | None |
| F-076b | HSTS in development | `DEBUG=True`, any value | 0 | None |
| F-074a | Switch with an old 0644 `.env` | POSIX, umask 022 | New `.env` and its backup 0600, `.env_backups` 0700 | A chmod/write failure is reported as today |
| F-075a | Benchmark with `DEBUG=False` | Any database | Refuses before any write | Non-zero exit with a message |
| F-075b | Benchmark in development | `DEBUG=True`, success or exception | Prints results; no user, patient, video or assessment remains | Rolled back |

</frozen-after-approval>

## Code Map

- `ndas/settings.py:12-15` -- key and DEBUG; `:372-373,390,402` HSTS. `ImproperlyConfigured` is imported; copy the `MEDIA_SERVE_MODE` check style (`:183`).
- `env files/.env.production.example:93` -- committed password. `:59-76` paths, `:116-117` HSTS, `:42,206-223` permission notes.
- `env files/.env.production.{demo,live}.example` -- `:16-17` checklist, `:46-47` db note, `:64-78` paths, `:113-114` HSTS. Demo `:30-32,146-151` DEBUG and logging; live `:150-151` logs note.
- `env files/.env.production.postgresql.example:156-161` -- HSTS. Its `/var/www` media path is proxied by Nginx: leave it.
- `env files/.env.example:112-113`, `.env.README.md:~195-201,325-326,386-387,419-424` -- HSTS and media samples.
- `scripts/switch_env.py:131-172` backup helper (shared with passenger file), `:232` `.env` copy, `:255-282` reminders.
- `scripts/tests/test_switch_env.py` -- sandboxed unittest; extend it.
- `deploy.sh:96-103` folders, `:112-116` collectstatic, `:129-160` backups, `:222-255` update, `full_backup`.
- `scripts/benchmark_dashboard.py` -- nothing references it; `dashboard` uses `get_scoped_institution`.
- `DEPLOYMENT.md:161-163,231-232,254-284,455-467` -- cPanel layout, sample, folders, permissions, cleanup paths.

## Tasks & Acceptance

**Execution:**
- [x] `ndas/settings.py` -- reject placeholder keys when `DEBUG=False`; read `SECURE_HSTS_SECONDS` (default 3600), 0 in DEBUG.
- [x] `ndas/tests/test_production_settings.py` -- new; import settings in a subprocess with env overrides for the F-029, F-212 and F-076 rows, plus template checks: every production profile has a rejected `SECRET_KEY`, a placeholder password, `DEBUG=False`, no `public_html` in `MEDIA_ROOT`, HSTS subdomains/preload False.
- [x] `env files/*` -- placeholder password; `MEDIA_ROOT` at `<app root>/media/`; demo `DEBUG=False`, `LOG_LEVEL=INFO`; `SECURE_HSTS_SECONDS=3600` with raise-later advice; fix permission notes; update README.
- [x] `scripts/switch_env.py` and its test -- create private files as 0600 and folder as 0700; correct the media reminder; say the app will not start until `SECRET_KEY` is set.
- [x] `deploy.sh` -- `umask 077`; one function that sets 0700 on `logs`, `media`, `backups` and 0600 on `.env`, the SQLite database and existing backup files, called by setup, update and backup; run `collectstatic` under umask 022.
- [x] `scripts/benchmark_dashboard.py` -- refuse when `DEBUG=False` before any write; run data and benchmark in a transaction that always rolls back; unusable password.
- [x] `DEPLOYMENT.md` -- media outside `public_html`, private permissions, HSTS ramp, and an "existing site" section: check exposure logged out, move files, change `.env`, restart, re-check, remove the old folder; warn to check each server's `SECRET_KEY` before deploying, and that changing it logs everyone out and voids open reset links.

**Acceptance Criteria:**
- WHEN a cPanel profile or guide step is followed, the system shall keep `MEDIA_ROOT` outside `public_html`.
- WHEN `deploy.sh setup` or `update` finishes, static files shall be world-readable and `media`, `logs`, `backups`, `.env` and the database shall be owner-only.
- WHEN an existing `.env` has no `SECURE_HSTS_SECONDS`, the app shall start.

## Implementation Notes

## Plan Change Log

## Review Triage Log

| # | Location | Finding | Verdict | Route | Evidence |
|---|----------|---------|---------|-------|----------|
| 1 | `deploy.sh` `secure_private_files` | `.env` at 0600 can stop a service that runs as another user | medium | patch | `DEPLOYMENT.md` 2.5 runs Gunicorn as `www-data`, 2.3 makes the deploying user the owner; a 0640 `.env` becomes 0600 and is unreadable at the next restart. Owner-only is this plan's criterion, so the fix is a warning before the restart prompt. |
| 2 | `deploy.sh` success message | Says media is owner-only when `MEDIA_ROOT` is elsewhere | medium | patch | Only `./media` is touched, while `ndas/settings.py` reads `MEDIA_ROOT` from `.env`; false on a site not yet moved. |
| 3 | `deploy.sh`, `DEPLOYMENT.md` 1.5 | Old `.env_backups/` stay readable | medium | patch | Neither file mentions the folder; `switch_env.py` fixes only the folder mode, and only on its next run. |
| 4 | `deploy.sh`, `DEPLOYMENT.md` 1.5 | `private_reports/` not covered | medium | patch | Holds patient reports; 1.8.2 says default permissions may expose it. |
| 5 | `DEPLOYMENT.md` 1.6.3 | No step to change the leaked mail password | medium | patch | Only log rotation matches "rotat"; sites switched from the old template may still use it. |
| 6 | `DEPLOYMENT.md` 1.6.3 step 3 | "Make a backup" misses the files being moved | medium | patch | `backup_media` archives only `./media`, which is empty at that step. |
| 7 | `DEPLOYMENT.md` 1.6.3 step 2 | Key check misses spaces around the name | medium | patch | decouple strips both name and value, so `SECRET_KEY = ...` is valid but not matched by `^SECRET_KEY=`. |
| 8 | `deferred-work.md` F-212 | Entry is out of date | false | reject | Its open action, checking whether a server still uses the key, has not been done. |
| 9 | `scripts/tests/test_switch_env.py` | F-074a is skipped on Windows | low | reject | True on Windows, but all 15 tests ran and passed on Linux (WSL) in this build. |

## Design Notes

Media goes in `<app root>/media/` because it matches the `BASE_DIR / 'media'` default, is gitignored, and is the folder `deploy.sh backup` already archives.

Match keys by lower-case marker text (`change-this`, `change-in-production`, `your-secret-key`, `generated-secret-key`, `not-for-production`), not exact values, so new template variants are caught. A generated 50-character key will not contain these.

Match the development key by its SHA-256 digest in settings, so the key is not copied into code. Leave it in the development template; the test reads it from there.

`umask 077` alone would create static folders as 0700 and break the site's styling, hence the 022 subshell.

## Verification

**Commands:**
- `venv/Scripts/python.exe -m unittest scripts.tests.test_switch_env` -- expected: OK
- `venv/Scripts/python.exe manage.py test ndas --noinput` -- expected: OK
- `bash -n deploy.sh` -- expected: exit 0
- `git grep -n "MEDIA_ROOT=.*public_html"` -- expected: only the review report and records

**Manual checks (if no CLI):**
- Run the benchmark against a scratch migrated SQLite database; row counts are unchanged afterwards.
