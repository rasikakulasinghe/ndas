---
title: 'EDGE-14: read the request institution through get_scoped_institution'
type: refactor
ticket: ''
created: '2026-12-17'
status: done
baseline_revision: '6109573'
route: full
route_source: auto
risk: high
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: ['_bmad-output/plan-t13-institution-access.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** About 45 views read `getattr(request, 'institution', None)` directly. If the context is ever missing for a user who has an institution, the read yields `None`, which `for_institution(None)` treats as "all institutions".

**Approach:** Make `get_scoped_institution` Phase 1 safe (flag off: return the request's institution, never raise), then use it at those sites so a missing context fails closed.

**Success signal:** with the flag on, a non-superuser with an institution but no request context gets a 403 from these views instead of unfiltered data; with the flag off nothing changes.

</frozen-after-approval>

## Implementation Notes

- `ndas/custom_codes/custom_methods.py`: `get_scoped_institution` returns `request.institution` unchanged when `MULTI_INSTITUTION_ENABLED` is off. Side effect, intended: `institution_scope()` no longer raises in Phase 1 either (it used to for any user with an institution).
- Converted 43 sites: `patients/views.py` (28), `problemlist/views.py` (5), `video/views.py` (5), `reports/views.py` (5).
- Left alone on purpose: sites with an `or request.user.institution` fallback (`backup/views.py`, `institution/views.py`, `referral/views.py`, `users/views.py`), and display-only reads (`context_processors.py`, `templatetags/institution_tags.py`), which must never raise. `users/views.py` admin pages use the value for form fields where `None` is meaningful.
- `patients/tests/test_bookmark_security.py::test_missing_institution_context_is_denied_not_swallowed` simulated a missing context with the flag off; it now keeps the flag on and stubs the middleware instead. Same assertions.
- Tests: Phase 1 and converted-view fail-closed cases in `ndas/tests/test_custom_methods.py`.

## Verification

- `venv/Scripts/python.exe manage.py test ndas problemlist video reports patients users referral institution --noinput` -- run per app, all OK
