# NDAS AI Agent Instructions

Workflow guidance for AI agents. For project patterns and architecture, see `CLAUDE.md`.

**Last Updated:** 2026-12-29

<!-- Verified 2026-12-25 against 9f30147. -->

## NDAS

Django medical system for patient records, video-based neurodevelopmental assessments, and evaluation workflows. Solo-maintained, single `main` branch, no CI. Architecture and patterns: `CLAUDE.md`.

## Policy

- Never commit `.env` — real config (including `SECRET_KEY`) was committed here before; it's gitignored now, don't re-add it.
- Never commit `db.sqlite3` or `passenger_wsgi.py` — both were tracked here before and `db.sqlite3` may hold patient data; they're gitignored now, don't re-add them (no `git add -f`). For the WSGI entry, edit `passenger_wsgi.py.example` instead.
- Keep `.bmad-loop/policy.toml` at the standard safe defaults `bmad-loop init` wrote — never loosen gates, raise limits or token budgets, or turn on `rollback_on_failure`, auto-sweep, or `max_parallel` > 1 on your own; propose any change to the user instead. Never hand-edit `.bmad-loop/runs/` or `.bmad-loop/cache/` — that is orchestrator state; resolve a paused run with `/bmad-loop-resolve`.

## Where things are

- Adding or changing an app, model, route, permission, background job, shared template or vendored library: read `_bmad-output/arch-spine-ndas/arch-spine-ndas.md` (binding `AD-n` decisions; links to `backend.md`, `data-model.md`, `routes.md`, `frontend.md`) and update the matching file in the same commit.
- Deploying, or a dev server that won't load or ignores `.env`: `DEPLOYMENT.md`. Real OS environment variables silently override `.env`.
- Adding or changing an environment setting: `env files/.env.README.md`, and add it to the `env files/.env*.example` profiles. `ndas/tests/test_deployment_docs.py` fails for a documented name that `ndas/settings.py` does not read.
- Proposals, specs, requirements: use `bmad-agent-pm` (John). Architecture changes: `bmad-agent-architect` (Winston). `bmad-spec`, `bmad-architecture` and OpenSpec no longer exist here.
- Security test suites `video/tests/test_security.py`, `users/tests/test_security.py`, `reports/tests/test_security.py` cover ownership/isolation/rate-limit checks — run them when touching views or permissions in those apps.

## Running and verifying

- Run `manage.py` with `venv/Scripts/python.exe`, not bare `python` — tool shells sometimes lose the activated venv and fall through to a global Python with the wrong Django and no `python-magic`, silently producing wrong test results and migrations.
- Target Django 5.2 (`requirements.txt`: `Django~=5.2.0`); don't use 6.0-only APIs.
- Run one `manage.py test` at a time, always with `--noinput`: the test DB is a real file (`test_db.sqlite3`, set in `ndas/settings.py`), so overlapping runs fail spuriously ("database is locked", NOT NULL errors), and a stale file left by a killed run makes the test runner hang on a prompt. Delete `test_db.sqlite3*` before a run if one exists. The `backup` suite takes ~12–16 min — iterate on single modules. The tests in `scripts/tests` are not part of it: run `venv/Scripts/python.exe -m unittest scripts.tests.test_switch_env scripts.tests.test_deploy_backup`. Do not add an `__init__.py` there: that package would hide the top-level `tests`.
- Test fixtures: `Model.objects.create()` in `setUp()` never goes through a view, so nothing sets `added_by`/`last_edit_by` (see Known pitfalls) — set them manually. Authenticate with `force_login(user)`, not `client.login()`. Test classes that render full templates need `@override_settings(STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})` or they fail on a staticfiles manifest error.

## Conventions that differ from defaults

- Historical/audit FK fields (e.g. `InstitutionSwitchLog.previous_institution_id`) use `IntegerField`, not `ForeignKey(..., on_delete=SET_NULL)` — so the historical ID survives the related record's deletion.
- Decide or show an institution's subscription with `institution.current_subscription_status`, never `subscription_status`: only the first turns `GRACE` into `EXPIRED` after `grace_period_end`.
- Atomic cache ops use `cache.add(key, value, timeout)`, never `cache.get()` + `cache.set()` — the latter race-conditions.
- Bookmark app/model resolution for a `bookmark_type` goes through the shared `Bookmark.MODEL_MAPPING` (`patients/models.py`) — never hardcode an app label per type; a wrong label here silently broke Video-bookmark validation twice via a swallowed exception.
- A superuser-only `ModelForm` field (e.g. `institution` on `AdminUserCreationForm`/`AdminUserEditForm`/`UserSearchForm`) is hidden by `del form.fields['field']` in the view on every GET-render and POST-validate branch — not `required=False` or template-only hiding, which leaves it POST-able by a non-superuser. Pattern: `users/views.py` admin_user_add/admin_user_edit/admin_user_list.
- Attachment uploads verify real (content-sniffed) MIME type against extension, not extension alone — `ndas/custom_codes/validators.py::validate_file_content_matches_extension`, mirroring the existing video-upload check. A new attachment extension needs an entry in `ATTACHMENT_ALLOWED_MIMES` too, or the check silently no-ops for it.

## Known pitfalls

- `added_by`/`last_edit_by` (`UserTrackingMixin`) are plain nullable FKs — nothing auto-populates them: not `UserActivityMiddleware` (it only throttles session-activity timestamps), no signal, no `save()` override. Every create/edit view must set `obj.added_by = request.user` (create) and `obj.last_edit_by = request.user` (create and edit) before `.save()`, or `has_delete_permission()` silently denies the user who created the record and timelines show "Unknown".
- Inline `<script>` tags need `nonce="{{ request.csp_nonce }}"` in DEBUG too, not just production — `unsafe-inline`/`unsafe-eval` are removed from `CSP_SCRIPT_SRC` in both; a script without a nonce silently fails everywhere.
- Read the request's institution with `get_scoped_institution(request)` (`ndas/custom_codes/custom_methods.py`), never `getattr(request, 'institution', None)` — for a non-superuser with `institution_id` set but `request.institution` `None` it raises `PermissionDenied`, which flags a middleware misconfiguration; never swallow it. On `/institution/` pages a super admin may have no active institution (`request.institution` is then `None` or missing), and these views use `_get_admin_institution(request)` (`institution/views.py`). A super admin can change any institution there, whichever one is active, so never use `request.institution` to decide what such a request may touch (see `_institution` in `backup/middleware.py`). `institution_scope()` calls it; with `MULTI_INSTITUTION_ENABLED=False` it returns `request.institution` as is.
- With `MULTI_INSTITUTION_ENABLED=True` (the default), `InstitutionContextMiddleware` logs out any non-superuser whose institution is missing or deactivated and redirects to login; `/media/` returns 403 instead. Non-superuser test users need an active institution (and the patients they open need the same one), or every request is a 302 to `user-login` — which a loose `assertIn(status, [200, 302])` hides.
- `is_staff` only opens Django admin (and skips email verification); accounts made under `/institution/` never get it. Decide rights by role (`is_user_admin` in `users/decorators.py`), institution and `added_by`: everyone may view videos of their institution, but edit/delete only their own uploads. Gate unrestricted access on `is_superuser`.
- Register a clinical model in Django admin with a class from `ndas/custom_codes/admin_mixins.py`, never plain `ModelAdmin`: `/admin/` skips `InstitutionContextMiddleware` and the app views, so institution scope, `added_by` and the file rules apply only there. Videos and attachments cannot be deleted in Django admin.
- Login and failed-login audit rows, `UserSession` rows and `last_login_device` are written by the signal receivers in `users/middleware.py`; a view that logs them too duplicates them. Log admin changes with `UserActivityLog.ADMIN_ACTION`, not `LOGIN_SUCCESS`.
- A view that a page polls must be listed in `BACKGROUND_VIEWS` (`users/middleware.py`), or its polls keep an unattended session signed in past the one-hour timeout.
- `@handle_view_errors` lets `Http404`, `PermissionDenied` and `Ratelimited` through (404, 403 and 429 pages). In a view, put `except PermissionDenied: raise` before any broad `except Exception`, or a missing institution looks like an empty list.
- App loggers write at `LOG_LEVEL` (INFO in production) to `logs/django.log`: log record ids, never names or hospital numbers.
- `user-logout` logs out on POST only; link to it with a form and `{% csrf_token %}` (the CSRF cookie is HttpOnly, so scripts cannot read it).
- `InstitutionScopedManager.for_institution(None)` returns ALL records — intentional Phase 1-compatibility fallback, not a bug. Don't "fix" it; call sites that must treat `None` as "nothing" use `for_institution_or_none(institution)` instead (`institution/managers.py`).
- Any new report-download endpoint must get the job through `_owned_job()` (`reports/views.py`), which checks the user and session in the job file — a job ID alone is not access control. Do not keep ownership in the cache: without Redis each worker process has its own.
- Print stored text in a PDF with `text_paragraph()` or `info_table()` (`reports/utils/pdf_generator.py`), never a bare `Paragraph` or table string: they escape it, choose a font that has Sinhala and Tamil letters, and split rows longer than a page (ReportLab otherwise raises `LayoutError`). Format dates with `format_date()`/`format_datetime()`; `strftime` on a stored datetime prints UTC.
- Any view that changes a user's own password must call `update_session_auth_hash(request, user)` right after `form.save()` — Django invalidates the session's auth hash on password change, so skipping this silently logs the user out on their very next request (`userChangePassword` shipped without it once).
- Superuser bypass checks use `request.user.is_superuser` everywhere except `InstitutionContextMiddleware._resolve_institution_context` (`institution/middleware.py`), which keys off `user_type == UserType.SUPERADMIN` (the access check beside it honors both). `User.save()` forces `is_superuser` → `SUPERADMIN`, and removing superuser status turns SUPERADMIN into USER; `QuerySet.update()` bypasses both — an `is_superuser` account without SUPERADMIN gets `request.institution = user.institution` (possibly `None`); promote and demote superusers through `.save()`.
- There is no task queue (no `celery`). For work outside the request, start a detached `manage.py` command with `launch_manage_command` (`ndas/custom_codes/detached.py`), as `reports/utils/export_jobs.py` (`run_report_export`) and `video/metadata_jobs.py` do.
- The PostgreSQL driver, the `redis` client and Gunicorn are pinned in `requirements-vps.txt` only; `requirements.txt` must stay installable on the cPanel hosts (Python 3.11, Linux), and development tools go in `requirements-dev.txt`. Never install `python-magic` and `python-magic-bin` together: they share one folder, and the wrong mix crashes or hangs `import magic` under Git Bash.
- PostgreSQL connection `options` in `ndas/settings.py` must not contain a value with a space: the server splits them and refuses every connection.
