---
title: "CR-16 Code cleanup"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "5d8021b4c37ff07687733135af90cb188c7ad1ef"
---

# CR-16 Code cleanup: result

F-210 is done. The user decided on 2026-12-31 that login alerts must work, so this story also contains that feature.

## Verification & AC Proof

| Part of F-210 | Implementation | Executed test | Observed result |
|---|---|---|---|
| Dead scripts | `static/js/manager.js`, `app-utils.js`, `video-manager.js` keep only code that runs | Browser, patient list with 240 records | Loading states appear and end, page box accepts 3 and refuses 9999, 33 of 33 tooltips start, no script error. The 9 list pages answer 200 |
| Unused templates | 9 files deleted; `src/base.html` lost a commented include | Search for each name; full suite | No reference left |
| Unused settings | `USE_ETAGS`, `USE_L10N`, `VIDEO_MAX_FILE_SIZE`, `VIDEO_ALLOWED_FORMATS`, `MEDIA_SUBDIRECTORIES`, `SILENCED_SYSTEM_CHECKS` | `check --deploy`, with and without `SECURE_PROXY_SSL_HEADER` | Same 5 warnings; W019 does not appear |
| Unused helpers | `log_and_suppress`, `getFileType`, `validateVideoMetadata`, `estimateCompressionSize`, `validateAttachmentSize`, `sanitize_sql_like_pattern`, `sanitize_search_query` | Import scan of all Python files | No caller |
| One `sanitize_filename` | `ndas/custom_codes/validators.py`, used by both upload forms | `test_filename_keeps_only_harmless_characters` in `tests/test_security.py` | pass |
| `suite()` functions | Already removed in CR-14 | Search | none |
| Login alerts | `is_new_device`, `send_login_alert_email` in `users/utils.py`; `track_user_login` in `users/middleware.py`; `login_alert.txt` | `users/tests/test_login_alert.py`, 9 tests, 6 failed before the change; live login from a second device | pass; one mail with working links |
| OQ-3 | `/test-js-fixes/` removed | HTTP request | 404 instead of 500 |

Full suite: 2,110 Django tests, 2,109 pass. 28 script tests pass (2 skipped, Linux only). `makemigrations --check` finds nothing.

The failure is `test_thirty_first_preview_view_is_rejected` (`backup`), also seen in CR-15. The limiter counts in fixed one-minute windows, and the test sends 31 requests in real time; it fails when they cross a window. Its class passed in a rerun. Fixed afterwards: this test and 11 others like it now run in one fixed window. With a clock that jumps 40 seconds per request, all 12 failed before and pass now.

## Review

Level `low`, inline by the builder. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them. One defect found by the tests and fixed: the first version deleted the `sanitize_filename` that the upload forms use.

## Rulings

- The one `sanitize_filename` follows the stricter of the two versions - the looser one kept `#`, `%`, quotes and hidden direction characters - names of uploaded backup archives now show `_` for spaces.
- A device is new when browser, system and device type together are new for the account - versions and addresses change on the same computer - a stranger with the same kind of device causes no alert.
- The mail is sent during the login, like the other mails - a login from a new device waits up to `EMAIL_TIMEOUT` when the mail server does not answer - move it to a background command if that is too slow.

## Known limits

- Real delivery through SMTP: `NOT VERIFIED`. The mail was written to a file.
- `password_reset_done.html` and `password_reset_sent.html` still repeat most of their CSS. They are in use.
