---
title: 'T21: guard problem-list status and analysis endpoints'
type: bugfix
ticket: ''
created: '2026-12-16'
status: built
baseline_revision: 'd812acefa502a3677487912cd9c57a3ed7464af2'
route: 'oneshot'
route_source: 'auto'
risk: 'medium'
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Traces:** ADV-48, ADV-49, EDGE-32, EDGE-33

**Problem:** `problem_status_change` accepts any HTTP method, has no ratelimit, and saves the status and its audit row non-atomically. `problem_analysis` and `problem_analysis_export` pass raw GET `patient`, `date_from` and `date_to` values to the ORM, so a non-numeric patient or a malformed date gives a 500. The other problem-list views have no method guard.

**Approach:** Add `@require_POST` (status change) or `@require_http_methods` (other views), `@ratelimit`, a status check against `PROBLEM_STATUS.values` that returns 400 on a bad value, and `transaction.atomic` around the save plus audit row. Parse the analysis filters in one shared helper that ignores invalid values. Success: bad input never gives a 500, a GET to the status endpoint gives 405, and tests prove it.

**Never:** No change to who may change a status (same login plus institution scope as `problem_edit`; ownership rules stay in delete only). No `timezone.now().date()` fix (T22). No new model fields or migrations. No template changes.

</frozen-after-approval>

## Implementation Notes

Oneshot: one view file (about 60 changed lines) plus tests in `problemlist/tests.py`.

## Verification

- `venv/Scripts/python.exe manage.py test problemlist --noinput` (one run at a time)

## Review Triage Log

No subagent review was run (none was requested); the diff was read once by hand. `venv/Scripts/python.exe manage.py test problemlist --noinput`: 36 tests, the 6 new ones pass. Three older `ProblemViewTest` tests fail (`test_problem_delete_permission_own_record`, `test_problem_delete_permission_superuser`, `test_unauthenticated_access`). The same three fail on the unmodified baseline, so they are not caused by this change.
