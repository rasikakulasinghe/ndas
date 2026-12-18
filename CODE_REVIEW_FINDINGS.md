# NDAS whole-project code review: findings

**Date:** 2026-12-11
**Method:** `bmad-review` skill, three independent lenses run in parallel over the whole codebase (about 33k lines of production Python, 129 templates and the project JS in `static/js/`). Migrations, vendored static plugins and the `.agents/`, `.claude/` and `_bmad/` tooling are out of scope.
**Lenses:** Adversarial (ADV), Edge-Case Hunter (EDGE), Verification Gap (GAP).
**Status:** No fixes applied. This file is a work queue for later AI-assisted fixing.

---

## How to use this file (for an AI agent fixing these)

1. Read `CLAUDE.md` and `AGENTS.md` first. They define mandatory patterns (`get_object_or_404`, `institution_scope()`, `@ratelimit`, `added_by`/`last_edit_by`, CSP nonces, `escape_excel_formula()`).
2. Pick one finding ID (or one **Theme** in the cross-reference below, which groups the same defect reported by several lenses). Re-open the cited lines before editing: line numbers were correct on 2026-12-11 and drift as fixes land.
3. Each finding has **Location**, **Problem**, **Fix** (a guard or sketch, not final code) and **Impact**. Treat the fix as a starting point and confirm it against the surrounding code.
4. When fixing a security or permission finding, add the matching test from the GAP section so the fix can't silently regress.
5. Run tests per `AGENTS.md`: `venv/Scripts/python.exe manage.py test <app> --noinput`, one run at a time, after deleting any stale `test_db.sqlite3*`.
6. Mark a finding done by striking its heading (`### ~~ADV-04~~`) or deleting it, and note the commit.

**No ranking.** Per the review method, findings carry no severity or priority. The `Category` tag (bug, security, performance, edge-case, maintainability) is descriptive only. Order within each lens is the order the lens reported them.

**Verification note.** The reviewer spot-checked these findings against the code and confirmed them: ADV-01 (DEBUG path confirmed, production depends on Nginx), ADV-04, ADV-08, ADV-21, ADV-27, ADV-28, ADV-44, EDGE-11, EDGE-20, EDGE-48, GAP-03, GAP-09, GAP-14. Every other finding is as reported by its lens, which cited the lines it read. Re-verify before fixing.

---

## Cross-reference: same defect found by several lenses

Overlap between lenses is signal, not duplication. Fix each theme once and close every ID listed.

| Theme | Finding IDs |
|---|---|
| T1. `userEdit` cross-institution IDOR, leading to account takeover | ADV-04, EDGE-02, GAP-14 |
| T2. Admin views can edit, deactivate or delete superusers (no privilege hierarchy) | ADV-05, EDGE-09, EDGE-10 |
| T3. "Terminate session" doesn't kill the Django session | ADV-06, EDGE-04 |
| T4. Client-controlled `X-Forwarded-For` trusted for audit IPs | ADV-11, EDGE-06, EDGE-07 |
| T5. Bookmark ownership: `added_by` vs `owner`, filters across all users, `.get()` crashes | ADV-17, ADV-18, ADV-19, ADV-20, ADV-53, EDGE-20, EDGE-21, EDGE-22, EDGE-23 |
| T6. `added_by`/`last_edit_by` not set (known AGENTS.md pitfall still present) | ADV-35, EDGE-28, GAP-04, GAP-05 (deferred, see _bmad-output/deferred-work.md) |
| T7. Attachment edit keeps stale file metadata | ADV-36, EDGE-29 |
| T8. Per-institution Excel export: no formula escaping, wrong field `sex`, no isolation test | ADV-27, ADV-28, GAP-09, GAP-10 |
| T9. Arbitrary `patient_fields` accepted in the Excel export | ADV-30, EDGE-34 |
| T10. ReportLab `Paragraph` gets unescaped free text | ADV-31, EDGE-38 |
| T11. `validators.py:64` event-handler regex truncates clinical text | ADV-26, EDGE-41 |
| T12. BHT/NNC/PIN uniqueness is global, not per institution | ADV-25, EDGE-25 |
| T13. Deactivated institution keeps access; `institution=None` users see everything | ADV-42, EDGE-12, EDGE-13, EDGE-14 |
| T14. `request.institution` AttributeError in Phase 1 (referral bell, activity logs) | ADV-38, ADV-47, EDGE-15 |
| T15. `expired_username` written into the session, then wiped by `logout()` | ADV-44, EDGE-11 |
| T16. Duplicate logout audit rows | ADV-46, EDGE-05 |
| T17. Referral reply races with close; wrong notification recipient; patient matched by name | ADV-39, ADV-40, EDGE-16, EDGE-17, EDGE-18, GAP-13 |
| T18. Clinician enumeration endpoint (`get_institution_clinicians`) | ADV-41, EDGE-19 |
| T19. Patient move: inactive or same destination; media left under the old slug | ADV-03, ADV-43, EDGE-51, EDGE-52 |
| T20. Raw exception text shown to users | ADV-33, ADV-34, EDGE-31 |
| T21. Problem-list endpoints: no method guard, no ratelimit, unvalidated GET params | ADV-48, ADV-49, EDGE-32, EDGE-33 |
| T22. Timezone: UTC `.date()` used for local ages and dates | ADV-51, EDGE-45 |
| T23. `calculate_age_string` 30/365-day approximation | ADV-52, EDGE-43 |
| T24. Delete file from storage before the DB row delete | ADV-54, EDGE-30 |
| T25. Attachment validator allows 2 GB images and docs; MIME check untested | EDGE-42, GAP-11 |
| T26. Delete-permission and institution-isolation gates untested | GAP-01, GAP-02, GAP-06, GAP-07 |

---

## Lens 1: Adversarial (ADV), 56 findings

### ~~ADV-01~~ · security · Media path traversal bypasses the institution check
- **Location:** `institution/views.py:940-956` (`protected_media_view`)
- **Problem:** The slug check runs only when `parts[1]` is exactly `videos`, `attachments` or `logo`. A path like `x/../otherslug/videos/f.mp4` has `parts[1] == '..'`, so the check is skipped. `django_serve_static` (DEBUG) normalizes the path back to `otherslug/videos/f.mp4` and serves it. In production, behavior depends on how Nginx handles `..` in `X-Accel-Redirect`.
- **Fix:** `path = posixpath.normpath(path).lstrip('/')`; return 403 if `'..' in path.split('/')`. Authorize the normalized path. Deny by default any top-level folder that isn't on an allow-list of shared folders.
- **Impact:** An authenticated user can read another institution's patient videos and attachments.

### ~~ADV-02~~ · security · Report PDFs, XLSX exports and other media folders served to any logged-in user
- **Location:** `institution/views.py:941`; `reports/utils/pdf_generator.py:193`; `reports/utils/excel_generator.py:750, 969, 1085`
- **Problem:** Report PDFs and XLSX files (full PHI) are written under `MEDIA_ROOT/reports/temp` and `MEDIA_ROOT/exports/{institution,network}`. `/media/` gates only `slug/videos|attachments|logo`, so these files, plus `pending/` and `profile_pictures`, are served to any logged-in user of any institution. That bypasses the `report_owner_{file_id}_{session}` cache check.
- **Fix:** Write generated reports outside `MEDIA_ROOT` (e.g. `BASE_DIR/'private_reports'`). In `protected_media_view`, return 403 for any first segment that isn't an allow-listed, authorized prefix.
- **Impact:** PHI exports leak whenever a filename leaks (logs, history, Referer), and the access control CLAUDE.md requires for report downloads no longer applies.

### ~~ADV-03~~ · bug · Patient move leaves media under the old institution's slug
- **Location:** `institution/views.py:609-611` (`superadmin_patient_move`)
- **Problem:** Only `patient.institution` is updated. Video and attachment files stay at `{old_slug}/videos|attachments/...`.
- **Fix:** In the atomic move, re-home each `Video.video_file` and `Attachment.attachment` to the destination slug (`storage.save`, then delete the old file) and update the FieldFile names. Alternatively, store files by patient id rather than institution slug.
- **Impact:** The destination institution gets 403 on all of the patient's media, while the source institution can still fetch it: broken care plus an isolation leak.

### ~~ADV-04~~ · security · `userEdit` is an IDOR that leads to account takeover
- **Location:** `users/views.py:251-256`; `users/forms.py:184-189`
- **Problem:** `get_object_or_404(CustomUser, id=pk)` has no institution scope, and any `is_staff` user may edit any user, including superusers. The form exposes `username` and `email`.
- **Fix:** `selected_user = get_institution_scoped_user_or_404(request, id=pk)`; `if selected_user.is_superuser and not request.user.is_superuser: return HttpResponseForbidden()`.
- **Impact:** A staff user changes a superuser's email, then uses password reset to take over the account.

### ~~ADV-05~~ · security · Admin user views have no privilege hierarchy
- **Location:** `users/views.py:762-777, 820-874, 916-927`
- **Problem:** `admin_user_edit`, `admin_user_delete` and `admin_user_toggle_status` let any `@admin_required` staff user edit (`email`, `is_staff`, `is_active`), deactivate or soft-delete superusers and other admins. When `request.institution` is None, `get_institution_scoped_user_or_404` matches `institution=None` users, which are typically the superusers.
- **Fix:** `if target.is_superuser and not request.user.is_superuser: deny`. For a non-superuser with no institution, return nothing instead of filtering `institution=None`.
- **Impact:** Privilege escalation, and lock-out of superusers by a lower-tier admin.

### ~~ADV-06~~ · security · "Terminate session" doesn't end the session
- **Location:** `users/views.py:483-512`; `users/middleware.py:44-48`
- **Problem:** Only `UserSession.is_active=False` is set. The Django session is never deleted, and no middleware rejects requests whose `UserSession` is inactive.
- **Fix:** Call `SessionStore(session_key=s.session_key).delete()` for each terminated session, or have `UserActivityMiddleware` call `logout()` when the matching `UserSession` is inactive.
- **Impact:** False assurance: a stolen session stays fully authenticated.

### ~~ADV-07~~ · bug · Production sessions on per-process LocMem cache
- **Location:** `ndas/settings.py:462-473, 476-482`
- **Problem:** With `DEBUG=False`, `SESSION_ENGINE='cache'` is used, but `CACHES` falls back to per-process `LocMemCache` when `REDIS_URL` is unset.
- **Fix:** Use `cached_db` unless `REDIS_URL` is set; in production, `raise ImproperlyConfigured` when there is no `REDIS_URL`.
- **Impact:** With more than one worker, users are randomly logged out, a restart drops every session, rate limits are counted per process, and `report_owner_*` cache keys miss on other workers, so report downloads fail with 403.

### ~~ADV-08~~ · bug · Redis cache backend configured with django-redis-only options
- **Location:** `ndas/settings.py:449-458`
- **Problem:** `BACKEND` is Django's built-in `django.core.cache.backends.redis.RedisCache`, but `OPTIONS` uses django-redis keys (`CLIENT_CLASS`, `COMPRESSOR`, `IGNORE_EXCEPTIONS`). The built-in backend passes these to the connection pool as kwargs.
- **Fix:** Use `django_redis.cache.RedisCache` and pin `django-redis`, or drop the django-redis-specific options.
- **Impact:** As soon as `REDIS_URL` is set, every cache, session and rate-limit call raises `TypeError`, and the whole site returns 500.

### ~~ADV-09~~ · bug · Rate-limit handler never runs
- **Location:** `ndas/settings.py:484-487` (MIDDLEWARE at 41-56)
- **Problem:** `RATELIMIT_VIEW` is set, but `django_ratelimit.middleware.RatelimitMiddleware` isn't installed, so `Ratelimited` is rendered as a generic 403.
- **Fix:** Append the middleware to the end of `MIDDLEWARE` without reordering the existing security stack.
- **Impact:** Rate-limited users see "permission denied" (the JS maps 403 to "no permission"), never the 429 page.

### ~~ADV-10~~ · security · IP rate limits key on the proxy IP
- **Location:** `users/views.py:70-74`; `ndas/settings.py` (no `RATELIMIT_IP_META_KEY`)
- **Problem:** The login limit of 3/m by IP (and every `key='ip'` or `'user_or_ip'` limit) uses `REMOTE_ADDR`. Behind Nginx, that's the proxy IP for every client.
- **Fix:** Set `RATELIMIT_IP_META_KEY` to a trusted header that Nginx overwrites (e.g. `HTTP_X_REAL_IP`).
- **Impact:** Three logins per minute site-wide lock out every user: a trivial DoS.

### ~~ADV-11~~ · security · Client-controlled `X-Forwarded-For` trusted for audit IPs
- **Location:** `ndas/custom_codes/custom_methods.py:165-171`; `institution/views.py:32-42`
- **Problem:** The left-most `X-Forwarded-For` value, which the client controls, feeds `UserActivityLog`, login alerts and `InstitutionSwitchLog`.
- **Fix:** Use the right-most hop appended by the trusted proxy, or a proxy-set `X-Real-IP`. Fall back to `REMOTE_ADDR`.
- **Impact:** Audit trails record attacker-chosen IPs.

### ~~ADV-12~~ · security · TLS cookie flags default to off in production
- **Location:** `ndas/settings.py:343, 401-402`
- **Problem:** `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` default to False even when `DEBUG=False`.
- **Fix:** Use `default=not DEBUG` for all three and keep the env override.
- **Impact:** A deploy with a forgotten `.env` key sends session and CSRF cookies over plain HTTP.

### ~~ADV-13~~ · performance · 100 MB uploads held in RAM
- **Location:** `ndas/settings.py:435-436`
- **Problem:** `FILE_UPLOAD_MAX_MEMORY_SIZE` and `DATA_UPLOAD_MAX_MEMORY_SIZE` are 100 MB, so every upload of 100 MB or less is held in memory.
- **Fix:** `FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024`, so larger files spool to disk.
- **Impact:** A few concurrent uploads can OOM-kill a worker.

### ~~ADV-14~~ · security · "Remember me" overrides the 1-hour session policy
- **Location:** `users/views.py:161-164`
- **Problem:** Session expiry is set to 30 days, overriding the documented 1-hour, expire-at-browser-close policy for a PHI system.
- **Fix:** Cap expiry at `settings.SESSION_COOKIE_AGE`, or remove "remember me".
- **Impact:** Long-lived sessions on shared clinical workstations.

### ~~ADV-15~~ · security · Password-confirmed deletes with no rate limit
- **Location:** `patients/views.py:1111-1113, 1591-1593, 1426-1427`; `users/views.py:818-820`
- **Problem:** `assessment_delete`, `bookmark_delete` and `admin_user_delete` call `check_password()` with no `@ratelimit`. `bookmark_add` has no rate limit and no method guard.
- **Fix:** Add `@ratelimit(key='user', rate='5/m', method='DELETE')` and `@ratelimit(key='ip', rate='10/m', method='DELETE')`. Give `bookmark_add` `@require_http_methods(['GET','POST'])` and a rate limit.
- **Impact:** An unthrottled password-guessing oracle, and expensive hashing becomes a DoS vector.

### ~~ADV-16~~ · bug · Inline scripts and handlers blocked by CSP
- **Location:** `templates/institution/superadmin_patient_move.html:189, 206`; `backup/templates/backup/create.html:77-93, 114`; `reports/templates/reports/history.html:102, 135`; `templates/patients/search.html:18, 25, 51`; `templates/src/advance_search.html:49, 77, 166`; `templates/404.html:57`; `templates/500.html:46`; `static/js/manager.js:134`
- **Problem:** Inline `<script>` tags without a nonce, inline `on*=` handlers and `javascript:` URLs are all blocked by `CSP_SCRIPT_SRC`.
- **Fix:** Add `nonce="{{ request.csp_nonce }}"` to the script tags, and move the handlers to `addEventListener` in nonced or static JS.
- **Impact:** The patient-move execute button can never be enabled. The backup scope toggle, report delete, search dropdowns, error-page buttons and "Clear search" all fail silently.

### ~~ADV-17~~ · bug · Bookmarks created without `added_by`, but filters key on `added_by`
- **Location:** `patients/views.py:1476-1482`; `video/views.py:126-128, 321-324`; `video/models.py:38-42, 384-388`; `patients/models.py:84-86`
- **Problem:** `bookmark_add` sets only `owner`, but the per-user lookups filter on `added_by=user`.
- **Fix:** Set `added_by` and `last_edit_by` on create, and switch the per-user filters to `owner=user`.
- **Impact:** The video bookmark state and the "bookmarked only" filter are always empty.

### ~~ADV-18~~ · bug · Other users' bookmarks shown as the current user's
- **Location:** `patients/views.py:248, 395-399, 987-990, 1025-1028`
- **Problem:** `patient_manager` calls `getPatientList` without `user=request.user`. The patient and assessment views look up a bookmark without an owner filter.
- **Fix:** `getPatientList(pts_type, institution=_inst, user=request.user)`; add `owner=request.user` to the bookmark lookups.
- **Impact:** Users see another user's bookmark title and description.

### ~~ADV-19~~ · bug · `Bookmark.objects.get()` raises `MultipleObjectsReturned`
- **Location:** `patients/models.py:603, 987-988, 1276-1277, 1548-1550, 1981-1982`; `patients/views.py:3747-3748, 3795-3796`
- **Problem:** `isBookmarked`/`is_bookmarked` use `.get(bookmark_type=..., object_id=pk)`, but several users can bookmark the same object.
- **Fix:** Use `.filter(..., owner=user).first()`, and annotate `Exists()` in list views.
- **Impact:** A 500 on `gpa_manager` and other templates once two clinicians bookmark the same record, plus an N+1 query.

### ~~ADV-20~~ · security · Bookmark manager lists every user's bookmarks
- **Location:** `patients/views.py:1340-1345`
- **Problem:** All bookmarks in the institution are listed, including titles and descriptions, and `is_public` is ignored.
- **Fix:** `.filter(Q(owner=request.user) | Q(is_public=True), **institution_scope(request, 'owner__institution'))`
- **Impact:** Private clinician notes are disclosed to colleagues.

### ~~ADV-21~~ · bug · Templates still call the removed `Video.is_new_file`
- **Location:** `video/views.py:131-135`; `templates/video/view.html:19, 93, 136`; `templates/video/manager.html:196, 240, 312`; `templates/patients/partials/patient_view.html:675`
- **Problem:** `Video.is_new_file()` was removed (`video/models.py:371-374`). The view swallows the `AttributeError`, and the templates silently resolve it to `''`.
- **Fix:** Annotate querysets with `with_assessment_status()` and use `not video.is_assessed`.
- **Impact:** Every video looks already assessed, so the "create assessment" entry points and new-video badges never render.

### ~~ADV-22~~ · bug · Video admin uses wrong field names
- **Location:** `video/admin.py:26-32, 101, 132`
- **Problem:** `search_fields` uses `patient__name_baby` and `patient__name_mother`, which don't exist. `obj.file_size_display()` is an admin method, not a model method.
- **Fix:** Use `patient__baby_name` and `patient__mother_name`, and call `self.file_size_display(obj)`.
- **Impact:** Admin search raises `FieldError`, and the change form returns 500.

### ~~ADV-23~~ · performance · moviepy 2.x import always fails, so uploads fall through to ffprobe
- **Location:** `ndas/custom_codes/custom_methods.py:395`; `video/models.py:237-256`
- **Problem:** moviepy 2.2.1 removed `moviepy.editor`. Every `Video.save()` falls through to ffprobe (30-second timeout) synchronously.
- **Fix:** `from moviepy import VideoFileClip`, and move extraction to a background command.
- **Impact:** Uploads stall for up to 30 seconds, and durations become crude size-based estimates.

### ~~ADV-24~~ · edge-case · HINE score of exactly 73 is inconsistent
- **Location:** `patients/models.py:116, 529-536`; `ndas/custom_codes/custom_methods.py:656, 674, 686`; `patients/views.py:125`
- **Problem:** "Normal" is `>73`, but the abnormal filter is `<73`. For a score of 73, `isScreeningPositive` returns None.
- **Fix:** Define one `HINE_NORMAL_MIN` constant, use it consistently, and add an explicit `else`.
- **Impact:** The child is shown as abnormal but missing from the abnormal lists: clinically inconsistent output.

### ~~ADV-25~~ · security · Patient identifiers unique across all institutions
- **Location:** `patients/models.py:156-200`; `patients/forms.py:57-64, 346-388`
- **Problem:** `bht`, `nnc_no`, `ptc_no`, `pc_no` and `pin` are globally `unique=True`, and the form's uniqueness check spans all institutions.
- **Fix:** Use `UniqueConstraint(fields=['institution','bht'])` and so on, and scope the form check to the current institution.
- **Impact:** Users can probe other hospitals' identifiers, and legitimate local numbers collide.

### ~~ADV-26~~ · bug · Event-handler regex truncates clinical text
- **Location:** `ndas/custom_codes/validators.py:64`
- **Problem:** No word boundary plus a greedy tail: `condition=stable, monitor...` matches `ondition=` and deletes the rest of the text.
- **Fix:** Strip only inside tags (`(<[^>]*?)\s+on\w+\s*=...`), or rely on bleach.
- **Impact:** Silent data loss in problem notes, referral bodies and institution names.

### ~~ADV-27~~ · bug · Per-institution export reads a field that doesn't exist
- **Location:** `reports/utils/excel_generator.py:934`
- **Problem:** `patient.sex` doesn't exist; the field is `gender` (`patients/models.py:239`).
- **Fix:** `value=patient.gender`
- **Impact:** The superadmin per-institution export raises `AttributeError` for any institution with a patient.

### ~~ADV-28~~ · security · Per-institution export skips formula escaping
- **Location:** `reports/utils/excel_generator.py:931, 956, 962, 1020, 1050`
- **Problem:** Values are written with `ws.cell(value=...)`, bypassing `escape_excel_formula`.
- **Fix:** `value=escape_excel_formula(patient.baby_name)`, and the same for BHT, NNC and institution names.
- **Impact:** Formula injection in the superadmin export, which breaks a CLAUDE.md rule.

### ~~ADV-29~~ · performance · Cross-institution export runs about 11 queries per institution
- **Location:** `reports/utils/excel_generator.py:1012-1018, 1048-1067`
- **Problem:** Count queries run per institution, twice. Sheet names use unsanitized `inst.name[:31]`.
- **Fix:** Annotate the counts once and reuse them. Sanitize sheet names (`[]:*?/\`) and de-duplicate them.
- **Impact:** Slow requests; openpyxl raises on forbidden characters or duplicate names.

### ~~ADV-30~~ · security · Arbitrary `patient_fields` pass through to `getattr`
- **Location:** `reports/utils/excel_generator.py:416-418` (fed by `reports/views.py:77`)
- **Problem:** A POSTed field name like `__str__` goes to `getattr(patient, field)`, which bypasses anonymization.
- **Fix:** Skip any field not in `field_header_map` (allow-list).
- **Impact:** Anonymized exports leak identifiers.

### ~~ADV-31~~ · edge-case · Unescaped free text in ReportLab `Paragraph`
- **Location:** `reports/utils/pdf_generator.py:250-251, 357, 400, 457, 517, 596, 693`
- **Problem:** Free text is interpolated directly into Paragraph markup.
- **Fix:** `from xml.sax.saxutils import escape`, then `Paragraph(f"...{escape(x)}")`.
- **Impact:** A note like `HC < 3rd centile & ...` crashes the PDF (500), and markup tags alter the output.

### ~~ADV-32~~ · security · Assessment PDFs left on disk indefinitely
- **Location:** `reports/views.py:366-468`; `reports/utils/pdf_generator.py:188-196`
- **Problem:** Every download writes a PHI PDF to `MEDIA_ROOT/reports/temp`, and nothing deletes it.
- **Fix:** Build the PDF in a `BytesIO` and stream it, and add a periodic purge.
- **Impact:** Unbounded disk use and PHI retention; combined with ADV-02, it's a leak.

### ~~ADV-33~~ · performance · Exports built synchronously in the request; error text echoed
- **Location:** `reports/views.py:164-202`; `institution/views.py:433-470`
- **Problem:** Exports run in the request thread, and the error branch returns `str(e)`.
- **Fix:** Use the detached-command pattern from `backup`, and show a generic error.
- **Impact:** Worker timeouts, and internal details leak to users.

### ~~ADV-34~~ · security · Exception text echoed to users
- **Location:** `patients/views.py:2110, 3184`; `users/views.py:276, 804, 941, 1096`
- **Problem:** `str(e)` is sent back to the client.
- **Fix:** `logger.exception(...)`, then return a generic message.
- **Impact:** Leaks filesystem paths and database details.

### ~~ADV-35~~ · bug · `added_by`/`last_edit_by` still not set (known pitfall)
- **Location:** `patients/views.py:3176-3178, 3230-3231, 3624-3626, 3660, 1771-1772, 2082-2091`; `problemlist/views.py:366-373, 430-433`
- **Problem:** The DA add/edit, GPA add/edit, `bookmark_edit`, `problem_status_change` and `problem_action_add` views never set the tracking fields. `attachment_add` sets `added_by` but not `last_edit_by`.
- **Fix:** Set `obj.added_by = request.user` (create) and `obj.last_edit_by = request.user` (create and edit) before every save.
- **Impact:** The creating staff user is denied delete, and timelines show "Unknown".

### ~~ADV-36~~ · bug · Replaced attachment keeps the old metadata
- **Location:** `patients/models.py:1812-1815`; `patients/views.py:2164-2167`
- **Problem:** Metadata is refreshed only on create or when `update_fields` includes the file.
- **Fix:** In `save()`, re-extract the metadata when the file changed (`not self.attachment._committed`).
- **Impact:** Wrong size, filename and MIME type after a file is replaced.

### ~~ADV-37~~ · bug · Search pagination unreachable
- **Location:** `patients/views.py:660-663, 777-779, 816-818`
- **Problem:** `search_results` is `@require_POST` but reads `request.GET['page']`. The page links (GET) get 405.
- **Fix:** Accept GET with a query string, or carry the page in the POST.
- **Impact:** Only the first 10 matches are reachable.

### ~~ADV-38~~ · bug · Referral notification views crash in Phase 1
- **Location:** `referral/views.py:571, 597, 619, 643`
- **Problem:** `request.institution` is accessed directly, and it doesn't exist in Phase 1.
- **Fix:** `inst = resolve_institution(request)`; return `HttpResponse('')` when it's None.
- **Impact:** A 500 on the navbar bell, polled every 60 seconds on every page.

### ~~ADV-39~~ · edge-case · Reply can reopen a closed referral
- **Location:** `referral/views.py:369-397`
- **Problem:** The status is checked, then later updated unconditionally, so a concurrent close is undone.
- **Fix:** Inside `transaction.atomic()`, run `.filter(...).exclude(status=CLOSED).update(...)`, and skip the message if 0 rows were updated.
- **Impact:** A closed referral flips back to REPLIED.

### ~~ADV-40~~ · bug · Incoming referrals matched to patients by name
- **Location:** `referral/views.py:515-518`
- **Problem:** The match is `patient_name == patient.baby_name`, and names like "Baby of X" are common.
- **Fix:** Store a receiving-side patient link or the source identifiers.
- **Impact:** Referrals appear on the wrong patient.

### ~~ADV-41~~ · security · Clinician enumeration and unpaginated inbox
- **Location:** `referral/views.py:144-189, 205-252`
- **Problem:** Any user can list clinicians at any institution (including inactive ones) with no rate limit. The inbox is unpaginated.
- **Fix:** Filter `institution__is_active=True`, add a rate limit, and paginate.
- **Impact:** Staff enumeration across the network, and slow inbox pages.

### ~~ADV-42~~ · security · Deactivated institution keeps access
- **Location:** `institution/middleware.py:96-104`
- **Problem:** `institution.is_active` isn't checked for ADMIN/USER accounts.
- **Fix:** If the institution isn't active, log the user out and redirect.
- **Impact:** Deactivating an institution doesn't cut off its users' data access.

### ~~ADV-43~~ · edge-case · Patient move accepts an inactive or same destination
- **Location:** `institution/views.py:588-611`
- **Problem:** The destination has no `is_active` filter and no check that it differs from the source.
- **Fix:** `get_object_or_404(Institution, pk=..., is_active=True)`, and reject a destination equal to the source.
- **Impact:** Patients become invisible, or the audit log is misleading.

### ~~ADV-44~~ · edge-case · `expired_username` lost when `logout()` flushes the session
- **Location:** `users/middleware.py:119-125`; `institution/middleware.py:121-122, 185-187, 212-214`
- **Problem:** The username is stored in the session, then `logout()` flushes it.
- **Fix:** Capture the username, call `logout()`, then store it.
- **Impact:** The expired page never shows the user.

### ~~ADV-45~~ · maintainability · Two subscription middlewares in Phase 2
- **Location:** `ndas/settings.py:54-55`
- **Problem:** `SubscriptionCheckMiddleware` still runs alongside `InstitutionContextMiddleware`, which replaces it.
- **Fix:** Make it a no-op in Phase 2, or remove it once Phase 2 is the default. Don't reorder the other middleware.
- **Impact:** A global expiry logs out institutions whose own subscriptions are active, and each request pays an extra hit.

### ~~ADV-46~~ · bug · Duplicate logout audit rows
- **Location:** `users/views.py:222-230`; `users/middleware.py:180-187`
- **Problem:** Logout is logged explicitly and again by the `user_logged_out` signal.
- **Fix:** Remove the explicit call.
- **Impact:** Duplicate audit rows.

### ~~ADV-47~~ · security · Activity logs expose superusers or crash
- **Location:** `users/views.py:969-974`
- **Problem:** `user__institution=request.institution` becomes `None` for an admin with no institution, which lists superusers. In Phase 1 the attribute doesn't exist.
- **Fix:** `_inst = getattr(...)`; use `.none()` when `_inst` is None.
- **Impact:** Superuser login IPs and history leak to lower-tier admins, or the page returns 500.

### ~~ADV-48~~ · edge-case · Problem analysis: raw GET filters and no pagination
- **Location:** `problemlist/views.py:470-528`
- **Problem:** Raw GET values go into ORM filters, and the results are unpaginated.
- **Fix:** Validate with a `forms.Form` and use a `Paginator`. Load the patient list via AJAX.
- **Impact:** A 500 on bad input, and heavy pages.

### ~~ADV-49~~ · security · Problem-list endpoints have no method guard or rate limit
- **Location:** `problemlist/views.py:336-381, 411-412, 452, 531`
- **Problem:** `problem_status_change`, `problem_action_add`, `problem_analysis` and the export have no guards.
- **Fix:** `@require_POST` plus a rate limit on the mutators; `@require_GET` plus a rate limit on the reads.
- **Impact:** Unthrottled PHI export and state changes.

### ~~ADV-50~~ · performance · `patient_view` loads everything, then the timeline re-queries it
- **Location:** `patients/views.py:341-392`; `patients/timeline_utils.py:180-381`
- **Problem:** Unbounded lists are materialized, then the same 7 relations are queried again.
- **Fix:** Use `.count()` plus a `[:5]` slice per card, and pass the fetched data into the timeline builder.
- **Impact:** Heavy pages for long-followed patients.

### ~~ADV-51~~ · edge-case · UTC `.date()` used for local ages
- **Location:** `video/models.py:365-369`; `video/views.py:49-50, 176-177`
- **Problem:** `aware_dt.date()` returns the UTC date, not the Asia/Colombo date.
- **Fix:** `timezone.localtime(dt).date()`
- **Impact:** Off-by-one ages, and false "recorded before birth" rejections for events between 00:00 and 05:30.

### ~~ADV-52~~ · edge-case · `calculate_age_string` approximates months and years
- **Location:** `ndas/custom_codes/custom_methods.py:576-605`
- **Problem:** It assumes 30-day months and 365-day years.
- **Fix:** Use `dateutil.relativedelta`.
- **Impact:** Inaccurate developmental ages.

### ~~ADV-53~~ · edge-case · Only staff can delete bookmarks
- **Location:** `ndas/custom_codes/delete_helpers.py:50-57`
- **Problem:** Both the bookmark branch and the `added_by` branch require `is_staff`.
- **Fix:** For Bookmark, `return entity.owner_id == user.id`. Decide the non-staff policy explicitly.
- **Impact:** The UI offers delete, and the server returns 403.

### ~~ADV-54~~ · bug · `video_delete` deletes the file before the row
- **Location:** `video/views.py:588-596`
- **Problem:** The file is deleted before `video.delete()`, outside a transaction.
- **Fix:** Wrap the delete in `transaction.atomic()` and delete the file with `on_commit`, or let django-cleanup handle it.
- **Impact:** The row can survive with a missing file.

### ~~ADV-55~~ · maintainability · Dead views and missing templates
- **Location:** `ndas/views.py:28-37`; `ndas/urls.py:22`
- **Problem:** The `debug-bootstrap` view renders a template that doesn't exist, and the `*_delete_confirm` views render templates that don't exist.
- **Fix:** Remove them, or add the templates.
- **Impact:** A 500 on `/debug/bootstrap/`, and the dead code misleads maintainers.

### ~~ADV-56~~ · edge-case · Delete confirmation trims the password
- **Location:** `static/js/delete-confirmation.js:103`
- **Problem:** The password is `.trim()`'d before it's sent.
- **Fix:** Send `passwordField.val()` raw, and trim only for the emptiness check.
- **Impact:** Users whose password has leading or trailing spaces can never confirm a delete.

---

## Lens 2: Edge-Case Hunter (EDGE), 53 findings

### ~~EDGE-01~~ · bug · Non-numeric `days` crashes
- **Location:** `users/views.py:536`
- **Problem:** The POSTed `days` value is non-numeric, negative or huge.
- **Fix:** `try: days = max(1, min(int(request.POST.get('days', 30)), 365)) except (TypeError, ValueError): days = 30`
- **Impact:** `ValueError` or `OverflowError` gives an unhandled 500.

### ~~EDGE-02~~ · security · Staff can edit any user (see T1)
- **Location:** `users/views.py:251-256`
- **Problem:** Any `is_staff` user can edit any pk, including superusers and users at other institutions.
- **Fix:** Use `get_institution_scoped_user_or_404`, and deny when the target is a superuser.
- **Impact:** Change the email, reset the password, take over the account.

### ~~EDGE-03~~ · security · Readonly username and email are only an HTML attribute
- **Location:** `users/forms.py:184-195`
- **Problem:** A POST can change `username` or `email`, because readonly is enforced only by the widget.
- **Fix:** `self.fields['username'].disabled = True`; when `'email' in self.changed_data`, set `is_email_verified = False`.
- **Impact:** Users can rename themselves, and a changed email keeps its verified status.

### ~~EDGE-04~~ · security · Session termination flips a flag only (see T3)
- **Location:** `users/views.py:503-509`; `users/models.py:502-505`
- **Problem:** Only `UserSession.is_active` is flipped.
- **Fix:** `Session.objects.filter(session_key__in=keys).delete()`, or `SessionStore(k).delete()` for the cache backend.
- **Impact:** Terminated sessions stay authenticated.

### ~~EDGE-05~~ · bug · Logout logged twice (see T16)
- **Location:** `users/views.py:226`; `users/middleware.py:180-187`
- **Problem:** Explicit log, then the signal logs again.
- **Fix:** Remove the explicit call.
- **Impact:** Two LOGOUT rows and two geolocation calls per logout.

### ~~EDGE-06~~ · performance · Synchronous geolocation lookup on every auth event
- **Location:** `users/utils.py:87-90`
- **Problem:** Every login, failed login and logout calls ip-api.com synchronously, over HTTP, with the `X-Forwarded-For` IP.
- **Fix:** Use `REMOTE_ADDR` or a trusted proxy header, validate with `ipaddress.ip_address()`, and look it up asynchronously or not at all.
- **Impact:** Up to 5 seconds of login latency; a spoofed header can inject a URL path; PHI-adjacent IPs go to a third party in plaintext.

### ~~EDGE-07~~ · security · Forged `X-Forwarded-For` (see T4)
- **Location:** `ndas/custom_codes/custom_methods.py:166-168`
- **Problem:** The client sends a forged header.
- **Fix:** Trust it only when a trusted proxy is configured, and validate with `ipaddress`.
- **Impact:** Attacker-chosen IPs in the audit logs; invalid strings break `GenericIPAddressField` writes.

### ~~EDGE-08~~ · bug · Private-IP check crashes on None and misclassifies 172.x
- **Location:** `users/utils.py:111-119`
- **Problem:** `ip_address` is None, or the address is in public 172.x space.
- **Fix:** `if not ip_address: return True; return ipaddress.ip_address(ip_address).is_private`
- **Impact:** An `AttributeError` aborts activity logging, and public 172.0.0.0/8 is treated as private.

### ~~EDGE-09~~ · security · Admin edits a superuser (see T2)
- **Location:** `users/views.py:762-777`
- **Problem:** A staff or ADMIN user edits a superuser in the same institution, or both have institution None.
- **Fix:** `if user.is_superuser and not request.user.is_superuser: raise PermissionDenied`
- **Impact:** A non-superuser can deactivate a superuser or change their `is_staff`.

### ~~EDGE-10~~ · security · `admin_required` admits any staff user
- **Location:** `users/views.py:1-5`; `users/decorators.py:14-17`
- **Problem:** `admin_required` admits any `is_staff` clinician, not only ADMIN users.
- **Fix:** Require `user_type` in (ADMIN, SUPERADMIN) or `is_superuser` for the user-management views.
- **Impact:** Plain staff clinicians get user-admin powers.

### ~~EDGE-11~~ · bug · `expired_username` lost (see T15)
- **Location:** `institution/middleware.py:121-122` (also `users/middleware.py:121-125, 185-187`)
- **Problem:** The username is stored, then `auth_logout` flushes the session.
- **Fix:** `auth_logout(request); request.session['expired_username'] = username`
- **Impact:** The expired page never shows the username.

### ~~EDGE-12~~ · security · Inactive institution not checked (see T13)
- **Location:** `institution/middleware.py:97-104`
- **Problem:** The user's institution has `is_active=False`.
- **Fix:** `if not institution.is_active: auth_logout(request); return redirect('subscription-info')`
- **Impact:** Users of a deactivated institution keep full read and write access.

### ~~EDGE-13~~ · security · `institution=None` user sees all institutions (see T13)
- **Location:** `institution/middleware.py:98-102`
- **Problem:** A non-superuser USER or ADMIN has `institution=None` in Phase 2.
- **Fix:** If the institution is None and the user isn't a superuser, redirect or set a deny flag.
- **Impact:** `for_institution(None)` returns every institution's patients (`patients/views.py:336`, `video/views.py:36`, and others).

### ~~EDGE-14~~ · security · Views bypass `get_scoped_institution`
- **Location:** `patients/views.py:336`
- **Problem:** Views call `for_institution(getattr(request,'institution',None))` directly.
- **Fix:** `Patient.objects.for_institution(get_scoped_institution(request))`
- **Impact:** The fail-closed `PermissionDenied` guard is skipped.

### ~~EDGE-15~~ · bug · `request.institution` missing (see T14)
- **Location:** `referral/views.py:571` (also 597, 619, 643; `users/views.py:973`)
- **Problem:** The attribute is never set when `MULTI_INSTITUTION_ENABLED=False` or on exempt paths.
- **Fix:** `inst = getattr(request, 'institution', None)`
- **Impact:** A 500 on every 60-second bell poll.

### ~~EDGE-16~~ · bug · Reply race, or the sender marks their own referral replied (see T17)
- **Location:** `referral/views.py:394-397`
- **Problem:** A reply races with close, or the sender posts a message.
- **Fix:** `.exclude(status=CLOSED).update(...)`, and set REPLIED only when the replier is on the receiving side.
- **Impact:** A closed referral reopens, and the sender's own note marks it replied.

### ~~EDGE-17~~ · bug · Wrong notification recipient (see T17)
- **Location:** `referral/signals.py:73-78`
- **Problem:** A sending-institution ADMIN (not `from_clinician`) replies.
- **Fix:** `is_sender_side = instance.sender_institution_id == sent.from_institution_id`, then pick the recipient based on that.
- **Impact:** The notification goes to a colleague, and the receiving clinician is never notified.

### ~~EDGE-18~~ · bug · Received referrals matched by `patient_name` (see T17)
- **Location:** `referral/views.py:515-518`
- **Problem:** Names are blank or duplicated.
- **Fix:** Store a patient or referral key on `ReferralReceived`, and skip the match when `baby_name` is empty.
- **Impact:** Referrals show on the wrong patient's tab.

### ~~EDGE-19~~ · security · Clinician enumeration (see T18)
- **Location:** `referral/views.py:178-182`
- **Problem:** Any `to_institution` id is accepted, including inactive institutions.
- **Fix:** Return empty for inactive institutions, and add `@ratelimit`.
- **Impact:** Clinician names at every institution can be enumerated.

### ~~EDGE-20~~ · bug · "Bookmarked" filter uses all users' bookmarks (see T5)
- **Location:** `patients/views.py:1823-1826` (also 1864-1867, 1942-1945, 1983-1986)
- **Problem:** The bookmark filter has no owner restriction.
- **Fix:** `Bookmark.objects.filter(bookmark_type='Attachment', owner=request.user)`
- **Impact:** The filter shows items other users bookmarked.

### ~~EDGE-21~~ · bug · Patient view shows another user's bookmark (see T5)
- **Location:** `patients/views.py:396-398` (also 987-990, 1025-1028)
- **Problem:** No owner filter.
- **Fix:** Add `owner=request.user`.
- **Impact:** Another user's bookmark is shown as the current user's.

### ~~EDGE-22~~ · bug · Video bookmark state always empty (see T5)
- **Location:** `video/views.py:126-128` (also 321-324; `video/models.py:38-41, 384-388`)
- **Problem:** Bookmarks are created with `owner` only, and `added_by` is never set.
- **Fix:** Filter by `owner=request.user`.
- **Impact:** The bookmark state and filter are always empty.

### ~~EDGE-23~~ · bug · Non-staff users can't delete their own bookmarks (see T5)
- **Location:** `ndas/custom_codes/delete_helpers.py:51`
- **Problem:** A non-staff user deletes their own bookmark.
- **Fix:** `return getattr(entity, 'owner', None) == user`
- **Impact:** The delete is always denied.

### ~~EDGE-24~~ · bug · BHT search rejects valid alphanumeric BHTs
- **Location:** `patients/views.py:699`
- **Problem:** A BHT with letters, `-` or `/` (allowed by `patients/forms.py:358`) fails `isnumeric()`.
- **Fix:** Validate with the same regex as `clean_bht`.
- **Impact:** Those patients can never be found by BHT.

### ~~EDGE-25~~ · security · Global uniqueness check (see T12)
- **Location:** `patients/forms.py:57`
- **Problem:** BHT, NNC and PIN uniqueness is checked across all institutions.
- **Fix:** Filter by `institution`.
- **Impact:** Collisions between hospitals, and the error reveals the identifier exists elsewhere.

### ~~EDGE-26~~ · edge-case · Baby-name regex rejects digits and non-Latin scripts
- **Location:** `patients/forms.py:408`
- **Problem:** Names like "Twin 1", or names in Sinhala or Tamil, are rejected.
- **Fix:** `r"^[\w\s\-'\.]+$"` (Unicode `\w`)
- **Impact:** Twins and non-Latin names can't be registered.

### ~~EDGE-27~~ · edge-case · "Other" GMA indication identified by hard-coded id 27
- **Location:** `patients/forms.py:607`
- **Problem:** The id differs on another database.
- **Fix:** Match on a stable field (a title or slug).
- **Impact:** The "Other details" requirement is skipped or misapplied.

### ~~EDGE-28~~ · bug · `attachment_add` doesn't set `last_edit_by` (see T6)
- **Location:** `patients/views.py:2082-2091`
- **Problem:** Created without `last_edit_by`.
- **Fix:** Add `last_edit_by=request.user`.
- **Impact:** The timeline shows "Unknown".

### ~~EDGE-29~~ · bug · Attachment edit keeps stale metadata (see T7)
- **Location:** `patients/views.py:2164-2167`
- **Problem:** The file is replaced on edit.
- **Fix:** Update `original_filename` and `file_size`.
- **Impact:** Wrong metadata, and the backup size estimate is wrong.

### ~~EDGE-30~~ · edge-case · Attachment file deleted before the row (see T24)
- **Location:** `patients/views.py:2304-2312`
- **Problem:** The DB delete fails after the file is gone.
- **Fix:** Delete the row in `atomic`, then delete the file with `transaction.on_commit`.
- **Impact:** The row points at a missing file.

### ~~EDGE-31~~ · security · Raw exception sent to the client (see T20)
- **Location:** `patients/views.py:2110` (also `reports/views.py:198`)
- **Problem:** An exception while saving.
- **Fix:** Return a generic message.
- **Impact:** Paths and database errors leak.

### ~~EDGE-32~~ · bug · Unvalidated GET filters in problem analysis (see T21)
- **Location:** `problemlist/views.py:483-496` (also the export at 558-571)
- **Problem:** A non-numeric `patient` or malformed dates.
- **Fix:** Parse inside `try`/`except` and ignore invalid values.
- **Impact:** A 500.

### ~~EDGE-33~~ · security · `problem_status_change` unguarded (see T21)
- **Location:** `problemlist/views.py:337-373`
- **Problem:** Any user, any method, no rate limit, any in-scope problem. The save and the audit action aren't atomic.
- **Fix:** `@require_POST`, `@ratelimit`, a permission check, `PROBLEM_STATUS.values` validation, and `transaction.atomic`.
- **Impact:** Unauthorized status changes, and a status saved without its audit row.

### ~~EDGE-34~~ · security · Arbitrary export fields (see T9)
- **Location:** `reports/utils/excel_generator.py:416-418`
- **Problem:** `patient_fields` contains arbitrary attribute names.
- **Fix:** Allow-list against `get_field_header_map()`.
- **Impact:** Non-whitelisted attributes are exported, or a `ValueError` aborts the export.

### ~~EDGE-35~~ · bug · APGAR timepoint used as a lookup suffix
- **Location:** `reports/utils/excel_generator.py:141-147`
- **Problem:** `apgar_timepoint` isn't 1, 5 or 10.
- **Fix:** Skip any value not in `('1','5','10')`.
- **Impact:** A `FieldError` aborts the report, and the lookup suffix is user-controlled.

### ~~EDGE-36~~ · security · Anonymized export still has identifiers
- **Location:** `reports/utils/excel_generator.py:450-451` (also 482-483)
- **Problem:** With `anonymize_data=on`, the assessment sheets aren't anonymized.
- **Fix:** Pass `anonymize` to the `add_*_sheet` methods and apply `anonymize_value`.
- **Impact:** The "anonymized" export contains BHTs and baby names.

### ~~EDGE-37~~ · edge-case · Start date after end date
- **Location:** `reports/views.py:60-64`
- **Problem:** No range check.
- **Fix:** Return an error when `start_date > end_date`.
- **Impact:** A silently empty report.

### ~~EDGE-38~~ · bug · Markup in PDF text (see T10)
- **Location:** `reports/utils/pdf_generator.py:357` (also 251, 400)
- **Problem:** Text containing `<` or `&` is passed straight in.
- **Fix:** Wrap it in `xml.sax.saxutils.escape(...)`.
- **Impact:** A parse error aborts the PDF.

### ~~EDGE-39~~ · edge-case · "None days" printed
- **Location:** `reports/utils/pdf_generator.py:283`
- **Problem:** `pog_days` is None.
- **Fix:** `{patient.pog_days or 0}`
- **Impact:** The PDF shows "None days".

### ~~EDGE-40~~ · edge-case · Negative age in the PDF
- **Location:** `reports/utils/pdf_generator.py:367-370`
- **Problem:** The assessment date is before the date of birth.
- **Fix:** If `age_delta.days < 0`, print "Invalid dates".
- **Impact:** A negative age is printed.

### ~~EDGE-41~~ · bug · Regex truncates prose (see T11)
- **Location:** `ndas/custom_codes/validators.py:64`
- **Problem:** Text like `Condition=stable`.
- **Fix:** A tag-scoped regex.
- **Impact:** Clinical text is silently truncated.

### ~~EDGE-42~~ · bug · Model/form path accepts 2 GB images and documents (see T25)
- **Location:** `ndas/custom_codes/validators.py:661-666`
- **Problem:** The size cap isn't chosen per extension.
- **Fix:** Use `IMAGE_MAX_SIZE` or `DOCUMENT_MAX_SIZE` as `validateAttachmentSize` does.
- **Impact:** 2 GB images are accepted.

### ~~EDGE-43~~ · edge-case · "12 months" output (see T23)
- **Location:** `ndas/custom_codes/custom_methods.py:576-577, 594-595`
- **Problem:** `total_days` or `remaining_days` between 360 and 364.
- **Fix:** `months = min(months, 11)`, or `relativedelta`.
- **Impact:** Output like "12 months" or "1 year and 12 months".

### ~~EDGE-44~~ · bug · Unknown `PtStatus` returns None
- **Location:** `ndas/custom_codes/custom_methods.py:687-688`
- **Problem:** `pts_type` isn't one of the handled members.
- **Fix:** `else: return var_ptl.none()`, or raise.
- **Impact:** The caller gets an `AttributeError`.

### ~~EDGE-45~~ · bug · Missing DOB and UTC dates (see T22)
- **Location:** `video/models.py:362-367`
- **Problem:** `dob_tob` is None, or a UTC `.date()` is used.
- **Fix:** Guard against None, and use `timezone.localdate()`.
- **Impact:** An `AttributeError`, and off-by-one ages.

### ~~EDGE-46~~ · performance · Duration never extracted for new uploads
- **Location:** `video/models.py:300-301`
- **Problem:** On a new upload, `FieldFile.path` points to a path that hasn't been saved yet.
- **Fix:** Check for `TemporaryUploadedFile`, or extract after save.
- **Impact:** Duration is never extracted, and every later save reruns ffprobe (up to 30 seconds).

### ~~EDGE-47~~ · edge-case · Validation error masked by a generic error
- **Location:** `video/views.py:52`
- **Problem:** A `ValueError` raised for a recording date before DOB is caught by the generic `except` at line 79.
- **Fix:** Don't raise; check `form.errors` and fall through.
- **Impact:** An extra "unexpected error" message.

### ~~EDGE-48~~ · security · Backup job lock locks nothing when no jobs exist
- **Location:** `backup/job_lock.py:55-73`
- **Problem:** Two concurrent requests when no active job rows exist. `select_for_update` on an empty set locks nothing, and SQLite ignores `select_for_update` anyway.
- **Fix:** Lock a fixed sentinel row (a singleton lock table), or use `cache.add()` as an atomic mutex per AGENTS.md.
- **Impact:** Overlapping backup or restore jobs both launch.

### ~~EDGE-49~~ · bug · SINGLE scope with an empty list
- **Location:** `backup/job_lock.py:71`
- **Problem:** `institutions` is empty.
- **Fix:** Raise `ValueError` when `scope_type == SINGLE` and `len(institutions) != 1`.
- **Impact:** An `IndexError` gives a 500.

### ~~EDGE-50~~ · bug · Stale-job sweep vs a live restore
- **Location:** `backup/management/commands/sweep_stale_jobs.py:142-143`; `run_restore.py:152-170`
- **Problem:** The sweep fails a restore that is slow but still running.
- **Fix:** Re-check the status under `select_for_update` before the terminal save, and never revert an upload with committed patients.
- **Impact:** The job is resurrected as COMPLETED, the lock is freed early, and a retry re-imports duplicates.

### ~~EDGE-51~~ · edge-case · Patient move destination not validated (see T19)
- **Location:** `institution/views.py:590` (also 576)
- **Problem:** The destination is inactive or equals the source.
- **Fix:** Filter `is_active=True`, and reject `destination == source`.
- **Impact:** The patient moves into an inactive institution, or a no-op move is logged.

### ~~EDGE-52~~ · edge-case · Media stays under the source slug (see T19)
- **Location:** `institution/views.py:610-611`; `validators.py:689-706`
- **Problem:** After a patient move, the media paths are unchanged.
- **Fix:** Relocate the files, or record their paths for the destination's backup.
- **Impact:** The destination's backups omit the moved patient's media.

### ~~EDGE-53~~ · security · Logo validated by extension only
- **Location:** `institution/forms.py:219-233`
- **Problem:** No content check.
- **Fix:** `Image.open(logo).verify(); logo.seek(0)`
- **Impact:** A non-image file is rendered as a logo in PDFs and pages.

---

## Lens 3: Verification Gap (GAP), 14 findings

Each GAP finding asks for one test. `gap_shape`, `consumer` and `evidence` come from the lens.

### ~~GAP-01~~ · regression-gap · Video-in-assessment delete block untested
- **Location:** `ndas/custom_codes/delete_helpers.py:83-93`
- **Consumer:** `video/views.py:576` (`video_delete` step 4)
- **Problem:** The rule that blocks deleting a video used in a GMAssessment has no test.
- **Test to add:** In `video/tests/test_crud.py` `VideoDeleteViewTest`, create a `GMAssessment(video_file=self.video, added_by=...)` and DELETE as the owner with the correct password. Assert 400, `'assessment'` in the message, and that both rows still exist.
- **Impact:** `GMAssessment.video_file` is a OneToOneField with CASCADE (`patients/models.py:863-865`). Without this check, deleting a video silently deletes the clinical assessment.
- **Evidence:** `video/tests/test_crud.py:285-344` never creates a GMAssessment. `ndas/tests/test_delete_helpers.py` covers only Bookmark and BackupJob.

### ~~GAP-02~~ · regression-gap · Delete permission and scope untested on 8 endpoints
- **Location:** `patients/views.py:1134, 1618, 2248, 2676, 3071, 3511, 3833`; `problemlist/views.py:199`
- **Consumer:** `assessment_delete`, `bookmark_delete`, `attachment_delete`, `cdic_assessment_delete`, `hine_assessment_delete`, `da_assessment_delete`, `gpa_delete`, `problem_delete`
- **Test to add:** For each endpoint, following `VideoDeleteViewTest`: another staff user with a correct password gets 403 and the row survives; the owner succeeds; a user from another institution gets 404.
- **Impact:** Dropping `has_delete_permission` or `institution_scope` from any of these views lets staff delete a peer's or another institution's clinical records, and no test fails.
- **Evidence:** Only the patient, video, problem, user, report and backup delete URLs are reversed anywhere in the tests.

### ~~GAP-03~~ · stale-verification-gap · Problem-delete tests use GET, which never deletes
- **Location:** `problemlist/tests.py:244-248, 257-261`; view GET branch `problemlist/views.py:330-334`
- **Consumer:** `problemlist/views.py:175` (`problem_delete`)
- **Problem:** The tests issue a GET and assert 302 and that the problem was deleted. GET renders a confirmation page and never deletes.
- **Test to change:** Rewrite as `self.client.delete(url, data=json.dumps({'password': ...}), content_type='application/json')`. Add a non-owner 403 case. Switch to `force_login` and add the STORAGES override per AGENTS.md.
- **Impact:** These tests fail or prove nothing, and the real delete paths are unverified.

### ~~GAP-04~~ · regression-gap · No test asserts `added_by`/`last_edit_by` from views
- **Location:** `patients/views.py:3176-3178, 3624-3626, 1771-1772`; `problemlist/views.py:366-369, 430-431`
- **Consumer:** `delete_helpers.py:54-57`, via `patients/views.py:3511` and `3833`
- **Test to add:** POST to `da-assessment-add` and `gpa-add`, then assert `added_by` and `last_edit_by` equal the user, and that the creator can delete the record. Same pattern for `bookmark-edit` and `problem-status-change`.
- **Impact:** This is already broken today (T6), and any create view that loses the assignment would also go unnoticed.

### ~~GAP-05~~ · broken-verification-gap · Root integration suite can't reach its assertions
- **Location:** `tests/test_integration.py:113-117, 138-141, 151-153, 168`
- **Consumer:** `video/views.py:45`; `patients/views.py:889, 2090`
- **Problem:** It reverses URL names that don't exist (`add-video`, `add-gmassessment`, `add-attachment`, `patient-timeline`) and uses `gmassessment_set` instead of `gm_assessments`.
- **Test to change:** Use `video:add`, the real names from `patients/urls.py`, and `patient.gm_assessments`, or move the assertions into the app test packages.
- **Impact:** `NoReverseMatch` before any assertion runs. The file also isn't under any app label, so `manage.py test <app>` never runs it.

### ~~GAP-06~~ · regression-gap · `get_scoped_institution` fail-closed branch untested
- **Location:** `ndas/custom_codes/custom_methods.py:33-41`
- **Consumer:** every `institution_scope(request)` caller, e.g. `reports/views.py:170`, `video/views.py:116`
- **Test to add:** In `ndas/tests/test_custom_methods.py`, use RequestFactory with a non-superuser who has an institution but no `request.institution`, and `assertRaises(PermissionDenied, institution_scope, request)`. A superuser gets `{}`.
- **Impact:** If this branch were softened, every scoped lookup would become unfiltered across institutions.

### ~~GAP-07~~ · regression-gap · Cross-institution 404s untested for attachments, assessments, problems and 4 PDFs
- **Location:** `patients/views.py` (`attachment_view` 2123, `attachment_edit` 2139, the assessment view and edit views); `problemlist/views.py:145`; `reports/views.py:389-470`
- **Test to add:** Extend `institution/tests/test_isolation.py` and `reports/tests/test_security.py` `IDORPDFDownloadTest`: a user from institution A requests institution B's attachment-view, gpa-view, hine-edit, problem-view, problem-edit and `reports:pdf-hine|da|cdic|gpa`, and gets 404 each time.
- **Impact:** Dropping `**institution_scope(request)` from any of these views exposes another institution's data with no failing test.

### ~~GAP-08~~ · regression-gap · `report_builder` to download flow untested end to end
- **Location:** `reports/views.py:163-181`
- **Consumer:** `reports/views.py:333` (`download_report`), `294` (`delete_report`); `ExcelReportGenerator.generate(institution=...)`
- **Test to add:** POST `reports:generate` as institution A staff, follow to download, and assert an xlsx with only institution A's patient rows. A second client gets 403.
- **Impact:** If the key format or the institution scoping regressed, tests that seed the cache by hand would still pass.

### ~~GAP-09~~ · missing-adoption-gap · Per-institution export doesn't escape formulas (see T8)
- **Location:** `reports/utils/excel_generator.py:930-933, 956`
- **Test to add:** In `institution/tests/test_superadmin_reports.py`, create a patient with `baby_name='=HYPERLINK(...)'` and `nnc_no='-2+3'`, and assert the cells start with `'=`. Then fix the code with `escape_excel_formula`.
- **Impact:** Formula injection. The existing tests cover only `generate()` and the problem-list export.

### ~~GAP-10~~ · regression-gap · Per-institution export isolation untested
- **Location:** `reports/utils/excel_generator.py:917-919`
- **Test to add:** Create patients in institutions A and B, call `per_institution_aggregate(A)`, and assert only A's rows appear on the Patients and GMA sheets. (This test will also surface ADV-27, the `patient.sex` crash.)
- **Impact:** An unfiltered queryset would leak every institution's patients. The current tests use institutions with no patients.

### ~~GAP-11~~ · regression-gap · Attachment MIME sniffing untested (see T25)
- **Location:** `ndas/custom_codes/validators.py:440-461, 493, 655`
- **Consumer:** `patients/views.py:2071` (`attachment_add`), `2160` (`attachment_edit`); `patients/models.py:1629`
- **Test to add:** `assertFalse(validateAttachmentType(SimpleUploadedFile('x.pdf', b'MZ\x90\x00'+...)))`, `assertRaises(ValidationError, validate_attachment_file, ...)`, a real `%PDF-1.4` file passes, and a view-level POST of a renamed executable creates no row.
- **Impact:** Renamed executables or HTML files could be accepted unnoticed.

### ~~GAP-12~~ · broken-verification-gap · Password-change test doesn't check that the password changed
- **Location:** `users/views.py:309-311`; test at `users/tests/test_security.py:294-307`
- **Test to change:** Add `refresh_from_db()` and `assertTrue(user.check_password('NewSecurePass456!'))`.
- **Impact:** The test passes even if `form.save()` were removed, so `update_session_auth_hash` would go untested.

### ~~GAP-13~~ · regression-gap · Referral close authorization never reached (see T17)
- **Location:** `referral/views.py:441-450`
- **Consumer:** `referral/views.py:411` (`referral_close`)
- **Test to add:** In `referral/tests/test_lifecycle.py` `ClosureTest`, a USER colleague at institution A (not the sender) POSTs close: 403, and the status isn't CLOSED. An ADMIN at institution A can close.
- **Impact:** The existing negative test (`test_lifecycle.py:87-95`) uses an institution B user and is stopped by the earlier "not sent" check.

### ~~GAP-14~~ · other · `userEdit` IDOR (see T1)
- **Location:** `users/views.py:251-255`
- **Problem:** Unscoped `get_object_or_404(CustomUser, id=pk)` with an `is_staff` gate.
- **Fix and test:** Use `get_institution_scoped_user_or_404`. Add a `users/tests/test_security.py` case: staff from institution A editing a user at institution B gets 404, and the email is unchanged.

---

## Suggested fix batches (grouping only, not a priority order)

Findings that touch the same code, grouped so one AI session can fix each batch with its tests:

1. **Media and report-file authorization:** ADV-01, ADV-02, ADV-32, ADV-03/EDGE-52 (also authorize the open `pending/` media bucket mentioned in ADV-02) (`institution/views.py`, `reports/`).
2. **User administration and sessions:** T1, T2, T3, EDGE-03, ADV-14, ADV-46, ADV-47, EDGE-01, GAP-12, GAP-14 (`users/`).
3. **Institution middleware and scoping:** T13, T14, T15, ADV-45, GAP-06, GAP-07 (`institution/middleware.py`, `custom_methods.py`, `referral/views.py`).
4. **Settings and deploy hardening:** ADV-07, ADV-08, ADV-09, ADV-10, ADV-12, ADV-13, T4, EDGE-06, EDGE-08 (`ndas/settings.py`, `users/utils.py`). Don't reorder middleware.
5. **Bookmarks:** T5, ADV-15 (`patients/views.py`, `patients/models.py`, `video/`, `delete_helpers.py`).
6. **Tracking fields and attachments:** T6, T7, T24, T25, ADV-54, GAP-04, GAP-11.
7. **Reports and Excel/PDF:** T8, T9, T10, ADV-29, ADV-33, EDGE-35, EDGE-36, EDGE-37, EDGE-39, EDGE-40, GAP-08, GAP-09, GAP-10.
8. **Referrals:** T17, T18, ADV-38, GAP-13.
9. **Problem list:** T21, GAP-03.
10. **Patients forms and search:** T12, EDGE-24, EDGE-26, EDGE-27, ADV-37, ADV-50.
11. **Clinical calculations:** ADV-24 (HINE 73), T22, T23, EDGE-44, EDGE-45.
12. **Video pipeline:** ADV-21, ADV-22, ADV-23, EDGE-46, EDGE-47.
13. **Backup jobs:** EDGE-48, EDGE-49, EDGE-50.
14. **Frontend and CSP:** ADV-16, ADV-56, ADV-55.
15. **Delete-test coverage:** GAP-01, GAP-02, GAP-05.
