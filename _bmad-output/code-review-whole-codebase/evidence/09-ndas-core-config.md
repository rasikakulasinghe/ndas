# 09 - ndas core, config, deployment, docs (audit, two-pass)

All paths are relative to the review root. "Reproduced" means a small standalone Python snippet using the venv libraries, not the app or its tests.

## Security and patient-data exposure

- **cPanel profiles put `MEDIA_ROOT` inside the Apache document root, so patient files bypass every access check**
  - Where: `env files/.env.production.live.example:67`, `.env.production.demo.example:67`, `.env.production.example:65`, `.env.README.md:326`; `DEPLOYMENT.md:161-163, 232, 260, 282, 322-324`.
  - Trigger: deploy with a cPanel profile, upload a video or attachment, then request `/media/<slug>/videos/<name>` with no session.
  - Outcome: Apache serves files that exist under the document root before Passenger is reached. `institution.views.protected_media_view` (login, institution isolation, infected-file 403) never runs. `chmod -R 755` on the media folder makes them readable.
  - Evidence: `MEDIA_ROOT=/home/.../public_html/ndas.lk/media/`. The guide relies on Apache doing exactly this for static files (`STATIC_ROOT` "must point at THIS domain's own `public_html/<domain>/static/`", otherwise a path "Apache never serves"). It also claims "Every `/media/<path>` request goes through `protected_media_view`" (`DEPLOYMENT.md:322`), and warns against exactly this exposure for Nginx only. This breaks architecture rule AD-104 ("All media passes through an authorizing view").
  - Cannot verify statically: the live servers' real `MEDIA_ROOT` and Apache config. Check with a logged-out request for a known file.
  - Fix: move `MEDIA_ROOT` outside `public_html` in all profiles and docs, move existing files, and use 700/750 permissions. Consider a startup check.

- **What looks like a real mailbox password is committed in a tracked template**
  - Where: `env files/.env.production.example:93` (value not reproduced here).
  - Trigger: anyone with repository access reads the file. The other profiles use `CHANGE-THIS`; this one holds a personal-looking literal next to a real host and mailbox (`:86, :92`).
  - Outcome: possible mailbox takeover, including password-reset mail; `switch_env.py production` also installs it into `.env`.
  - Fix: rotate the password wherever it is used, replace it with a placeholder, and treat git history as exposed.

- **The development template's `SECRET_KEY` was also used in committed real config files**
  - Where: `env files/.env.development.example:5` (value not reproduced).
  - Evidence: `git log -S<key> --name-only` shows the same key added or removed in `.env` (2 commits) and `.env.production.example` (2 commits).
  - Trigger: a server or `.env` still using that key. Anyone with the repository could then forge password-reset tokens and signed data.
  - Cannot verify statically: whether any current `.env` still uses it (`.env` was not opened, per the brief).
  - Fix: rotate the key on every server, and put an obvious dummy value in the template.

- **The public demo profile runs with `DEBUG=True`**
  - Where: `env files/.env.production.demo.example:30-32, 148-151`; contradicts `ndas/settings.py:255-257` and `.env.README.md:97, 412-415`.
  - Trigger: `switch_env.py production-demo`, then any unhandled error on demo.ndas.lk.
  - Outcome: tracebacks show source, local variables (patient objects) and settings to visitors. `settings.py:223-225` also forces the console email backend, so the profile's SMTP and verification settings do nothing; HSTS becomes 0. With `LOG_LEVEL=DEBUG`, `django.db.backends` writes SQL with its parameters to `logs/django.log`.
  - Evidence: settings.py says a public site "(e.g. demo.ndas.lk) can run DEBUG=False (no stack traces/source shown to visitors)"; the profile says "intentionally runs with DEBUG=True so visitors/testers see full stack traces".
  - Fix: `DEBUG=False` with a suitable `LOG_LEVEL`.

- **Placeholder `SECRET_KEY` values are accepted in production**
  - Where: `ndas/settings.py:12`; placeholders in every `.env*.example`; `scripts/switch_env.py:231-267`.
  - Trigger: run `switch_env.py production-live` on a configured server (it overwrites `.env` with the template) or skip the manual edit.
  - Outcome: the app starts normally with a key that is in the repository. Password-reset tokens and signed data become forgeable. The script prints a reminder only.
  - Fix: with `DEBUG=False`, raise `ImproperlyConfigured` for known placeholder keys.

- **`.env` backups and new `.env` files get default permissions**
  - Where: `scripts/switch_env.py:156, 165, 232`.
  - Trigger: run it on shared hosting with umask 022.
  - Outcome: `.env_backups/*.bak` (real secrets) and a newly created `.env` are 0644, because `shutil.copyfile` does not copy the mode. This defeats the documented `chmod 600 .env`.
  - Fix: create the folder as 0700 and `os.chmod(path, 0o600)` on both files.

- **`deploy.sh` and the docs make database copies world-readable**
  - Where: `deploy.sh:101-104, 139, 154`; `DEPLOYMENT.md:280, 283`; `.env.production.example:42, 212`.
  - Trigger: `deploy.sh setup` then `backup`.
  - Outcome: `logs`, `media` and `backups` are 755 and database/media copies use the umask; the docs set `db.sqlite3` to 644. Other accounts on a shared host may read them, depending on home-directory permissions.
  - Fix: `umask 077`, 700 for those folders, 600 for the database.

- **`benchmark_dashboard.py` creates a superuser with a fixed password in the configured database**
  - Where: `scripts/benchmark_dashboard.py:34-44, 48-83, 207`.
  - Trigger: run the script where `.env` points at a real database.
  - Outcome: a permanent superuser whose password is in the repository, plus up to 100 `BENCH-` patients that affect counts and reports. Nothing cleans up and nothing checks the environment.
  - Fix: use a throwaway test database or a rolled-back transaction, with an unusable password, and refuse to run when `DEBUG=False`.

- **HSTS is fixed at one year and the profiles add subdomains and preload**
  - Where: `ndas/settings.py:402`; `.env.production.live.example:113-114` and the other production profiles.
  - Trigger: the first HTTPS visit to `ndas.lk`.
  - Outcome: browsers force HTTPS for a year on every `*.ndas.lk` host, including demo and mail names. `SECURE_HSTS_SECONDS` is not read from `.env`, so the documented "test HTTPS before enabling HSTS" step cannot be followed.
  - Fix: `config('SECURE_HSTS_SECONDS', ...)` with a small starting value; default subdomains and preload to False in the templates.

- **`SECURE_PROXY_SSL_HEADER=True` in the cPanel profiles trusts a header the client may control**
  - Where: `.env.production.live.example:111`, `.demo.example:111`, `.env.production.example:113`; `ndas/settings.py:375`.
  - Trigger: send `X-Forwarded-Proto: https` over HTTP when no front proxy overwrites it.
  - Outcome: Django treats the request as secure and skips the HTTPS redirect.
  - Cannot verify statically: whether the host has a proxy that overwrites this header.
  - Fix: enable only where a proxy is confirmed to overwrite it, and say so in the template.

## Clinical data correctness

- **`calculate_age_string` drops whole weeks from the age**
  - Where: `ndas/custom_codes/custom_methods.py:640-649`; used by `video/models.py:246-255` (`age_on_recording`, format "medical").
  - Trigger: age of 1 month and 17 days, e.g. born 2023-01-01, recorded 2023-02-18 (arithmetic reproduced: months=1, weeks=2, days=3).
  - Outcome: returns "1 month and 3 days", 14 days short. Happens for any age of 1-11 months where the remaining days are over 7 and not a multiple of 7.
  - Evidence: `weeks, days = divmod(rd.days, 7)` ... `return f"{plural(months, 'month')} and {plural(days, 'day')}"` with `weeks` unused.
  - Tests: `ndas/tests/test_custom_methods.py` checks 11-month cases only with `startswith("11 months")`, so it misses this.
  - Fix: include the weeks, or print `rd.days`; add an exact-value test.

- **The sanitizers delete clinical text between `<` and `>`**
  - Where: `ndas/custom_codes/validators.py:88`; `ndas/custom_codes/sanitization.py:114-120, 163`. Callers: `problemlist/forms.py:77-97, 185`, `referral/forms.py:89`, `patients/forms.py:564, 776`, `video/forms.py:200`.
  - Trigger: enter `CRP <ULN, WBC >11` in a problem, referral message or resuscitation note.
  - Outcome: stored as `CRP 11`, a false lab value, with no warning. Reproduced for both the regex and `bleach.clean(strip=True)`.
  - Tests: `test_validators_sanitization.py` covers `<LLN` only without a later `>`.
  - Fix: templates autoescape, so store plain text unchanged; or strip only known HTML tag names. At least reject input that would be altered.

- **HTML entities are stored in plain-text fields and shown literally**
  - Where: `ndas/custom_codes/sanitization.py:163` (`sanitize_plain_text`), `:114` (`sanitize_html`). Callers: names, addresses and notes in `users/forms.py:67-102, 275-315`, titles in `patients/forms.py:768` and `video/forms.py:182`, descriptions and `resustn_note`.
  - Trigger: title `Smith & Sons`, or note `SpO2 <92%`.
  - Outcome: stored as `Smith &amp; Sons` / `SpO2 &lt;92%` (reproduced). Templates autoescape again (e.g. `templates/attachment/view.html:167`), so users see `&amp;`. Formatting tags that `sanitize_html` keeps also display as literal tags; no template renders these fields as safe HTML.
  - Fix: unescape after cleaning for plain-text fields, and treat the description/note fields as plain text.

- **Dashboard diagnosis charts count assessments, not patients**
  - Where: `ndas/custom_codes/custom_methods.py:89, 104-106`.
  - Trigger: one patient with two abnormal GMAs.
  - Outcome: counted twice, although the code calls the value `patient_count` and "patient counts".
  - Fix: `Count('patient', distinct=True)` and `.values('patient').distinct().count()`.

- **The "Admissions" chart plots birth dates**
  - Where: `ndas/custom_codes/custom_methods.py:161-187`; `templates/patients/index.html:145`.
  - Trigger: register a one-year-old today: not on the chart. The cut-off is also 150 days back, so the first month is partial.
  - Evidence: `.filter(dob_tob__gte=five_months_ago).annotate(month=TruncMonth('dob_tob'))`.
  - Fix: use the registration date, or rename the chart to births; start at the first of a month.

- **Gestation of 43-44 weeks cannot be entered**
  - Where: `ndas/custom_codes/choice.py:62-86` stops at 42; `validators.py:601-604`, the help text at `patients/models.py:209` and `CLAUDE.md` all say 20-44.
  - Fix: add 43 and 44, or correct the stated range.

## Middleware, errors and logging

- **`SecurityHeadersValidationMiddleware` runs too early and always reports missing headers**
  - Where: `ndas/settings.py:62-64`; `ndas/custom_codes/security_middleware.py:135-153`.
  - Trigger: any HTML page outside `/admin/` with `DEBUG=False`.
  - Outcome: appended last, so its `process_response` runs first, before the outer CSP, X-Frame-Options and SecurityMiddleware layers add their headers. Every normal page logs a false "Security headers missing" warning, and a genuine gap cannot be told apart.
  - Fix: place it first in `MIDDLEWARE` (needs a decision, as the documented order is fixed) or replace it with a test. `request.user` must then be read with `getattr`.

- **The 429 page renders empty**
  - Where: `templates/errors/rate_limited.html:6` via `ndas/views.py:25`; `templates/src/basic_plane.html:44` defines only `title, extra_css, body_class, mainbody, extra_js`.
  - Trigger: exceed any rate limit.
  - Outcome: the template fills `{% block content %}`, which the parent does not have, so the message is never shown. Its text is also about login attempts only, though the handler serves every endpoint.
  - Fix: use `{% block mainbody %}`; reword; add a test asserting the message.

- **`handle_view_errors` turns 404s and rate limits into redirects**
  - Where: `ndas/custom_codes/error_handlers.py:105-127`.
  - Trigger A: open `patient_edit` for a missing or other-institution id. `get_object_or_404` raises `Http404`, which is not an `ObjectDoesNotExist`, so `except Exception` logs a full traceback and redirects with 302. `backup/views.py:606-614` documents this and works around it.
  - Trigger B: exceed the limit on `patient_add`, `patient_edit` or `patient_delete` (`patients/views.py:282, 460, 601`), where this decorator is outside `@ratelimit`. `Ratelimited` subclasses `PermissionDenied`, so the user is sent home with "Error adding patient" instead of a 429.
  - Trigger C: `PermissionDenied` from `get_scoped_institution` is swallowed the same way, which `AGENTS.md` forbids.
  - Fix: re-raise `Http404` and `PermissionDenied` before the generic handlers.

- **Every `django.*` log record is written twice**
  - Where: `ndas/settings.py:323-336`.
  - Trigger: any `django.request` or `django.db.backends` record.
  - Outcome: `django` has the `file` handler and `propagate: True`, and root has the same handler. Root's `WARNING` level does not filter propagated records, so each line is duplicated in `django.log`.
  - Fix: `'propagate': False` on `django`.

- **`LOG_LEVEL` does not affect application loggers**
  - Where: `ndas/settings.py:255-258, 323-328`.
  - Trigger: set `LOG_LEVEL=DEBUG` or `INFO`; app `logger.info(...)` calls (patients, video, backup, institution) still go nowhere.
  - Evidence: root is fixed at `'level': 'WARNING'`, while the comment promises verbose detail for troubleshooting.
  - Fix: configure the project's app loggers with `LOG_LEVEL`.

- **Log rotation is unsafe with several processes and conflicts with the documented logrotate**
  - Where: `ndas/settings.py:298-313`; `DEPLOYMENT.md` "Performance Optimization" logrotate block and Gunicorn unit (`:646-666`, 3 workers).
  - Trigger: `django.log` or `security.log` reaches 15 MB, or logrotate runs.
  - Outcome: several workers and detached commands each roll the same file, which can lose security-log lines. Logrotate also renames files that workers hold open, and its `systemctl reload ndas` fails because the unit has no `ExecReload`.
  - Fix: use `WatchedFileHandler` with logrotate, or log to stdout/journald; add `ExecReload`.

- **The 500 handler can itself fail**
  - Where: `ndas/views.py:13-17`; `institution/context_processors.py:24`.
  - Trigger: database unavailable, or an exception before `AuthenticationMiddleware` runs.
  - Outcome: `render(request, ...)` runs all context processors, and `request.user.is_authenticated` queries the database or is missing. The handler raises and the user gets a bare server error.
  - Fix: render `500.html` without a request context.

- **`PERMISSIONS_POLICY` has no effect**
  - Where: `ndas/settings.py:29, 418-427`.
  - Evidence: `django_permissions_policy` is in `INSTALLED_APPS`, but its `PermissionsPolicyMiddleware` is not in `MIDDLEWARE`. The header actually sent is a different hard-coded list in `security_middleware.py:67-78`, without `display-capture` or `fullscreen`.
  - Fix: keep one source: add the middleware, or drop the setting and package.

- **`djrichtextfield` is routed but not installed as an app**
  - Where: `ndas/urls.py:20`; `ndas/settings.py:20-40`.
  - Trigger: `GET /djrichtextfield/init.js` (no login needed).
  - Outcome: `djrichtextfield/init.js` is a package template and `APP_DIRS` searches installed apps only, so it should raise `TemplateDoesNotExist` (500). The admin forms for Help and ReportTemplate load this script, so their rich-text editor does not start.
  - Cannot verify statically: confirm with one request.
  - Fix: install and configure the app, or replace the fields with `TextField` and drop the route.

## Uploads and deletion

- **Genuine `.doc` files are likely to be rejected**
  - Where: `ndas/custom_codes/validators.py:419, 452-454, 476`.
  - Trigger: upload a legacy Word file.
  - Outcome: only the first 2 KB is sniffed. A synthetic OLE header of that size returned `application/CDFV2` (reproduced), which is not in the allowed list, so the user is told the file is corrupted or mislabelled. Text notes that resemble code are also refused: `text/x-python` and `text/x-c` were returned for `.txt`-style content.
  - Cannot verify statically: test with real `.doc` samples.
  - Fix: accept `application/CDFV2` and `application/x-ole-storage` for `.doc`, and any `text/*` for `.txt`; add tests.

- **Content checks switch off silently without libmagic, which no deployment guide mentions**
  - Where: `ndas/custom_codes/validators.py:442-448, 472-474`; `requirements.txt:57-61`; `DEPLOYMENT.md:514` and `.env.production.postgresql.example:271`.
  - Trigger: a Linux host without the system libmagic.
  - Outcome: `import magic` raises `ImportError`, the check returns True, and a renamed executable is accepted. Only an error log line per upload shows it.
  - Evidence: `requirements.txt` says Linux relies on "the system libmagic"; `DEPLOYMENT.md` never mentions it.
  - Fix: add `libmagic1` to the install steps and a Django system check that fails in production.

- **The patient delete dialog leaves out assessments**
  - Where: `ndas/custom_codes/delete_helpers.py:216, 223-224`.
  - Trigger: open the delete dialog for a patient with GMA, HINE, DA, CDIC or GPA records.
  - Outcome: `Patient` has no `assessments` relation; the real names are `gm_assessments`, `hine_assessments`, `developmental_assessments`, `cdic_records` and `gpa_assessments`. `hasattr` is False, the count is 0, and the user is not told that these records will be deleted.
  - Fix: count the real relations; add a test.

- **Other stale names in the delete helpers**
  - Where: `ndas/custom_codes/delete_helpers.py:175, 312-313, 307, 364`.
  - `GPARecord` is not a model; the class is `GeneralPaediatricAssessment`, so its fallback redirect is `/`.
  - Attachment details test `entity.file`, but the field is `attachment` (`patients/models.py:1558`), so the file name is never shown.
  - `created_at.strftime(...)` prints UTC, so records created before 05:30 Colombo time show the previous day.
  - Fix: correct both names; use `localtime()`.

## Database and deployment

- **PostgreSQL connections should fail because of the isolation option**
  - Where: `ndas/settings.py:103`.
  - Trigger: any `DB_ENGINE=django.db.backends.postgresql` deployment.
  - Outcome: the server splits the `options` string on spaces and honours backslash escapes, not quotes. `-c default_transaction_isolation="read committed"` becomes two arguments and the connection is refused.
  - Cannot verify statically: needs one connection to a PostgreSQL server.
  - Fix: remove the option (`read committed` is the default) or write `read\\ committed`.

- **The advertised MySQL option cannot work**
  - Where: `env files/.env.example:51-58`; `.env.README.md:125-133`; `ndas/settings.py:89-106`.
  - Trigger: set `DB_ENGINE=django.db.backends.mysql`.
  - Outcome: PostgreSQL-only `OPTIONS` (`options: -c ...`) go to every engine. The commented `DB_ENGINE=...sqlite3` hint in `.env.development.example:20` likewise fails, because `DB_USER` is then required.
  - Fix: remove those options from the docs, or set `OPTIONS` per engine.

- **PostgreSQL 15+ setup steps do not let the app create tables**
  - Where: `DEPLOYMENT.md:529-534`; `.env.production.postgresql.example:54-59`.
  - Trigger: follow the steps on a current Ubuntu, then `migrate`.
  - Outcome: "permission denied for schema public", since database-level `GRANT ALL` no longer includes it.
  - Fix: `CREATE DATABASE ndas_production OWNER ndas_user;`.

- **The Nginx example in the PostgreSQL profile makes `/media/` redirect forever**
  - Where: `env files/.env.production.postgresql.example:345-349`, with `:153-154`.
  - Trigger: use that Nginx block over HTTPS and open any video or attachment.
  - Outcome: the `/media/` location does not send `X-Forwarded-Proto`, so Django sees HTTP and `SECURE_SSL_REDIRECT` redirects to the same URL. `DEPLOYMENT.md` 2.6 has the header.
  - Fix: add `proxy_set_header X-Forwarded-Proto $scheme;`, or keep only the `DEPLOYMENT.md` copy.

- **The VPS steps leave the service unable to start**
  - Where: `DEPLOYMENT.md:549-567, 634-664`; `.env.production.postgresql.example:275-321`.
  - Trigger: follow 2.3 to 2.5 as written.
  - Outcome: `/opt/ndas` belongs to the deploying user and `.env` is 600, but Gunicorn runs as `www-data`. It cannot read `.env` or create `/opt/ndas/ndas.sock`. In-app backup also cannot create `/opt/ndas/backups`. In `DEPLOYMENT.md:637`, `chown /opt/ndas/media` targets a folder these steps never create.
  - Fix: `chgrp www-data .env` with 640, use a `RuntimeDirectory` socket, and create writable `backups` and `restore_uploads`.

- **The PostgreSQL profile requires Redis but does not install its client**
  - Where: `.env.production.postgresql.example:136, 284`; `requirements.txt`.
  - Trigger: follow that file's own guide.
  - Outcome: `REDIS_URL` is set, only `gunicorn psycopg2-binary` are installed, and the first cache access raises `ModuleNotFoundError`. `DEPLOYMENT.md:562` does include `redis`.
  - Fix: add `redis` there, and pin the server-only packages in a `requirements-production.txt`.

- **`requirements.txt` does not install on Python 3.10**
  - Where: `requirements.txt` (`numpy==2.3.2`); `DEPLOYMENT.md:22, 201`; `.env.production.example:231`.
  - Trigger: `pip install -r requirements.txt` on the documented minimum.
  - Outcome: numpy 2.3.2 declares `Requires-Python: >=3.11`, so the install aborts. The template even says "Python version: 3.9 or higher".
  - Fix: document 3.11+, or pin an older numpy.

- **Unused and old pins are installed in production**
  - Where: `requirements.txt`.
  - Evidence: no application import found for `cryptography==40.0.2`, `urllib3==2.0.2`, `certifi==2022.12.7`, `playwright`, `black`, `autopep8` or the Celery helper packages.
  - Outcome: larger attack surface and old releases that dependency scanners are likely to flag. I did not run a vulnerability scan.
  - Fix: remove unused pins, split development tools into their own file, then run `pip-audit`.

- **`deploy.sh` can report a backup it did not make, then migrate**
  - Where: `deploy.sh:131-159, 217-259`.
  - Trigger A: PostgreSQL. It prints a command to run manually, then "All backups created", or in `update` goes straight on to `migrate`.
  - Trigger B: a leftover `db.sqlite3` on a PostgreSQL server is copied instead and reported as success.
  - Trigger C: `MEDIA_ROOT` outside the repo, as in every production profile. Only `./media` is archived, so uploads are skipped.
  - Trigger D: `update` before `backups/` exists: `cp` fails and `set -e` stops the script.
  - A plain `cp` of a live SQLite file can also be inconsistent; `DEPLOYMENT.md` correctly uses `.backup`.
  - Fix: read engine and `MEDIA_ROOT` from settings, use `pg_dump` / `sqlite3 .backup`, and stop on failure.

- **`deploy.sh restore` is advertised but missing**
  - Where: `deploy.sh:17, 272` against the `case` at `:290-320`.
  - Outcome: "Unknown command: restore", found when a restore is needed.
  - Fix: implement it or remove it from the help.

- **A template schedules backups with a command that does not exist**
  - Where: `.env.production.example:226` (`manage.py backup_database`); also `.env.production.postgresql.example:226` (`manage.py compress`).
  - Outcome: the cron job fails every night and no backup exists. `DEPLOYMENT.md:371-377` already warns about this command.
  - Fix: replace it with the `.backup` cron line.

- **Copy commands use the wrong path**
  - Where: `DEPLOYMENT.md:212, 565`; `deploy.sh:64-65`; `.env.README.md:67, 72, 78`; `.env.production.postgresql.example:287`.
  - Outcome: `cp .env.production.example .env` fails from the project root; the files are in `env files/`.
  - Fix: use `scripts/switch_env.py <mode>` throughout.

- **The demo and live profiles repeat the instruction behind the 2026-09-06 outage**
  - Where: `.env.production.demo.example:18, 197-198`; `.env.production.live.example:19, 194-195`.
  - Evidence: "pointing INTERP at this app root's own venv interpreter", while `passenger_wsgi.py.example` and `DEPLOYMENT.md:295-311` say never to do this.
  - Fix: say to copy the example unchanged, or let `switch_env.py` do it.

## Settings and documentation drift

- **Many documented `.env` settings are never read**
  - Where: all `env files/.env*.example`; `.env.README.md:242-254`.
  - Names: `MAX_UPLOAD_SIZE`, `ALLOWED_VIDEO_EXTENSIONS`, `ALLOWED_IMAGE_EXTENSIONS`, `ALLOWED_DOCUMENT_EXTENSIONS`, `COMPRESS_*`, `SENTRY_DSN`, `BACKUP_PATH`, `BACKUP_RETENTION_DAYS`, `DB_BACKUP_*`, `USE_SSL_PROXY`, `SESSION_COOKIE_HTTPONLY`, `SESSION_EXPIRE_AT_BROWSER_CLOSE`, `CSRF_COOKIE_HTTPONLY`.
  - Outcome: an administrator believes backups, error tracking or upload limits are configured when nothing happens. The lists also advertise `wmv`, which uploads refuse.
  - Fix: delete them, or mark them clearly as not read by the app.

- **Settings that are read are missing from the profiles**
  - Where: `ndas/settings.py:214-216, 454`.
  - Names: `MULTI_INSTITUTION_ENABLED`, `DEFAULT_INSTITUTION_NAME`, `DEFAULT_INSTITUTION_SLUG`, `RESTORE_ARCHIVE_MAX_SIZE` appear in no profile. `CLIENT_IP_META_KEY` is in two of six. `AGENTS.md` requires each setting in the profiles.
  - Fix: add them with short comments.

- **`CLAUDE.md` gives a wrong field name in its critical list**
  - Where: `CLAUDE.md`, "Patient Model Fields": `patient.hc  # NOT head_circumference`.
  - Evidence: the field is `ofc` (`patients/models.py:289`); there is no `hc`. Following the guide raises `AttributeError` or `FieldError`.
  - Fix: change it to `patient.ofc`. Also align the birth-weight help text (300-8000, `patients/models.py:280`) with the 200-8000 validator.

- **`DEPLOYMENT.md` warnings about tracked files are out of date**
  - Where: `DEPLOYMENT.md:181-191`.
  - Evidence: `git ls-files` lists none of `db.sqlite3`, `db backup/` or `passenger_wsgi.py`. History still has commits touching `db.sqlite3` (152) and `.env` (17), so the history-scrub advice still stands.
  - Fix: update the text; keep the history cleanup and secret rotation as open tasks.

- **The environment README omits two modes and has other stale notes**
  - Where: `.env.README.md:16-34, 82-89` lacks `production-demo` and `production-live`. `DEPLOYMENT.md:457` says most report files are not deleted automatically, but `:396-397` schedules `purge_report_files`.
  - Fix: document both modes; correct the retention note.

- **Dead or misleading code in the core package**
  - `ndas/settings.py:532-533`: `USE_ETAGS` and `USE_L10N` no longer exist in Django 5.2. `:442-443, 472-476`: unused settings.
  - `ndas/settings.py:547-549`: `security.W019` is the X-Frame-Options check, not an SSL one, so the comment is wrong and a future weakening would be hidden.
  - No callers found: `log_and_suppress`, `estimateCompressionSize`, `validateVideoMetadata` (always passes), `getFileType`, `sanitize_sql_like_pattern`, `sanitize_search_query`.
  - Two different `sanitize_filename` functions exist (`validators.py:122`, `sanitization.py:175`) and both are used for uploads.
  - Fix: remove dead code and keep one `sanitize_filename`.

## Audit script and tests

- **`security_audit.py` reports insecure settings as passed**
  - Where: `scripts/security_audit.py:74-104, 112, 129-131, 200, 207, 224-229, 280`.
  - Cookie checks are inverted: `'✅' if not settings.DEBUG or CSRF_COOKIE_SECURE` passes in production even when the cookie is insecure.
  - `check --deploy` writes warnings to stderr and exits 0, but the script searches only stdout, so it reports PASSED with 0 issues. Test counts are read from stdout too, while the test runner reports on stderr.
  - `SECURE_BROWSER_XSS_FILTER` is no longer a Django setting, so it always fails.
  - It runs bare `python` and `test` without `--noinput`, both of which `AGENTS.md` forbids. Writing emoji with the default Windows encoding is likely to raise `UnicodeEncodeError`.
  - Fix: correct the conditions, read both streams, use `sys.executable`, `--noinput` and UTF-8, or delete the script.

- **Tests that cannot fail or never run**
  - `tests/test_security.py:242-267`: the login rate-limit test has no assertion; it prints a warning when limiting does not work.
  - `tests/test_security.py:400-418`: `suite()` imports `django.test.TestSuite`, which does not exist.
  - `ndas/tests/test_remaining_findings.py`: `test_ratelimit_middleware_is_last_before_production_only_middleware` checks membership only, not order.
  - `scripts/tests/` has no `__init__.py`, so a bare `manage.py test` does not discover the `switch_env` tests.
  - Not covered: the 429 page content, `handle_view_errors` with `Http404`, the header-validation middleware, and patient delete warnings.
  - Fix: assert a 429, delete `suite()`, assert the order, and add the missing tests.

## Checks not completed

- The `git log -S` search ran with rename detection reduced, so its file list may be incomplete.
- No hook or permission check refused a command.

Checked: ndas/custom_codes/{Custom_abstract_class,choice,custom_methods,delete_helpers,detached,error_handlers,ndas_enums,sanitization,security_middleware,validators}.py; ndas/{__init__,asgi,settings,urls,views,wsgi}.py; ndas/templatetags/{__init__,delete_modal_tags,page_header_tags}.py; ndas/tests/{__init__,test_attachment_validators,test_custom_methods,test_delete_helpers,test_logging_settings,test_page_header_tags,test_remaining_findings,test_sanitization,test_validators_sanitization}.py; AGENTS.md; CLAUDE.md; DEPLOYMENT.md; deploy.sh; manage.py; passenger_wsgi.py.example; requirements.txt; env files/{.env.README.md,.env.development.example,.env.example,.env.production.demo.example,.env.production.example,.env.production.live.example,.env.production.postgresql.example}; scripts/{benchmark_dashboard,security_audit,switch_env}.py; scripts/tests/test_switch_env.py; tests/{__init__,test_integration,test_security}.py. Key dependencies, in part: institution/{middleware,managers,context_processors,views}.py, users/middleware.py, patients/{models,views,forms,urls,admin}.py, video/models.py, backup/views.py, templates/{src/basic_plane,errors/rate_limited,500,attachment/view,patients/index}.html, and the installed django_ratelimit, django_permissions_policy and djrichtextfield packages. Rule files: AGENTS.md, CLAUDE.md, DEPLOYMENT.md, requirements.txt; decisions AD-101 to AD-114 of _bmad-output/arch-spine-ndas/arch-spine-ndas.md; only the start of .bmad-loop/policy.toml.
