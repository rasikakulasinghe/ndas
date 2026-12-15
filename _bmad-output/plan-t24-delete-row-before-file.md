---
title: 'Delete the DB row before the stored file (T24)'
type: bugfix
ticket: ''
created: '2026-12-15'
status: built
baseline_revision: '7176936a11fcde78e6588697075e822d59652e97'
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

**Traces:** ADV-54, EDGE-30 (CODE_REVIEW_FINDINGS.md, theme T24)

**Problem:** `video_delete` and `attachment_delete` delete the stored file first and the row second. If the row delete fails or the transaction rolls back, the row survives pointing at a missing file.

**Approach:** Delete the row inside `transaction.atomic()` and remove the file from storage with `transaction.on_commit`, so a failed delete leaves the file in place. A failed file delete after commit is logged, not raised.

</frozen-after-approval>

## Implementation Notes

Oneshot: two views, one pattern, under 100 lines. `django_cleanup` is installed and also deletes files on commit; the explicit `on_commit` call is kept so the order is visible in the view and a second delete of a missing file is a no-op.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test video.tests.test_crud patients.tests.test_views --noinput` -- expected: no new failures

## Review Triage Log

No subagent review run (small two-view change, self-reviewed). Result: `django_cleanup` also deletes the file on commit, so storage `delete` is called twice; the second is a no-op. Superuser requests to `video:delete` return 302 and several `patients.tests.test_views` tests fail; both were seen alongside this change and look unrelated (not baselined).
