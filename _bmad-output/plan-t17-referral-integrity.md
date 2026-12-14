---
title: 'T17: referral reply race, reply recipient, and patient matched by name'
type: bugfix
ticket: ''
created: '2026-12-13'
status: built
baseline_revision: '50c296dba4d5f767e547a8a33dab171e74378c40'
route: 'full'
route_source: 'auto'
risk: 'high'
review: 'quick'
review_source: 'pinned'
lenses_ran: ['quick']
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A reply can reopen a closed referral, a sender's own reply marks the referral Replied, and a reply by the sending institution's admin notifies the sender instead of the receiving clinician. The patient Referrals tab matches incoming referrals by baby name, so they can show on the wrong patient (ADV-39, ADV-40, EDGE-16..18, GAP-13).

**Approach:** Make reply and close state changes conditional on the referral not being closed, decide sides by institution, and show an incoming referral on a patient's tab only when its snapshot `patient_id` is that same record (a patient later moved to the receiving institution); all others stay in the inbox. No migration. Success: the new referral tests for each case pass along with the existing referral suite.

## Boundaries & Constraints

**Always:** Close stays sender-only (sending clinician or that institution's ADMIN). Status stays identical on both records. Snapshots stay immutable. Thread view and reply access rules are unchanged.

**Never:** No change to the clinician enumeration endpoint or inbox pagination (T18), or the notification views' `request.institution` access (T14). No fuzzy or name-only patient matching.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| R1 | Close lands during a reply | Referral closed after the reply view read it | Both records stay CLOSED; no message saved | 403 "referral is closed" |
| R2 | Sender side replies | `from_clinician` or sending ADMIN posts | Message saved; status unchanged | None |
| R3 | Receiver side replies | `to_clinician` or receiving ADMIN posts | Message saved; both records REPLIED | None |
| R4 | Sending ADMIN replies | ADMIN is not `from_clinician` | `to_clinician` notified at receiving institution | None |
| R5 | Close already closed | Second close, including concurrent | 200 panel; no extra notifications | None |
| R6 | Same baby name | Referral for another child named like a local patient | Not on the local patient's Referrals tab; still in inbox | None |
| R7 | Moved patient | Incoming snapshot `patient_id` is this record, now at the receiving institution | Shown on the tab as Received, even if the name has changed | None |

</frozen-after-approval>

## Code Map

- `referral/views.py:338-404` `referral_reply` -- status checked at :369, then unconditional `.update(status=REPLIED)` at :394-397
- `referral/views.py:451-480` `referral_close` -- read-then-update; signal sent even if another request already closed
- `referral/views.py:513-520` `patient_referrals_tab` -- `patient_name=patient.baby_name` match
- `referral/signals.py:73-78` -- recipient chosen by `sender_id == from_clinician_id`
- `referral/views.py:31-52` `_is_thread_participant` -- reuse, do not change
- `referral/utils.py:152-155` -- snapshot already stores `patient_id`
- `templates/referral/patient_referrals_tab.html` -- renders the timeline; entry shape stays
- `referral/tests/test_lifecycle.py` `LifecycleTestBase`, `test_patient_tab.py` `PatientTabTestBase` -- reuse fixtures

## Tasks & Acceptance

**Execution:**
- [x] `referral/views.py` -- reply: inside `transaction.atomic()`, update both records with `.exclude(status=CLOSED)` first; if none match, return 403 and save nothing; set REPLIED only for the receiving side -- R1-R3
- [x] `referral/views.py` -- close: conditional update; send `referral_status_changed` only when a row changed -- R5
- [x] `referral/signals.py` -- sender side is `sender_institution_id == sent.from_institution_id` -- R4
- [x] `referral/views.py` -- patient tab incoming query filters `to_institution` and `snapshot_data__patient_id=patient.id` -- R6, R7
- [x] `referral/tests/` -- cover R1-R7, plus GAP-13: a USER colleague at the sending institution gets 403 on close and its ADMIN can close
- [x] `CODE_REVIEW_FINDINGS.md` -- strike ADV-39, ADV-40, EDGE-16, EDGE-17, EDGE-18, GAP-13

**Acceptance Criteria:**
- WHEN a USER colleague of the sender posts close, the system shall return 403 and leave the status unchanged.
- WHEN the sending institution's ADMIN posts close, the system shall set both records to CLOSED.

## Implementation Notes

- `referral/signals.py`: the reply notification insert now has its own savepoint. Without it, a failed insert inside the new reply transaction silently rolled back the message and the status.
- The new tests are in `referral/tests/test_integrity.py`. Races are simulated (another close applied right after the view's first read), not run with real parallel requests.
- `test referral`: 83 run, 81 pass. The 2 failures in `test_notification_bell` also occur on the baseline revision.

## Plan Change Log

## Review Triage Log

| Finding | Verdict | Route | Evidence |
|---|---|---|---|
| Reply and close updates omit `last_edit_by` | low | patch | Confirmed: both `.update()` calls wrote no editor; fixed in `referral/views.py`, referral suite rerun. |
| "Referral is closed" 403 is not shown in the browser | medium | defer | Reply form uses `hx-swap="innerHTML"` with no htmx error override in `templates/` or `static/js/`; already true before this change. Not checked in a browser. |
| `notify_referral_received` has no savepoint inside the create transaction | medium | defer | `referral_initiate` creates `ReferralSent` inside `atomic()`; a swallowed DB error there would fail the following insert. Not changed by this build. |
| Verification says "all pass" but 2 tests fail | false | reject | Both are the known `test_notification_bell` failures in files this change does not touch. |

## Design Notes

A conditional update is used instead of `select_for_update()`, which SQLite ignores. Doing the update before creating the message, in one transaction, means a concurrent close either wins (0 rows, nothing saved) or waits.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test referral --noinput` -- expected: all pass
