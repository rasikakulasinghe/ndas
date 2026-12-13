---
title: 'T13: deny access for deactivated and missing institutions'
type: bugfix
ticket: ''
created: '2026-12-12'
status: in-progress
baseline_revision: 'ce15413445ca4df4ab1dda2f2a229a686bb1b09e'
route: full
route_source: auto
risk: high
review: ''
review_source: ''
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** With `MULTI_INSTITUTION_ENABLED=True` (the default), users of a deactivated institution keep full read and write access, and a non-superuser with no institution reaches views that then return every institution's patients (CODE_REVIEW_FINDINGS ADV-42, EDGE-12, EDGE-13, EDGE-14). `CustomUser.institution` is `SET_NULL`, so deleting an institution turns its users into such accounts.

**Approach:** Enforce institution status centrally in `InstitutionContextMiddleware`, and in the two path groups it exempts (`/institution/`, `/media/`).

**Decisions (2026-12-12):** a non-superuser with no institution is blocked like a user of a deactivated one (logged out, told to contact an administrator). Converting direct `request.institution` reads in views to `get_scoped_institution` (EDGE-14) is deferred.

**Success signal:** a logged-in non-superuser whose institution is deactivated or missing gets no patient page, institution page or media file on their next request; a user of an active institution notices no change.

## Boundaries & Constraints

**Always:** apply the new checks only when `MULTI_INSTITUTION_ENABLED=True`; let `is_superuser` and `SUPERADMIN` accounts through as today; keep login, logout, password reset and static URLs reachable.

**Never:** reorder middleware; change `for_institution(None)` (documented Phase 1 fallback); change grace or expired subscription behavior; fix `expired_username` (T15) or duplicate logout rows (T16); convert view call sites (EDGE-14); assign institutions to existing accounts automatically.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| E1 | Active institution | USER or ADMIN, any page | Unchanged | None |
| E2 | Deactivated institution | USER or ADMIN, GET or POST, including `/institution/` | Logged out, redirected to login with a message saying the institution is deactivated | Warning logged |
| E3 | Deactivated or no institution, media | GET `/media/...` | 403, session kept | None |
| E4 | Superuser | No institution | Unchanged | None |
| E5 | Phase 1 (flag off) | Any user | Unchanged | None |
| E6 | Deactivated and expired | USER | E2 wins over the expired page | Warning logged |
| E7 | No institution | USER or ADMIN, GET or POST, including `/institution/` | Logged out, redirected to login with a message to contact an administrator | Warning logged |

</frozen-after-approval>

## Code Map

- `institution/middleware.py` -- `_resolve_user_context` (~96) lets `institution is None` through and never reads `is_active`; `EXEMPT_URLS` (~19) skips `/institution/` and `/media/`. `_check_subscription` shows the logout, message, redirect pattern: add the message after `auth_logout()`, which flushes the session.
- `institution/views.py` -- `_get_admin_institution` (~729) falls back to `user.institution`, so ADMIN pages work for a deactivated institution. `_can_access_media` (~915) gives a user without an institution every `pending/` and pre-partition file.
- `users/views.py` `loginPage` (~89) -- redirects authenticated users to `home`; no loop, because denied users are logged out. `templates/users/login.html:62` already renders messages. Do not use `subscription-info`: its text says the subscription expired.
- `ndas/custom_codes/custom_methods.py` `get_scoped_institution` (~25) -- allows an unassigned non-superuser. It raises for an assigned user in Phase 1, so converting call sites changes Phase 1 behavior.
- Direct reads: about 45 `getattr(request, 'institution', None)` sites in `patients/`, `video/`, `problemlist/`, `reports/`.
- Tests: many fixtures in `patients/`, `users/`, `video/`, `problemlist/` and `tests/` create non-superusers with no institution. A partial trial run with a deny patch logged 194 denials.

## Tasks & Acceptance

**Execution:**
- [x] `institution/middleware.py` -- deny missing and deactivated institutions before the subscription check, and apply the same access check (not the subscription check) to non-superadmins on `/institution/` -- closes ADV-42, EDGE-12, EDGE-13
- [x] `institution/views.py` -- refuse media to the same users with 403 -- `/media/` stays exempt so image requests do not end sessions
- [x] `institution/tests/test_middleware.py`, `institution/tests/test_file_storage.py` -- cover every matrix row
- [x] `patients/`, `users/`, `video/`, `problemlist/`, `reports/`, `referral/`, `tests/` test fixtures -- give non-superusers (and the patients they open) an institution; never weaken an assertion to pass
- [x] `referral/tests/test_inbox.py` (~110), `test_initiation.py` (~141), `test_patient_tab.py` (~156), `users/tests/test_crud.py` (~274, ~426) -- these assert behavior for unassigned users; update them to expect the block, keeping the no-data-exposed assertion
- [x] `AGENTS.md` -- add a pitfall: with the flag on, non-superuser test users need an active institution
- [x] `CODE_REVIEW_FINDINGS.md` -- strike ADV-42, EDGE-12 and EDGE-13; leave EDGE-14 open

**Acceptance Criteria:**
- WHEN a superadmin reactivates an institution, the system shall let its users log in and work again with no other step.
- WHEN a superadmin assigns an institution to a blocked user, the system shall let that user log in and work.

## Implementation Notes

- `get_access_denial_message(user)` in `institution/middleware.py` is the single rule; the middleware and `protected_media_view` both use it.
- On denial, pending messages are discarded, so a blocked login does not also show "You have successfully logged in!".
- `backup/` tests were not in the task list, but three used an unassigned ADMIN and needed the same update.
- `tests/test_integration.py` cannot be imported at the baseline (`Video` from `patients.models`), so its fixture update is untested.

## Plan Change Log

## Review Triage Log

## Verification

Run one at a time, with `test_db.sqlite3*` removed first. The machine is short of memory, so run per app rather than all at once.

**Commands:**
- `venv/Scripts/python.exe manage.py test institution.tests.test_middleware institution.tests.test_file_storage --noinput` -- expected: pass
- `venv/Scripts/python.exe manage.py test <app> --noinput` for each of institution, patients, users, video, reports, problemlist, referral, tests -- expected: no failures beyond the known baseline
