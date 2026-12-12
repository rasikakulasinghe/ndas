---
title: 'T3: "Terminate session" must actually end the Django session'
type: bugfix
ticket: ''
created: '2026-12-12'
status: built
baseline_revision: '2ea141786e89978f0fec5825b632db03a002ac2f'
route: oneshot
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `terminate_session` and `terminate_all_sessions` (`users/views.py` ~505-536) only set `UserSession.is_active=False`; the real Django session is never deleted, so a "terminated" (e.g. stolen) session stays fully authenticated (CODE_REVIEW_FINDINGS ADV-06, EDGE-04).

**Approach:** For every session being terminated, also delete the Django session through the configured engine's `SessionStore` (`import_module(settings.SESSION_ENGINE).SessionStore(session_key=key).delete()`), which works for both `cached_db` (DEBUG) and `cache` (production). `terminate_session` refuses the requester's own current session (the UI already hides that button; deleting it mid-request would be re-saved by `SESSION_SAVE_EVERY_REQUEST` or raise `SessionInterrupted`). Sessions with an empty `session_key` are deactivated but not deleted.

**Success signal:** after user A terminates their other session B, the next request made with session B's cookie is redirected to login.

</frozen-after-approval>

## Implementation Notes

Oneshot: ~25 lines of view code plus ~60 lines of tests in one existing test module; no model, migration, or template change.

- Add a small private helper in `users/views.py` (e.g. `_end_django_session(session_key)`) that no-ops on an empty key and deletes via `SessionStore`; call it from both views. Keep `UserSession.deactivate()` / the bulk `update(is_active=False)` as is.
- `terminate_session`: if `user_session.session_key == request.session.session_key`, show a warning message and redirect without changing anything.
- `terminate_all_sessions`: iterate the `other_sessions` keys (`values_list('session_key', flat=True)`) before the bulk update.
- Tests go in `users/tests/test_security.py` as a new `@STATIC_OVERRIDE` class on `UserSecurityBase`: second `Client()` force-logged in as the same user, a `UserSession` row created for its `session_key` (set `ip_address`, `user_agent`, `device_summary`, `added_by`/`last_edit_by`), then (a) terminate-one → second client's GET of a `@login_required` page redirects to login and the row is inactive; (b) terminate-all → same for the other session, while the requester's own session still works; (c) terminate-one on the current session is refused and the requester stays logged in; (d) another user's session id → 404.
- Out of scope: ADV-07 (production LocMem cache is per-process, so a `cache`-engine delete only reaches one worker) — that belongs to misc-security-config. Sessions "terminated" before this fix are not retro-killed; they expire normally.

**Done (2026-12-12):**
- `users/views.py`: `_end_django_session()` helper, called by both terminate views; current session refused in `terminate_session`.
- Surprise: `templates/users/user_activity.html` extended a nonexistent `base.html`, so the only page with the Terminate buttons (and both views' redirect target) returned a 500. Fixed the parent to `src/base.html` and the block to `main_content`. This overrides the "no template change" estimate above.
- `users/tests/test_security.py`: `TerminateSessionTest` (4 tests). With the delete disabled, the two logout tests fail.
- Results: `users.tests.test_security` 41 OK; full `users` suite 85 OK.
- Review patches: session row follows the key on password change; bulk deactivate limited to the handled rows; stricter and extra tests, also run on the `cache` engine. Full `users` suite 93 OK.

## Review Triage Log

- Rotated key survives termination -- high, patch: `update_session_auth_hash()` calls `cycle_key()` and nothing updated the `UserSession` row. `userChangePassword` now does. Its sub-point, `/admin/` logins never create a `UserSession` row, is medium, pre-existing: defer.
- `terminate_all_sessions` deactivates rows it did not handle -- medium, patch: `.update()` re-ran the filter; now limited to the collected keys.
- Logout tests accept any non-200 -- low, patch: the helper now asserts the redirect to login.
- Empty `session_key` untested -- low, patch: test added.
- `cache` engine untested -- low, patch: the test class also runs with `SESSION_ENGINE` set to `cache`.

## Verification

**Commands:**
- `rm -f test_db.sqlite3*; venv/Scripts/python.exe manage.py test users.tests.test_security --noinput` -- expected: all tests pass, including the new termination tests.
- `venv/Scripts/python.exe manage.py test users --noinput` -- expected: no new failures versus baseline.
