---
title: 'EDGE-10: admin_required admits only ADMIN/SUPERADMIN/superuser'
type: bugfix
ticket: ''
created: '2026-12-17'
status: built
baseline_revision: 'dad086c9f78637f41183beaa2ed51bb500e280be'
route: oneshot
route_source: auto
risk: medium
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `admin_required` (`users/decorators.py`) admits any `is_staff` clinician to the user-management views, not only ADMIN users (CODE_REVIEW_FINDINGS.md EDGE-10).

**Approach:** Admit only `is_superuser` or `user_type` in (ADMIN, SUPERADMIN). This supersedes the 2026-12-11 decision to keep staff access; the user asked on 2026-12-17 to apply the finding's recommendation.

</frozen-after-approval>

## Implementation Notes

Oneshot: one-decorator change plus fixture/test updates; the change is under 100 lines.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test users --noinput` -- expected: pass
