---
title: "CR-07 Referrals and notifications"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "580032a8adaf59c54f8f8c16cc993944dce51e36"
---

# CR-07 Referrals and notifications: result

Decision F-014 and all 15 fixes are done. There is no migration and no new setting.

**Changed for users:** a session now ends after one hour without use, also when a page stays open. Typing, moving the pointer and a running upload count as use.

## Decision by the user

F-014: an institution in its grace period cannot send new referrals. It can still open, answer and close existing ones.

## Verification & AC Proof

Tests are in `referral/tests/test_referral_fixes.py` unless another file is named. "Idle" is `users/tests/test_idle_session.py`. "Browser" is a run in Chrome on a scratch database with invented data.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-014 | `_new_referrals_blocked` in `referral/views.py` | `test_grace_period_refuses_a_new_referral`, `test_grace_period_still_allows_a_reply` | pass |
| F-054 | `templates/referral/initiate.html` | `test_the_options_replace_those_of_the_select_and_not_the_select`; browser: referral sent at the first try | pass |
| F-055 | `_thread_messages` in `referral/views.py` | `test_receiver_reads_the_referral_message`; browser | pass |
| F-056 | `_render_thread`, `templates/referral/thread.html` | `test_a_link_opens_a_full_page_and_htmx_gets_the_panel`; browser: reply sent from a notification link | pass |
| F-057 | `referral/utils.py` | `SnapshotTest`; browser | pass |
| F-058 | `templates/src/navbar.html` | `test_panel_loads_on_a_native_event`; browser: the list opens on click | pass |
| F-059 | `UserActivityMiddleware`, `static/js/event-handlers.js` | Idle `IdleSessionTest`; browser: an idle session goes to login at the next poll | pass |
| F-134 | `UserActivityMiddleware.process_response` | Idle `FragmentRedirectTest` | pass |
| F-135 | `referral_inbox`, `patient_referrals_tab` | `AdminHandlingTest` | pass |
| F-136 | `referral_reply`, `ReferralReplyForm` | `test_rejected_reply_keeps_its_text_and_explains`; browser | pass |
| F-137 | `_user_name` in `referral/views.py` | `test_thread_opens_after_its_people_are_deleted` | pass |
| F-138 | `ReferralInitiateForm` | `test_error_page_lists_no_clinicians_of_a_forbidden_institution` | pass |
| F-139 | `find_clinicians`, `get_institution_clinicians` | `test_search_reaches_a_clinician_beyond_the_first_hundred`; browser | pass |
| F-140 | `ReferralCloseForm`, `referral_close` | `test_outcome_reaches_both_sides`; browser | pass |
| F-141 | `ReadOnlyAdmin` in `referral/admin.py` | `test_django_admin_cannot_change_a_referral` | pass |
| F-201 | `referral/signals.py`, `notification_count`, `templates/referral/inbox.html` | `test_notice_names_who_closed_it`, `test_sidebar_counts_referrals_and_the_bell_counts_everything`; browser: thread opened with Enter | pass |

Full suites: 1,900 Django tests and 15 script tests pass (2 script tests skipped). The Django tests ran in five parts, each with its own database. Against the old code, 25 of the checks in the new referral test file fail and 5 stop with an error.

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them.

Fixed during the work: replies would have appeared a second time as page alerts on the full thread page; an empty BHT or NNC number was shown as "None"; a missing receiver stopped the closure notice to the sender.

## Rulings

- A snapshot that cannot be built stops the referral, with an error message - the receiver has no other source - if wrong, one broken record blocks its referral.
- Every redirect of an HTMX request now moves the whole page, not only on the polled view - all fragments had the same fault.
- Referrals are fully read-only in Django admin, not only the named fields - the two sides must agree - a wrong clinician can no longer be corrected there.
- The closure outcome is optional.
- Opening a thread marks its notifications read.
- `test_failed_notification_keeps_the_reply` now causes a real insert error - a missing clinician is no longer an error.

## Known limits

- Referrals sent before this change keep their old snapshot. The page says that problem names and the DA, CDIC and GPA findings are missing.
- A long upload was not run past one hour: NOT VERIFIED. The activity signal itself was checked in the browser.
- Without scripts, nothing reports activity between two page loads.
- NOT VERIFIED on PostgreSQL: only SQLite was used.
