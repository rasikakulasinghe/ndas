---
title: "CR-05 Accounts, login and audit"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "0219ea7eb29f4fce24adc061dfc279d9080f0515"
---

# CR-05 Accounts, login and audit: result

Decision F-004 and all 23 fixes are done. F-215 (device text on PostgreSQL) is fixed too. There is no migration.

**On each server:** add the daily `purge_user_activity` cron line from `DEPLOYMENT.md`. Its first run deletes all login and activity logs older than 90 days.

## Verification & AC Proof

Tests are in `users/tests/test_accounts.py` unless another file is named. "Browser" is a run in Chrome on a scratch database.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-004 | `has_delete_permission`, `video_view`, patient delete buttons | `DeleteOwnRecordTest`; `ndas/tests/test_delete_helpers.py`; `video/tests/test_crud.py`: colleague sees the video, other institution gets 404 | pass |
| F-047 | `RateLimitedPasswordResetView` | `PasswordResetLimitTest` | pass |
| F-048 | `userEdit`, `is_user_admin` | `EditOthersProfileTest` | pass |
| F-049 | `loginPage` | `GlobalSubscriptionTest` | pass |
| F-050 | `request_email_verification`, `login.html` | `VerificationMailTest`; browser: reason and resend button shown | pass |
| F-051 | `CustomUser.save`, `CustomUserAdmin` | `DemotionTest` | pass |
| F-052 | `users/admin.py` | `test_no_page_shows_a_session_key` | pass |
| F-111 | `admin_login`, signal receivers in `users/middleware.py` | `AdminLoginTest`; browser: user without access gets a message, no loop | pass |
| F-112 | `reset_email_verification`, `UserDetailsMixin.save` | `test_old_link_does_not_verify_a_new_address`, `test_admin_change_of_address_resets_verification` | pass |
| F-113 | `admin_user_edit` | `test_status_changes_are_recorded` | pass |
| F-114 | `ADMIN_ACTION`, `track_failed_login`, `user_activity.html` | `test_failed_login_is_shown_to_the_account_owner`, `test_admin_action_has_its_own_label`, `test_verification_is_not_logged_as_a_login` | pass |
| F-115 | `_login_username_key` | `LoginLimitTest` | pass |
| F-116 | `UserSessionAdmin` | `DjangoAdminSessionTest` | pass |
| F-117 | `get_account_institution` | `SingleInstitutionModeTest` | pass |
| F-118 | `UserDetailsMixin`, password checks in the forms | `AdminFormChecksTest` | pass |
| F-119 | `admin_user_edit` | `test_admin_cannot_deactivate_own_account` | pass |
| F-120 | `userChangePassword`, `user_change_password.html` | `test_rejected_change_explains_why`; browser | pass |
| F-121 | `password_reset_form.html` | `test_reset_page_shows_errors_then_works_once`, `test_dead_link_offers_a_new_one` | pass |
| F-122 | `PASSWORD_HELP_TEXT` and page hints | `test_hints_match_the_rule` | pass |
| F-123 | `user_edit.html`, `app-utils.js` | `PhoneFormattingTest`; browser: a +94 number is saved unchanged | pass |
| F-124 | `purge_user_activity`, `UserSession.expiry_cutoff` | `PurgeTest` | pass |
| F-125 | `subscription_update`, `SubscriptionAdmin` | `test_subscription_change_names_who_made_it`, `test_subscription_change_in_django_admin_names_who_made_it` | pass |
| F-197 | `logoutPage`, logout dialog, `resend_verification_email`, `<int:pk>` routes | `LogoutTest`, `test_resend_never_shows_which_addresses_exist`; browser: logout with the button and Enter | pass |
| F-198 | `institution/middleware.py` | `GlobalSubscriptionTest` | pass |

Full suites: 1,862 Django tests and 15 script tests pass (2 script tests skipped). The Django tests ran in four parts, each with its own database; one test was added after that run and passes in its own suite.

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them.

Fixed during the work: the audit note is cut to its column length; the change-password page showed its message twice and a blank position; the profile page no longer offers "Edit Profile" to users who may not use it.

## Rulings

- F-004: rights follow role and institution (user decision) - everyone deletes what they added, with their password - institution admins get no extra delete right.
- A new account gets a verification link and is not verified automatically - a wrong address would otherwise be trusted for password reset - if the mail fails, the admin is told what to do.
- Staff accounts still skip email verification, as before - changing it could lock out existing staff.
- An email verification is logged as "Admin Action" - a new status needs a migration, after which older in-app backups cannot be restored.
- Accounts that already share an address stay editable - only a changed address is checked.

## Known limits

- When a session ends during a POST-only action, login returns to that address and shows "method not allowed".
- Admin-action rows are also deleted after 90 days.
- Old log rows keep their wrong labels.
- NOT VERIFIED on PostgreSQL: only SQLite was used.
