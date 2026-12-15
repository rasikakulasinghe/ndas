---
title: 'T15 - Preserve expired_username across the logout() session flush'
type: bugfix
ticket: ''
created: '2026-12-15'
status: built
baseline_revision: '48022fd0f0ac7606348255100e47219d512e005c'
route: oneshot
route_source: auto
risk: low
review: quick
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Five middleware sites (`users/middleware.py` 121 and 165; `institution/middleware.py` 168, 232, 259) store `request.session['expired_username']` and then call `logout()`, which flushes the session, so the value is lost. Nothing reads it either: `subscription_info` and `subscription_expired.html` never show the user (ADV-44, EDGE-11).

**Approach:** Set the key after `logout()` at every site, have `subscription_info` pop it into the context, and show it on the expired page. Success signal: after a subscription-expiry logout, the subscription page names the user, once.

</frozen-after-approval>

## Implementation Notes

Oneshot: about 30 lines across 4 files and one new test; the change is mechanical.

Files: `users/middleware.py`, `institution/middleware.py` (username set after `logout()` at five sites), `users/views.py` (`subscription_info` pops it into context), `templates/users/subscription_expired.html`, `institution/tests/test_middleware.py` (two tests). `institution.tests.test_middleware` and `users.tests.test_security`: 86 tests OK.

## Review Triage Log

No subagent reviewer was launched (this session has no instruction to spawn subagents). Self-review of the diff: no findings.
