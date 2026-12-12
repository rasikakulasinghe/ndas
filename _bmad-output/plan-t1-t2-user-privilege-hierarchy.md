---
title: 'T1+T2: user-account privilege hierarchy (userEdit IDOR, admins managing superusers)'
type: bugfix
ticket: ''
created: '2026-12-11'
status: built
baseline_revision: '16a3a1a4b5ab358c308284aaa252d42cc1d7c238'
route: oneshot
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: ['quick']
review_loop_iteration: 0
context: ['CODE_REVIEW_FINDINGS.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `userEdit` (`users/views.py`) looks the target up with an unscoped `get_object_or_404(CustomUser, id=pk)` and lets any `is_staff` user edit any user, superusers and other institutions included, so a staff user can change a superuser's email and take over the account via password reset (ADV-04, EDGE-02, GAP-14). `admin_user_edit`, `admin_user_delete` and `admin_user_toggle_status` let any `@admin_required` user edit, deactivate or soft-delete superusers in scope (ADV-05, EDGE-09).

**Approach:** Scope `userEdit`'s lookup with the existing `get_institution_scoped_user_or_404`, and add one shared guard that denies a non-superuser acting on a protected account (`is_superuser` or `user_type == SUPERADMIN`) in `userEdit` and the three admin mutation views, on GET and POST alike. Superusers keep unrestricted access.

**Decisions (user, 2026-12-11):**
- Leave `admin_required` admitting plain staff (EDGE-10 deferred to `deferred-work.md`).
- Protect superuser/SUPERADMIN accounts only; staff and Institution Admins at the same institution may still manage each other.

**Success signal:** New tests in `users/tests/test_security.py` prove staff get 404 cross-institution on `userEdit` and are refused on every edit/deactivate/delete of a superuser, with the target row unchanged; existing users tests still pass.

</frozen-after-approval>

## Implementation Notes

Oneshot: about 25 lines of view changes plus about 70 lines of tests across two files, reusing the existing scoped lookup helper.

- Guard helper beside `get_institution_scoped_user_or_404` in `users/views.py`: `_is_protected_account(user)` → `user.is_superuser or user.user_type == UserType.SUPERADMIN`; deny when target protected and `not request.user.is_superuser`.
- Denial shape follows each view's existing style: `userEdit`/`admin_user_edit`/`admin_user_toggle_status` → `messages.error` + redirect (user-view / admin-user-list); `admin_user_delete` → JSON 403 like the self-deletion branch.
- `userEdit`: self-edit stays allowed (a superuser editing themselves passes since they are superuser). Non-staff editing others keeps the existing redirect.
- Out of scope: `institution=None` scoping (T13), readonly username/email (EDGE-03), `admin_required` narrowing (EDGE-10).
- Tests: add `UserPrivilegeHierarchyTest(UserSecurityBase)` covering userEdit cross-institution 404 + email unchanged, staff userEdit/admin edit GET+POST/toggle/delete on a same-institution superuser refused and unchanged, superuser still allowed, staff still manages same-institution staff. Give the protected target `institution=inst_a` so the scoped lookup finds it and the guard is what's exercised.

Implementation log:
- `users/views.py`: added `is_protected_account()` / `can_manage_account()` beside the scoped lookup helper; `userEdit` now uses `get_institution_scoped_user_or_404` and denies non-superusers acting on protected accounts; guard added to `admin_user_edit` (before GET/POST), `admin_user_delete` (JSON 403 after self-check), `admin_user_toggle_status`.
- `users/tests/test_security.py`: new `UserPrivilegeHierarchyTest` (12 tests). `manage.py test users` → 78 tests OK.

## Verification

**Commands:**
- `rm -f test_db.sqlite3*; venv/Scripts/python.exe manage.py test users --noinput` -- expected: all pass (new hierarchy tests included)

## Review Triage Log

Quick lens, pass 1 (high 0 / medium 1 / low 3 / false 1 / maybe-false 0; one pre-existing deferred):
- medium, patched: `userEdit` self-edit could 404 when `request.institution` is unset (Phase 1) or differs from the user's own institution, because the scoped lookup ran before the self check. Fixed by using `request.user` directly when `pk` is the requester's; test `test_user_edit_self_edit_allowed_without_institution_context` added.
- low, patched: SUPERADMIN-type target not tested on `admin_user_edit`/`admin_user_delete`/`userEdit` GET; tests added.
- low, patched: toggle-denial tests didn't check the response; now assert redirect to admin-user-list and the permission message.
- low, patched: userEdit denial tests asserted a bare 302; now assert the redirect to the requester's user-view.
- false: "no test shows staff can still edit/toggle/delete non-protected same-institution users" -- `AdminUserCrudInstitutionScopingTest` already covers same-institution edit 200, delete success and toggle success.
- defer (pre-existing): `__pycache__/*.pyc` files are tracked in git; left out of this commit and recorded in deferred-work.md.

Final: `manage.py test users --noinput` → 81 tests OK.
