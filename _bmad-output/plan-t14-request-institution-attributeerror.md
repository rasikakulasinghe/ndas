---
title: 'T14: request.institution AttributeError in Phase 1 (referral bell, activity logs)'
type: bugfix
ticket: ''
created: '2026-12-15'
status: done
baseline_revision: '33f9176210c1e7d52949d792e8d978a03255c230'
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

**Problem:** With `MULTI_INSTITUTION_ENABLED=False` (or on paths the middleware skips), `request.institution` is never set. The four referral notification views (`notification_count`, `notification_panel`, `notification_mark_read`, `notification_mark_all_read`) and `admin_activity_logs` read it directly and raise `AttributeError` (a 500 on the navbar bell, polled every 60 s). `admin_activity_logs` also filters `user__institution=None` for a non-superuser admin with no institution, which lists superusers' logins.

**Approach:** Referral views resolve the institution with the existing `resolve_institution(request)`; with no institution, `notification_count` returns an empty fragment, the panel renders empty, mark-read 404s, mark-all-read does nothing. `admin_activity_logs` reads the institution with `getattr`, falling back to the admin's own, and returns `.none()` when there is none.

</frozen-after-approval>

## Implementation Notes

Oneshot: about 30 lines in two views files plus tests. Findings: ADV-38, ADV-47, EDGE-15.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test referral.tests.test_notification_bell referral.tests.test_notification_panel users.tests.test_security --noinput` -- expected: pass
Subagent review not run (no instruction to spawn one); self-reviewed. The two NotificationCountViewTest badge failures predate this change.
