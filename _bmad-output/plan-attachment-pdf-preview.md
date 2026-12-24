---
title: 'Show the inline PDF preview on the attachment page'
type: bugfix
ticket: ''
created: '2026-12-24'
status: built
baseline_revision: '8fe3dedfd9eccc9897f63646c1ecde9bdb1c53d6'
route: oneshot
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The attachment page embeds PDFs in an iframe, but the page's `frame-src 'none'` and the file's `X-Frame-Options: DENY` both block it, so staff see an empty frame.

**Approach:** Allow same-site framing for this one case. The attachment page sends `frame-src 'self'`, and authorized PDF responses from `/media/` send `X-Frame-Options: SAMEORIGIN`.

**Decided by the user (2026-12-24):** Relax the headers narrowly instead of removing the preview. The global settings stay `'none'` and `DENY`, other media types stay `DENY`, and the login and institution checks do not change.

**Success signal:** A PDF attachment renders inside the attachment page in a real browser.

</frozen-after-approval>

## Implementation Notes

- Risk is medium: the change relaxes a clickjacking header, but only for PDFs and only to the same origin.
- Probed in Chrome and Edge before coding: each header alone still blocks the frame, both together render it. The PDF response's own CSP (`object-src 'none'`) does not stop the viewer.
- `csp_replace`, not `csp_update`: updating would append and send `frame-src 'none' 'self'`.

- Changed `patients/views.py`, `institution/views.py` and `patients/tests/test_attachment_scan.py`. The new framing test fails on the old code.
- Checked the real attachment page in Chrome through a live test server: the PDF renders in the frame.

## Review Triage Log

| # | Finding | Verdict | Route | Evidence |
|---|---------|---------|-------|----------|
| 1 | In `x-accel` mode, `X-Frame-Options` does not reach the browser | medium | patch (comment), defer (config) | The documented Nginx location has no `add_header`; the header loss itself was not run here. It predates this change and does not block the preview. The new comment implied the mode was covered, so it was corrected. |
| 2 | The `x-accel` subtests check only Django's response | low | reject | True, but they test what Django controls. Browser delivery needs a real Nginx; see 1. |
| 3 | The ledger still lists the PDF preview item | low | reject | True, but this workflow does not edit old ledger entries. Reported to the user. |

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test patients.tests.test_attachment_scan institution.tests.test_file_storage tests.test_security --noinput` -- expected: pass
