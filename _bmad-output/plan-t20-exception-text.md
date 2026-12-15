---
title: 'T20: stop echoing raw exception text to users'
type: bugfix
ticket: ''
created: '2026-12-16'
status: built
baseline_revision: 'ca85e48922dc0ec9269b9f7ce5f187f2542cb19a'
route: 'oneshot'
route_source: 'auto'
risk: 'low'
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Traces:** ADV-33, ADV-34, EDGE-31

**Problem:** Catch-all `except Exception` blocks in the patients, users, reports and institution views put `str(e)` into flash messages, JSON bodies and context, leaking file paths and database details to the user.

**Approach:** Log each exception with `logger.exception(...)` and show a fixed generic message. Success: no user-visible `str(e)` remains in those catch-alls, and a test proves one case.

**Never:** No change to `ValidationError` messages (they are written for users), `Http404`/`PermissionDenied` text, `reports/tasks.py` (dead code), the detached export queue from ADV-33's fix, or management commands.

</frozen-after-approval>

## Implementation Notes

Oneshot: about 20 one-line substitutions of one pattern across four view files, plus one test.

## Verification

- `venv/Scripts/python.exe manage.py test reports patients.tests --noinput` (one run at a time)

## Review Triage Log

Review skipped as a mechanical, one-pattern change; the diff was read once by hand. Not done: ADV-33's request to move exports to a detached command (a separate, larger change); `video/views.py` and the `Http404`/`PermissionDenied` JSON replies were left as they are on purpose.
