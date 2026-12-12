---
title: 'T6: set added_by/last_edit_by in the remaining create/edit views'
type: bugfix
ticket: ''
created: '2026-12-11'
status: built
baseline_revision: 'd99197285976cb07e740c5a3250fadf3e0f2d91e'
route: full
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: ['CODE_REVIEW_FINDINGS.md', 'AGENTS.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Traces:** ADV-35, EDGE-28, GAP-04 (theme T6 in CODE_REVIEW_FINDINGS.md)

**Decision (2026-12-11):** GAP-05 (root `tests/test_integration.py` broken) is deferred to `deferred-work.md`, not fixed here. Implementation and review may use subagents.

**Problem:** Seven views save `UserTrackingMixin` records without setting `added_by` and/or `last_edit_by`. A staff creator is then denied delete by `has_delete_permission()`, and timelines show "Unknown". No test catches it.

**Approach:** Set `added_by = request.user` on create and `last_edit_by = request.user` on create and edit before each save, and add view-level regression tests asserting both fields, plus creator-can-delete for DA and GPA.

**Success signal:** New tests POST to each affected endpoint and find both tracking fields set to the requesting user. A staff creator of a DA or GPA record gets a permitted delete.

## Boundaries & Constraints

**Always:** Assign tracking fields in the view, before `.save()` (AGENTS.md pattern). Never overwrite `added_by` on edit. Tests use `force_login`, set fixture tracking fields manually, and use the STATIC_OVERRIDE `override_settings` when a full template renders.

**Never:**
- Fix `bookmark_add`'s missing `added_by` or bookmark ownership semantics. That is T5 (ADV-17).
- Add method guards, rate limits or validation to `problem_status_change`. That is T21.
- Touch attachment metadata on replace (T7) or delete ordering (T24).
- Add a `save()` override, signal or middleware to auto-populate the fields.
- Create `problemlist/tests/`. Add to the existing `problemlist/tests.py`.
- Touch `tests/test_integration.py` (GAP-05, deferred).

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| ADV-35 | DA create | staff POSTs valid `da-assessment-add` | record `added_by` = `last_edit_by` = user | No error expected |
| ADV-35 | DA edit by another user | record added by A; B POSTs `da-assessment-edit` | `added_by` stays A, `last_edit_by` = B | No error expected |
| ADV-35 | GPA create / edit | same as the DA rows for `gpa-add` / `gpa-edit` | same | No error expected |
| ADV-35 | Bookmark edit | owner POSTs `bookmark-edit` | `last_edit_by` = owner; `added_by` unchanged | No error expected |
| ADV-35 | Problem status change | POST `problem-status-change` with a valid status | problem `last_edit_by` = user; new ProblemAction has `added_by` = `last_edit_by` = user | Invalid status: nothing saved, as today |
| ADV-35 | Problem action add | POST valid `problem-action-add` | ProblemAction `added_by` = `last_edit_by` = user | No error expected |
| EDGE-28 | Attachment upload | POST `attachment-add` | `last_edit_by` = user (as well as `added_by`) | No error expected |
| GAP-04 | Creator deletes own record | staff (non-superuser) created DA / GPA via the view | `has_delete_permission(user, obj)` is True | No error expected |

</frozen-after-approval>

## Code Map

- `patients/views.py:3169` `da_assessment_add` -- `da_record` saved at ~3178 with no tracking fields.
- `patients/views.py:3218` `da_assessment_edit` -- `da_record.save()` ~3231, no `last_edit_by`.
- `patients/views.py:3617` `gpa_add` -- `gpa_record.save()` ~3626, no tracking fields.
- `patients/views.py:3647` `gpa_edit` -- bare `form.save()` ~3660. Switch to `commit=False`, set `last_edit_by`, then save. GPA uses `discharged_authorized_by` as well; leave that alone.
- `patients/views.py:1732` `bookmark_edit` -- `selected_bm.save()` ~1772.
- `patients/views.py:2082-2093` `attachment_add` -- `Attachment(... added_by=request.user)`. Add `last_edit_by=request.user`.
- `problemlist/views.py:337` `problem_status_change` -- `problem.save()` ~366 and `ProblemAction.objects.create(...)` ~369. Set `problem.last_edit_by`, and pass `added_by`/`last_edit_by` to the create.
- `problemlist/views.py:412` `problem_action_add` -- `action.save()` ~433.
- Reference pattern: `patients/views.py:2364-2366` (CDIC add), `2419` (CDIC edit), `problemlist/views.py:85-87`, `152-153`.
- `ndas/custom_codes/delete_helpers.py:54-57` `has_delete_permission` -- consumer that keys on `added_by`.
- `patients/tests/test_views.py` -- fixture patterns: `STATIC_OVERRIDE` at line 18, `force_login`. Read DA and GPA form `Meta.fields` / `clean()` in `patients/forms.py` (~901, ~995) to build valid POST data.
- `problemlist/tests.py` -- existing patient and problem fixtures to copy.
- `AGENTS.md` Known pitfalls -- the sentence "Still missing today in `da_assessment_add/edit`, ..." becomes stale once this lands.
- Don't change: `bookmark_add` (T5), `problem_status_change`'s decorators (T21).

## Tasks & Acceptance

**Execution:**
- [x] `patients/views.py` -- set tracking fields in `da_assessment_add`, `da_assessment_edit`, `gpa_add`, `gpa_edit` (to `commit=False`), `bookmark_edit`, `attachment_add` -- ADV-35, EDGE-28
- [x] `problemlist/views.py` -- set tracking fields in `problem_status_change` (problem + action) and `problem_action_add` -- ADV-35
- [x] `patients/tests/test_tracking_fields.py` (new) -- tests for the DA, GPA, bookmark-edit and attachment rows in the matrix, including creator-can-delete -- GAP-04
- [x] `problemlist/tests.py` -- new test class for the status-change and action-add rows -- GAP-04
- [x] `AGENTS.md` -- drop the "Still missing today in ..." sentence from the `added_by`/`last_edit_by` pitfall; keep the rule -- doc no longer true
- [x] `CODE_REVIEW_FINDINGS.md` -- strike the ADV-35, EDGE-28 and GAP-04 headings (per its "How to use" step 6) -- tracking

**Acceptance Criteria:**
- WHEN the affected app test suites run, the system shall pass every new test, and every previously passing test shall still pass.
- WHEN a grep for `.save()` in the seven listed views runs, each save of a tracking-mixin record shall be preceded by a `last_edit_by` assignment.

## Implementation Notes

- `gpa_edit` now calls `form.save(commit=False)`, sets `last_edit_by`, `save()`, then `form.save_m2m()` (the form has no M2M fields today; kept so the commit=False switch can't silently drop one later).
- Red check: with the view changes stashed, 10 of the 11 new tests fail; the invalid-status test passes either way by design (it pins the "nothing saved" behaviour).
- `problemlist` has 3 pre-existing failures at baseline `d991972` (`ProblemViewTest.test_problem_delete_permission_own_record`, `test_problem_delete_permission_superuser`, `test_unauthenticated_access`), unchanged by this work.
- CODE_REVIEW_FINDINGS.md step 6 asks to note the commit; nothing is committed yet, so no hash is recorded.

## Plan Change Log

## Review Triage Log

| # | Location | Finding | Verdict | Evidence | Route |
|---|----------|---------|---------|----------|-------|
| 1 | `AGENTS.md` Known pitfalls | After dropping "Still missing today…", nothing warns that `bookmark_add` still omits `added_by`/`last_edit_by` | low | `patients/views.py` ~1476 `Bookmark.objects.create(... owner=request.user)` sets neither field; fixing it is T5 | defer (fix edits an agent-context file) |
| 2 | `CODE_REVIEW_FINDINGS.md` 266/564/748 | Struck headings carry no commit note (its step 6) | low | True, but no commit exists yet; the hash is added at commit time | handled at commit, no code change |
| 3 | `CODE_REVIEW_FINDINGS.md` line 36 | T6 theme row still lists GAP-05 with no deferral pointer | low | GAP-05 is in `deferred-work.md` but the theme table doesn't say so | patch |
| 4 | `patients/tests/test_tracking_fields.py` bookmark fixture | `last_edit_by` left null, against AGENTS.md fixture rule | low | Fixture sets only `added_by=self.editor` | patch |
| 5 | `patients/tests/test_tracking_fields.py:83` | `mkdtemp` at import leaves a dir when the module is imported but its classes don't run | low | Real, but only on partial runs of an imported module; fix adds setUpClass plumbing | reject (low, unlikely, not a direct correction) |
| 6 | `patients/tests/test_tracking_fields.py` creator-can-delete tests | Calls `has_delete_permission` directly, not via delete views; no 302 assert on setup POST | false | Matrix GAP-04 row specifies exactly `has_delete_permission(user, obj)` is True; a failed create surfaces as `DoesNotExist`, still a failure | reject |

## Verification

**Commands:**
- `rm -f test_db.sqlite3*; venv/Scripts/python.exe manage.py test patients.tests.test_tracking_fields --noinput` -- expected: all pass
- `venv/Scripts/python.exe manage.py test problemlist --noinput` -- expected: all pass
- `venv/Scripts/python.exe manage.py test patients --noinput` -- expected: no new failures against the baseline
