---
title: 'Finish the deferred media fixes'
type: bugfix
ticket: ''
created: '2026-12-24'
status: built
baseline_revision: '139f5daca25aa8c950c12434b33a90621f7560a4'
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

**Problem:** Three entries in `deferred-work.md` are still open: an infected attachment can still be reached from its edit page and by URL; media sent in `django` mode cannot be revalidated, so browsers download it again; and the documented Nginx config drops `X-Frame-Options` from media in `x-accel` mode.

**Approach:** Do not link the file on the edit page, and refuse infected attachments in `protected_media_view` for everyone. Send an `ETag` and answer 304 when it matches, without breaking range requests. Copy the header in the documented Nginx location.

**Decided by the user (2026-12-24):** Fix all the entries in one run, and skip any already done. The PDF preview entry is already fixed in commit 139f5da.

**Success signal:** An infected file is refused in both serving modes; a repeat request gets 304 while video seeking and the PDF preview still work in a real browser; Nginx with the documented location sends `X-Frame-Options`.

</frozen-after-approval>

## Implementation Notes

- Risk is medium: every media file goes through this view.
- Oneshot: under 100 lines of code, in a few known places.
- Strong ETag, not the weak one the ledger suggested: Chrome and Edge do send `If-Range` with it, and a strong one lets the range be honoured.
- A plain range request gets no ETag. Measured in Chrome over two page loads with three seeks each: 35 video requests before, 110 with the ETag on every response, 40 with this rule. Images and PDFs get 304 on the second load either way. It also leaves Safari's video requests as they were.
- A 304 replaces the cached headers, so the PDF's `SAMEORIGIN` is now decided by path; otherwise the preview would break on the second visit.
- `X-Content-Type-Options` is lost in Nginx the same way as `X-Frame-Options`, so the documented location copies both. Checked with `curl` on Nginx 1.28.0 and a stub upstream: both headers are missing without the lines and present with them on 200, 206, 304 (frame header checked) and 404.
- Not tested: Safari and Firefox.

## Review Triage Log

| # | Finding | Verdict | Route | Evidence |
|---|---------|---------|-------|----------|
| 1 | On Windows, a changed filename case gets past the infected check | low | reject | True on NTFS only. It needs a signed-in user of the same institution to edit the URL on purpose; production servers are Linux. Matching every NTFS alias would add more than a simple correction. |
| 2 | In `x-accel` mode a browser may reuse a cached infected file without asking | medium | patch | Django set no `Cache-Control` there. Now sends `private, no-cache`, except on range requests; Nginx 1.28.0 passes it on. Video ranges keep the old caching. |
| 3 | `If-Unmodified-Since` always gets 412 | low | patch | Confirmed in `django/utils/cache.py`: without `last_modified` the check always fails. The file date is now passed. |
| 4 | `DEPLOYMENT.md` 1.6.2 describes the old infected-file behaviour | low | patch | Text updated. |
| 5 | The finished entries are still in the ledger | low | reject | True, but this workflow does not edit old ledger entries. Reported to the user. |

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test patients.tests.test_attachment_scan institution.tests.test_file_storage --noinput` -- expected: pass
