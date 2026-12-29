---
title: "CR-11 Problem list"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "99f4787466d588cd87812dd1255dd06382e71bf9"
---

# CR-11 Problem list: result

All 7 fixes are done. There is no migration and no deploy step.

## Verification & AC Proof

Tests are in `problemlist/tests.py`, class `ProblemListFixesTest`.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-070 | `view.html`, `manager.html`, `analysis.html`, `_problem_list_section.html` in `templates/problemlist/` | `test_only_resolved_and_inactive_rows_are_grey`, `test_reactivate_is_offered_only_for_closed_problems`; problem list and problem page in Chrome | pass |
| F-167 | `problem_status_change` in `problemlist/views.py`; `view.html` | `test_quick_button_shows_the_new_status`, `test_repeated_status_is_not_saved_or_logged`; "Mark as Resolved" clicked in Chrome | pass |
| F-168 | `_save_and_log_status`, `problem_edit` in `problemlist/views.py` | `test_status_change_on_the_edit_form_is_logged`, `test_edit_without_status_change_logs_nothing`, `test_edit_is_rolled_back_if_the_log_fails` | pass |
| F-169 | `analysis.html` | `test_analysis_keeps_the_date_filters` | pass |
| F-170 | `ProblemForm` in `problemlist/forms.py`; `problemlist/views.py`; `add.html`, `edit.html` | `test_today_is_the_local_date`, `test_form_scripts_fill_in_the_local_date`, `test_export_prints_the_local_creation_time`; script on the edit form in Chrome | pass |
| F-171 | `ProblemForm.clean` | `test_resolved_problem_can_be_reopened_with_later_dates`, `test_resolved_date_is_still_checked_while_resolved` | pass |
| F-206 | `problem_action_add`, `problem_delete`; `problemlist/urls.py`; `problemlist/models.py` docstring | `test_add_action_page_shows_recent_actions`, `test_confirmation_page_delete_is_logged`, `test_non_numeric_id_is_404` | pass |

Full suites: 2,045 Django tests run, no failures, 2 skipped (249 + 553 + 616 + 612 + 15, with separate databases). `makemigrations --check` finds no missing migration.

14 of the 16 new tests fail on the old code. The other 2 guard behavior that must not change.

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them. No open findings.

## Rulings

- The quick buttons are now plain forms that return to the problem page, not HTMX with `HX-Refresh` - the result is the same, and an error now shows its page - if wrong, only the page load differs. `_problem_row.html` had no other user, so it is deleted.
- The scripts use the server's local date, not the browser's - the form checks against the same date - if wrong, a page left open past midnight fills in the previous day.
- The model default of `date_identified` is unchanged; the form sets its own start value - a changed default needs a migration, and that makes older in-app backups unusable (`schema_mismatch`).
- "Created At" and the file name of the Excel export also use local time - same cause as F-170, but the report did not name them.
- A refused delete on the confirmation page is logged too.

## Known limits

- NOT VERIFIED on PostgreSQL: the row lock that makes a double click log once. SQLite ignores it.
- Status changes made on the edit form before this fix are not in the timeline and cannot be restored.
- In the browser check, the confirmation dialog was answered by a script.
