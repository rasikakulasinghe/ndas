---
title: 'T18: restrict the clinician enumeration endpoint and paginate the referral inbox'
type: bugfix
ticket: ''
created: '2026-12-15'
status: built
baseline_revision: '504e0a58b7c2f3e0916ff7680d8332be22d77c15'
route: 'full'
route_source: 'auto'
risk: 'medium'
review: 'quick'
review_source: 'pinned'
lenses_ran: ['quick-inline']
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `get_institution_clinicians` lists clinician names at any institution id, including inactive ones, with no rate limit and no result cap, so a logged-in user can enumerate staff across the network. The referral inbox builds every thread in memory and renders them all (ADV-41, EDGE-19).

**Approach:** The endpoint returns clinicians only for an active institution that is not the caller's own, is rate limited, and returns at most a fixed number of options. The inbox paginates its merged thread list. Success: new tests for each case pass along with the existing referral suite.

## Boundaries & Constraints

**Always:** Response stays `<option>` HTML with escaped labels. The dropdown still lists active `UserType.USER` clinicians only. The self-referral and no-institution messages stay as they are. Inbox ordering (newest first), unread markers and thread panel links are unchanged.

**Never:** No change to `ReferralInitiateForm` validation, referral creation, reply/close (T17), or the notification views (T14). No new model fields or migration. No JSON API.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| C1 | Active institution | `to_institution` = active other institution | Select option plus its active USER clinicians | None |
| C2 | Inactive institution | `to_institution` = deactivated institution | Only the "Select clinician" placeholder, no names | None |
| C3 | Unknown id | `to_institution` = id that does not exist | Same as C2 | None |
| C4 | Own institution | `to_institution` = caller's institution | "Self-referral not permitted" | None |
| C5 | Rate limit | More than 30 requests a minute from one user | 429 | `ratelimit` default handler |
| C6 | Large institution | More than 100 matching clinicians | First 100 by name; the placeholder is followed by a disabled "Showing first 100" option | None |
| I1 | Long inbox | More than 25 threads | Page 1 shows the newest 25; `?page=2` shows the next | None |
| I2 | Bad page | `?page=abc` or `?page=999` | First page / last page, no error | None |

</frozen-after-approval>

## Code Map

- `referral/views.py:145-190` `get_institution_clinicians` -- add `@ratelimit`, active-institution check, cap
- `referral/views.py:193-253` `referral_inbox` -- merges sent and received into a Python list, sorts, renders all; paginate that list with `django.core.paginator.Paginator`
- `templates/referral/inbox.html:8,26-62` -- thread list loop and count badge; add page controls under the list
- `referral/urls.py:9` -- route name `get-institution-clinicians`; unchanged
- `templates/referral/initiate.html:34` -- HTMX caller; unchanged
- `referral/forms.py:15-23,39-46` -- already restricts to active institutions on submit; do not change
- `referral/tests/test_inbox.py` `InboxTestBase`, `test_initiation.py` `ReferralInitiateTestBase` -- reuse fixtures; new tests go in `referral/tests/test_enumeration.py`
- `institution/models.py:24` -- `Institution.is_active`

## Tasks & Acceptance

**Execution:**
- [x] `referral/views.py` -- clinician endpoint: `@ratelimit(key='user', rate='30/m')`, look up `Institution` with `is_active=True` (empty list when missing), cap at 100 with the notice option -- C1-C6
- [x] `referral/views.py` -- inbox: paginate `threads` 25 a page via `Paginator.get_page`; keep `thread_count` as the total -- I1, I2
- [x] `templates/referral/inbox.html` -- Bootstrap 4 previous/next controls shown only when there is more than one page
- [x] `referral/tests/test_enumeration.py` -- cover C1-C6, I1, I2
- [x] `CODE_REVIEW_FINDINGS.md` -- strike ADV-41 and EDGE-19

**Acceptance Criteria:**
- WHEN a user requests clinicians for an inactive or unknown institution, the system shall return no clinician names.
- WHEN a user makes more than 30 clinician requests in a minute, the system shall return 429.
- WHEN the inbox holds more than 25 threads, the system shall render 25 threads per page and keep the total count in the badge.

## Implementation Notes

- C5: `RatelimitMiddleware` is not registered, so a blocking `@ratelimit` yields Django's generic 403, not 429. The view uses `block=False` and returns 429 explicitly when `request.limited`.
- Review: no subagent was launched; the quick lens was done as an inline self-review of the diff. Nothing deferred.

## Plan Change Log

## Review Triage Log

## Design Notes

The cap is a plain slice of the queryset, not a paged endpoint: the dropdown is a single `<select>`, so paging it would need a new UI. Any logged-in user can still list clinicians at an active other institution, because that is what the referral form needs; this change only closes the inactive-institution case and bounds the volume. Pagination uses the merged Python list because the two querysets are different models.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test referral --noinput` -- expected: all new tests pass; the 2 known `test_notification_bell` failures may remain (they fail on the baseline too)
