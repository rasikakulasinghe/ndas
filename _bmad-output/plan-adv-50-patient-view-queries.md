---
title: 'ADV-50: patient_view timeline reuses already-loaded relations'
type: refactor
ticket: ''
created: '2026-12-17'
status: built
baseline_revision: '6f0483f7fd7334ea4e6ac7f64ebf523b82024640'
route: oneshot
route_source: auto
risk: low
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Traces:** ADV-50 (deferred-work.md)

**Problem:** `patient_view` materialises the 7 relation lists, then `get_patient_timeline_events` queries the same 7 relations again (14 queries where 7 suffice).

**Approach:** Let `get_patient_timeline_events` accept the already-loaded lists as optional keyword arguments and use them in place of its own queries; `patient_view` passes them. Timeline output is unchanged. The full lists stay because the template renders a delete modal per record (`var_*`); reworking that is out of scope.

</frozen-after-approval>

## Implementation Notes

Oneshot: ~30-line change in two files plus a query-count test. Files: `patients/timeline_utils.py`, `patients/views.py`, `patients/tests/test_timeline_utils.py`.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test patients.tests.test_timeline_utils --noinput` -- expected: OK

Review skipped (small two-file change, diff read by hand; no subagent launched). `patients.tests.test_views` (34) and `test_timeline_utils` (3) pass. ADV-50's full-list loading remains by design: the template renders a delete modal per record; paging that is a separate change.
