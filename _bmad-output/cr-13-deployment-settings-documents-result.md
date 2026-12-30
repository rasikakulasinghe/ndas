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

**On deploy:** run `pip install -r requirements.txt` on each cPanel site (new versions of Pillow, bleach, Brotli and sqlparse). On a VPS use `requirements-vps.txt`, and on a developer's computer `requirements-dev.txt`.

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

Full suites on the final package set, Python 3.13 (the version of the project): 2,061 Django tests pass. `video`, `users`, `reports`, `ndas` and `patients` were also run on Python 3.11 (the version on cPanel). The 28 script tests pass (2 skipped, Linux only). `makemigrations --check` finds nothing.

An earlier run of all suites on Python 3.11 gave 10 errors in `MediaDenyByDefaultTest` (`institution`). The test makes several videos with `timezone.now()`, and the clock of Python 3.11 on Windows gives the same time twice. The module passes on Python 3.13.

## Follow-up 2026-12-30: `moviepy` replaced, Pillow updated

Pillow 11.3.0 had 77 `pip-audit` entries and opens the profile pictures that users upload. `moviepy` blocked the update. The user asked for the replacement.

| Change | Implementation | Executed test | Observed result |
|---|---|---|---|
| Length and size come from the ffmpeg program of `imageio-ffmpeg` | `extract_video_metadata()` in `ndas/custom_codes/custom_methods.py` | Old and new reader on 15 sample files on Windows; new reader on Linux; `video/tests/test_video_reader.py` | Same results, but for two: the frame rate 29.97 is rounded, and a file that states no length now gives its size |
| A guessed length is removed when the file gives only a size | `store_metadata()` in `video/metadata_jobs.py` | `test_a_guess_goes_when_the_file_gives_only_a_size` | Failed before the fix, passes after it |
| Pillow 13.0.0; `moviepy`, NumPy and 6 helper packages removed | `requirements.txt` | Installed on Python 3.11 and 3.13; resolved for Linux; `pip-audit` | 2 entries left, see below |
| Windows gets only `python-magic-bin`, other systems only `python-magic` | `requirements.txt` | New environments, `import magic` | With both installed by `uv`, the import crashed or hung under Git Bash. Now it works |

`pip-audit` still reports:

- Pillow, CVE-2026-137940: a crash in `ImageMath`. NDAS does not use it.
- bleach 6.4.0, GHSA-g75f-g53v-794x: slow `linkify(parse_email=True)` on long words. The advisory names no fixed version, so `pip-audit` goes on reporting it. Fixed in NDAS: `sanitize_html()` makes no automatic links in a text with a word of more than 1,000 characters (`ndas/custom_codes/sanitization.py`, tests in `LongWordTest`). Email links stay. Turning them off was not enough: the search for web addresses has the same weakness (32,000 characters of `a-a-a-` took 27 s, now less than 0.5 s). The time now grows in proportion to the length: 32,000 characters in words of 990 take up to 1.7 s.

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
