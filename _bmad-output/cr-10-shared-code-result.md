---
title: "CR-10 Shared code: text cleaning, errors, logging"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "eaee181ae037de4f21c40ce7a47cb9f5f9536594"
---

# CR-10 Shared code: result

All 11 fixes are done. F-172 (empty 429 page, story CR-12) is done too, because F-161 sends more users to that page.

**Do at the deploy:**

1. Run `manage.py migrate`. Three migrations repair text that was stored as `&lt;` or `&amp;`. In-app backup archives made before this no longer restore (`schema_mismatch`), so make a new backup after it.
2. Set up logrotate (`DEPLOYMENT.md` 1.8.3 for cPanel, Performance Optimization for a VPS). The app no longer rotates its logs in production, so without this step they grow without limit.
3. Run `manage.py check --deploy`. If it reports `ndas.E001`, install libmagic (`libmagic1`).
4. Run `collectstatic`, because `delete-confirmation.js` changed.
5. Text that F-069 deleted before this fix cannot be restored. Check important notes that contain `<` against the paper record.

## Verification & AC Proof

Tests are in `ndas/tests/test_shared_code_fixes.py`.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-069 | `_HTML_TAG_RE`, `sanitize_text_input` in `ndas/custom_codes/validators.py` | `test_clinical_text_is_unchanged`, `test_html_tags_are_removed`; a note saved through the running server | pass; stored as typed |
| F-159 | `sanitize_plain_text`; `patients/forms.py`, `video/forms.py`; `ndas/custom_codes/text_repair.py`; migrations `patients/0015`, `users/0012`, `video/0008` | `test_forms_keep_clinical_text`, `test_migrations_repair_the_rows`; `patients/0015` run on a scratch database | pass |
| F-160 | `calculate_age_string` | `test_months_weeks_and_days` | pass |
| F-161 | `handle_view_errors`; `video/views.py`; `templates/403.html` | `test_answers_with_their_own_page_pass_through`, `test_missing_institution_is_a_403`; 404 and 429 from the running server | pass |
| F-162 | `delete_patient` and dialog text in `ndas/custom_codes/delete_helpers.py` | `test_patient_warnings_count_the_assessments`, `test_deleting_a_patient_deletes_its_bookmarks`, `test_delete_dialog_details` | pass |
| F-163 | `ndas/checks.py`, `ndas/apps.py`; `DEPLOYMENT.md` | `LibmagicCheckTest` | pass |
| F-164 | `SecurityHeadersValidationMiddleware` removed | `test_security_headers_are_sent` | pass |
| F-165 | `handler500` in `ndas/views.py` | `test_500_page_needs_no_user_and_no_database` | pass |
| F-166 | `LOGGING` in `ndas/settings.py`; `DEPLOYMENT.md` | `LoggingTest` | pass |
| F-172 | `templates/errors/rate_limited.html` | `test_403_and_429_pages_show_their_text`; page image checked by eye | pass |
| F-204 | nine views in `patients/views.py` | `test_missing_institution_is_a_403` (four of the nine) | pass |
| F-205 | `AdditionalSecurityHeadersMiddleware`; setting and package removed | `test_security_headers_are_sent` | pass |

Full suites: 2,029 Django tests pass (2 skipped), in four parts with separate databases (616 + 611 + 512 + 290). `makemigrations --check` finds no missing migration.

16 of the 22 new tests fail on the old code. The other 6 test new helpers or guard behavior that must not change.

In one earlier run, `test_thirty_first_fragment_poll_is_rejected` (`backup`) failed once. It passed in both later runs. The probable cause is that its 31 requests crossed the end of a one-minute rate-limit window.

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them.

Fixed during the review: the cleaner removed the word `data:` from text such as "Lab data:pending". It now removes only real `data:` addresses.

## Rulings

- HTML tags are still removed, but only known tag names with valid attributes - existing tests and `CLAUDE.md` require it - if wrong, an unknown tag stays visible as harmless text.
- `ndas.E001` appears only in `check --deploy` - a normal check would also stop `migrate`, backups and exports on a server without libmagic - if wrong, nobody notices until that command runs.
- The header check is a test, not the first middleware - the middleware order is fixed.
- Only development rotates its own logs - in production several processes write one file.
- App INFO lines are now written, so three of them no longer name a video, a video file or a problem.
- Deleting a patient also deletes other users' bookmarks of that patient and its records - the dialog promised it. Deletion in Django admin leaves them.
- Tests that expected a redirect for a missing record or a rate limit now expect 404 or 429.

## Known limits

- NOT VERIFIED on PostgreSQL or Linux: `WatchedFileHandler` with logrotate, and the cPanel cron line.
- The delete dialog's new 429 message was not tested in a browser.
