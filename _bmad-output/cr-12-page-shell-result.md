---
title: "CR-12 Page shell and shared interface"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "3808b78216c22a0598efc72e0eeb6c91e159a264"
---

# CR-12 Page shell and shared interface: result

All 11 fixes are done (F-172 was already fixed before this story). There is no migration. Run `collectstatic` on deploy, because scripts and a style sheet changed.

## Verification & AC Proof

Tests are in `ndas/tests/test_page_shell.py`. "Chrome" is a check in a real browser with a throwaway database.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-071 | `templates/src/messages.html` | `test_each_level_has_its_own_colour`; failed and good sign-in in Chrome | pass |
| F-172 | Fixed before this story | - | - |
| F-173 | `templates/src/public_page.html` (new), `contact-developer.html` | `test_visitor_sees_the_contact_page`, `test_signed_in_user_keeps_the_shell`; Chrome | pass |
| F-174 | `static/js/logout-modal.js` | Chrome: Enter on Cancel closes the dialog without a submit; Enter on Confirm submits once | pass |
| F-175 | `static/js/main.js`, `main_sidebar_menu.html`, `problemlist/analysis.html`, `ndas-sidebar.css` | `SidebarTest` opens every menu item as admin and super admin; Chrome: an open filter and an open menu survive the poll | pass |
| F-176 | `help/article.html`, `ndas/templatetags/rich_text_tags.py` (new) | `HelpArticleTest`; Chrome | pass |
| F-177 | `subscription_update.html` | `test_subscription_page_says_staff_are_not_exempt` | pass |
| F-178 | `{% querystring %}` in six list pages (the GPA list was already correct) | `test_page_links_keep_the_search_text` | pass |
| F-179 | `user_view.html` | `test_actions_match_the_account_and_the_role`; Chrome | pass |
| F-207 | Files named in the report, and `500.html` | `SupportPagesTest`, `ProfileActionsTest`; Chrome: a broken logo becomes an icon, an expired session gives a clear message and then the login page | pass |
| F-208 | `patients`, `bookmark` and `hine` `manager.html` | `test_list_script_loads_once_after_jquery` | pass |

Full suites: 2,063 Django tests run, no failures (381 + 865 + 157 + 135 + 262 + 248 + 15, with separate databases). `makemigrations --check` finds no missing migration.

The new tests were also run on the old code: each fault that they cover fails there.

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them. No open findings.

## Rulings

- The "Export Data" button is removed, not changed to a CSV file - no requirement asks for this export - if wrong, add a CSV view. The view `user-activity-api` stays, but no page uses it now.
- The suspicious-IP icon is removed - it read a field that does not exist, and the model check would add queries for each row - if wrong, store a flag when the log row is written.
- The 404 page links to the search page and has no search box - the search needs a record type and a field.
- The server alone marks the sidebar item. It did not mark GM Assessment, GPA, Videos and Update Subscription correctly before; the old script hid that.

## Also fixed: exposed by this work

- The filters on Problem Analysis were built twice, and the list opened away from its box. Select2 gives its own element the class `select2`, so the setup ran on that element too.
- The text of the active sub-menu item was dark on dark.

## Known limits

- NOT VERIFIED: playback of a real help video. The test file was a placeholder.
- The script changes have no automated test. They were checked in Chrome only.
