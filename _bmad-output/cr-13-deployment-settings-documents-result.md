---
title: "CR-13 Deployment, settings and documents"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "8de91e3b1803a42c3acd9ebf2fa2416b3208e54e"
---

# CR-13 Deployment, settings and documents: result

All 8 fixes are done. F-072 and F-073 were already in `8de91e3`. F-211 (deferred before) is fixed too, because no PostgreSQL step can work without it. There is no migration.

**On deploy:** run `pip install -r requirements.txt` on each cPanel site (new versions of bleach, Brotli, sqlparse, tqdm and python-dotenv). On a VPS use `requirements-vps.txt`, and on a developer's computer `requirements-dev.txt`.

## Verification & AC Proof

Document tests are in `ndas/tests/test_deployment_docs.py`. They failed on the old files. "Linux" is a run of the guide's steps in a throwaway folder on Ubuntu 26.04 with Python 3.11, PostgreSQL 18 and the user `www-data`.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-072, F-073 | Commit `8de91e3` | `scripts/tests/test_deploy_backup.py` | pass |
| F-180 table rights | `DEPLOYMENT.md` 2.2 | Old grant and new owner on PostgreSQL 18 | Old: `CREATE TABLE` refused. New: all migrations apply |
| F-180 file owners, socket | `DEPLOYMENT.md` 2.3 to 2.5 | Linux: `check`, `migrate`, `collectstatic` and Gunicorn as `www-data`; `systemd-analyze verify` on the unit | pass. With `.env` at 600 the app cannot start, as reported |
| F-180 Redis client | `requirements-vps.txt` | Installed on Linux, Python 3.11 | pass |
| F-180 `/media/` loop | Second Nginx copy removed from the PostgreSQL profile | Linux: request with and without `X-Forwarded-Proto`; `test_every_nginx_proxy_sends_the_scheme` | Without: redirects to itself. With: login page |
| F-181 | `requirements.txt`, `requirements-vps.txt`, `requirements-dev.txt` | Resolved for Linux and Windows, 3.11 and 3.13; `pip-audit` | Installs on 3.11. Only Pillow is still reported (see below) |
| F-182 | `.env.production.demo.example`, `.env.production.live.example` | `test_profiles_do_not_ask_for_an_interpreter_in_passenger_wsgi` | pass |
| F-183 | `scripts/security_audit.py` deleted | No file used it | - |
| F-184 | All `env files/`, `.env.README.md` | `SettingNamesTest`: every offered name is read by the app, `.env.example` has every setting | pass |
| F-209 | `CLAUDE.md`, `DEPLOYMENT.md`, `deploy.sh` | `test_copy_commands_name_files_that_exist`, `test_patient_fields_in_the_agent_guide_exist` | pass |
| F-211 | `ndas/settings.py` | Connection to PostgreSQL 18; `test_no_server_options_are_sent` | Old: every connection refused. New: works, isolation is read committed |
| F-215 | No change | Login on PostgreSQL 18 | No fault |

Full suites on Python 3.11 with the new packages: 2,057 Django tests, 10 errors, all in `MediaDenyByDefaultTest`. They are not caused by this change: the test makes several videos with `timezone.now()`, and the clock of Python 3.11 on Windows gives the same time twice. The same module passes on the project's Python 3.13, with and without this change. The 28 script tests pass (2 skipped, Linux only). `makemigrations --check` finds nothing.

## Open: Pillow 11.3.0 has known vulnerabilities

`pip-audit` reports 77 entries for Pillow 11.3.0 (some twice), fixed in 13.0.0. Pillow opens the profile pictures that signed-in users upload (`users/forms.py`). It cannot be updated: `moviepy` 2.2.1, the newest release, accepts only versions below 12. NDAS uses `moviepy` only to read the length and size of a video (`extract_video_metadata()`), so that function could call the FFmpeg program from `imageio-ffmpeg` directly. `moviepy` and NumPy could then be removed.

## Review

Level `low`, inline by the builder. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them. No open findings.

## Rulings

- `security_audit.py` is deleted, not repaired - `deploy.sh check` and the security test suites do the same checks correctly - if wrong, restore it from git.
- The PostgreSQL profile points to `DEPLOYMENT.md` instead of its own copy of the steps - all four faults of F-180 came from two copies that differed.
- VPS backups use `pg_dump` as the `postgres` user - the old cron line asked for a password that cron cannot give.
- `deploy.sh` is documented for cPanel only - it runs as one user, and the VPS app runs as another.

## Known limits

- NOT VERIFIED: Nginx, Certbot, Redis and a started systemd service. They need a real server. Follow Option 2 once on a clean machine.
- NOT VERIFIED: the cPanel sites.
- The history of the repository still holds old secrets and patient data. Cleaning it is a separate decision.
- The help text of the birth weight field says 300-8000 g, but the limit is 200-8000 g. The change needs a migration, so it is not in this story.
