# Wave 07: `users` findings

- **Every password-reset request with an email address raises a 500** - `users/views.py:464-471`
  - Trigger: anyone submits `/users/reset_password/` with an email while `RATELIMIT_ENABLE` is True (the default).
  - Path and outcome: `post()` -> `is_ratelimited()` -> `get_usage()`. django-ratelimit splits a key at `:` and accepts only the prefixes `get`, `post` and `header`, so it raises `ImproperlyConfigured`. Nothing catches it. No reset email is ever sent, so self-service recovery is unusable.
  - Evidence: `key=f'pwreset_email:{email}'`; `venv/Lib/site-packages/django_ratelimit/core.py`: `if accessor not in _ACCESSOR_KEYS: raise ImproperlyConfigured('Unknown ratelimit key: %s' % key)`. Reproduced by calling the installed library on its own (no project code or DB): `ImproperlyConfigured Unknown ratelimit key: pwreset_email:...`.
  - Test gap: the only test of this URL is a GET (`institution/tests/test_middleware.py`, `test_login_logout_and_password_reset_stay_reachable`). [Claim] The view docstring says it limits to "5 requests per hour per email address".
  - Fix: pass a callable, `key=lambda group, request: email`, with `group='pwreset_email'`. Add a POST test with `RATELIMIT_ENABLE=True` that asserts one sent email and the per-address limit.

- **A staff clinician can take over an institution admin's account by changing its email** - `users/views.py:273-289`
  - Trigger: a `user_type=USER`, `is_staff=True` account posts `/users/edit/<admin pk>/` for an ADMIN at the same institution, with its own email address.
  - Path and outcome: the gate checks `is_staff`, and `can_manage_account()` protects only superuser/SUPERADMIN targets. The attacker then resets the password through the new address and gets ADMIN rights (users, settings, backups). The email change works today; the reset step is currently blocked only by the 500 above, so fix this first or together with it.
  - Evidence: `not request.user.is_staff or not can_manage_account(request, selected_user)`; `CustomUserEditForm.Meta.fields` includes `'email'`. `users/decorators.py:9` states "plain is_staff is not enough" for user administration.
  - Fix: for a target other than oneself, require the same role as `admin_required` (superuser, or ADMIN/SUPERADMIN `user_type`). Test a staff USER editing an ADMIN.

- **Removing superuser status leaves full SUPERADMIN access** - `users/models.py:152-159`, `users/admin.py:44-46`
  - Trigger: a superuser unticks "superuser status" for an account in Django admin.
  - Path and outcome: `save()` syncs only `is_superuser` -> `SUPERADMIN`, never back. `user_type` stays `SUPERADMIN`, which `admin_required`, `InstitutionContextMiddleware`, the superadmin views in `institution/views.py`, and the backup/restore views (`backup/views.py:962`) all honour. The demoted user can still select any institution. No form exposes `user_type`, so the UI neither shows nor fixes this.
  - Evidence: `if self.is_superuser and self.user_type != UserType.SUPERADMIN:` is the only branch; the admin `Permissions` fieldset is `('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')`.
  - Fix: add `user_type` and `institution` to `CustomUserAdmin`, and downgrade `user_type` when `is_superuser` goes from True to False. Do not downgrade every non-superuser SUPERADMIN, because that state is supported. Add a demotion test.

- **An expired global subscription blocks all non-superuser logins in multi-institution mode** - `users/views.py:127-153`
  - Trigger: `MULTI_INSTITUTION_ENABLED=True` (default) and the global `Subscription` row is past its grace period. `get_global_subscription()` creates that row as 30 days + 7 grace.
  - Path and outcome: `loginPage` always applies the global row, so users of an institution with its own active subscription cannot log in. The middleware deliberately skips the same check.
  - Evidence: `if not user.is_superuser: ... subscription = Subscription.get_global_subscription()` has no setting check. `users/middleware.py:85-89`: "a global expiry must not log out institutions whose own subscription is active".
  - Fix: run the block only when `not settings.MULTI_INSTITUTION_ENABLED`; the institution middleware already enforces the per-institution status. Test login with an expired global row and an ACTIVE institution.

- **`/admin/login/` bypasses the login throttle, audit log, email verification and session tracking** - `ndas/urls.py:12`, `users/views.py:86-211`
  - Trigger: password guessing against a staff or superuser account at `/admin/login/`, or a normal sign-in there.
  - Path and outcome: the 3/min IP and 5/min username limits, the failed-login row and `create_or_update_user_session()` exist only inside `loginPage`. Guessing there is not throttled by the app and leaves no activity row. A session opened there works across the whole app but is missing from "active sessions", so "terminate all" cannot end it.
  - Evidence: `path("admin/", admin.site.urls)` uses the stock admin site. `users/middleware.py` has a `user_logged_out` receiver only; `user_logged_in` is imported but unused. Cannot verify from diff: whether the deployed web server limits this URL.
  - Fix: route `admin/login/` to the app login ahead of `admin.site.urls`, and move audit/session tracking to `user_logged_in` and `user_login_failed` receivers.

- **An old verification link verifies a new, unproven email address** - `users/forms.py:250-254`, `users/views.py:373-384`
  - Trigger: a user requests a link for address A, changes the email to B within the token lifetime, then opens the link sent to A.
  - Path and outcome: B is marked verified although nobody proved control of it.
  - Evidence: the form sets only `self.instance.is_email_verified = False`. The token and `email_verification_sent_at` stay, and `verify_email` looks up by `email_verification_token=token` alone. `AdminUserEditForm` (`users/forms.py:510`) neither clears the token nor resets the verified flag on an email change.
  - Fix: on any email change also clear `email_verification_token`, `email_verification_sent_at` and `email_verified_at`, in a helper shared by both forms.

- **Activation and staff-access changes are never recorded by the admin edit form** - `users/views.py:831-848`
  - Trigger: an admin edits a user and changes `is_active` or `is_staff`.
  - Path and outcome: `form.is_valid()` has already copied the posted values onto `user` (the form's instance) before `original_data` is read. Old and new always match, so the audit row says only "Updated user: X". Granting staff access leaves no trace.
  - Evidence: `form = AdminUserEditForm(..., instance=user)`; `if form.is_valid(): ... original_data = {'is_active': user.is_active, 'is_staff': user.is_staff}`.
  - Fix: capture `original_data` before building the form, or use `form.changed_data`. Assert the audit text in a test.

- **Admin actions and email verification are logged as successful logins** - `users/views.py:388`, `788-793`, `855-860`
  - Trigger: an admin creates or edits a user, or anyone verifies an email.
  - Path and outcome: these rows inflate `recent_logins` and `total_logins` and can appear as the user's "last login". `log_logout_activity()` (`users/utils.py:132-140`) picks the latest `LOGIN_SUCCESS` for the session, so it stamps the logout time and duration on the admin-action row instead of the real login.
  - Evidence: `UserActivityLog.LOGIN_SUCCESS, failed_reason=f"Admin action: Created user: ..."`. Delete and toggle correctly use `ADMIN_ACTION`.
  - Fix: use `ADMIN_ACTION` for add/edit, and a separate non-login status for verification.

- **Failed logins are invisible to the affected user and to institution admins** - `users/views.py:219-225`, `users/utils.py:243-250`
  - Trigger: repeated wrong passwords against an existing account.
  - Path and outcome: failures are saved with `user=None`, while the summary filters `user=user` and the admin views filter on `user` or `user__institution`. "Failed attempts" always shows 0, and institution admins never see an attack on their users.
  - Evidence: `log_user_activity(request, None, UserActivityLog.LOGIN_FAILED, attempted_username=username, ...)` against `UserActivityLog.objects.filter(user=user, ...)`.
  - Fix: resolve the account by the attempted username when logging (the response stays generic), or match on `attempted_username` in the summary and admin queries.

- **The per-username login limit can be evaded with whitespace** - `users/views.py:86`, `97`
  - Trigger: an attacker with several IPs sends the same username with different leading or trailing spaces.
  - Path and outcome: the limiter keys on the raw POST value, but the view strips it before `authenticate()`. Each variant gets a fresh 5/min counter for the same account. The per-IP limit still applies.
  - Evidence: `@ratelimit(key='post:username', ...)` and `request.POST.get('username', '').strip()`.
  - Fix: use a key callable that applies the same `.strip()`.

- **"Deactivate selected sessions" in Django admin does not end the sessions** - `users/admin.py:273-276`
  - Trigger: a superuser runs the action on a compromised session.
  - Path and outcome: only the tracking flag changes; the cookie stays authenticated. The row also disappears from the user's own active list, so they can no longer terminate it from the page. Unticking `is_active` on the change form has the same effect.
  - Evidence: `count = queryset.update(is_active=False)`, while `terminate_session` calls `_end_django_session()` first.
  - Fix: move `_end_django_session` to `users/utils.py` and call it for every key here and in `save_model`.

- **Django admin shows live session keys** - `users/admin.py:143`, `172`, `230-246`
  - Trigger: a staff account that was granted only "view" permission on user sessions or activity logs opens a record.
  - Path and outcome: `session_key` is the session cookie's value, so the viewer can impersonate that user, including a superuser, while the session lives.
  - Evidence: `'fields': ('user', 'session_key', 'is_active')`; `'fields': ('session_key', 'login_timestamp', ...)`.
  - Fix: drop `session_key` from fieldsets and `search_fields`, or show a short masked form.

- **Single-institution mode looks up users under `institution=None`** - `users/views.py:63-64`, `634-643`, `687-694`
  - Trigger: `MULTI_INSTITUTION_ENABLED=False` with users that have an institution, which `institution/migrations/0002` assigns to all existing non-superusers.
  - Path and outcome: `request.institution` is never set, so `userView` returns 404 for a user's own profile. That is also the redirect target after a successful `userEdit` and after an `admin_required` denial. Admin dashboard and user list are empty, and edit/delete/toggle return 404 for the admin's own users.
  - Evidence: `_inst = getattr(request, 'institution', None); return get_object_or_404(CustomUser, institution=_inst, **lookup)`. `admin_activity_logs` (line 1054) already falls back to `request.user.institution`; the others do not.
  - Fix: use one helper for all of them that falls back to `request.user.institution`, built on `get_scoped_institution(request)` as `AGENTS.md` requires. Add Phase 1 tests for own profile and user list.

- **Admin user forms skip the checks the profile form has** - `users/forms.py:428-574`
  - Trigger: an admin submits `/users/admin/users/add/` or `/edit/`.
  - Path and outcome:
    - No duplicate-email check. Two accounts sharing an email make `CustomUser.objects.get(email=email)` raise `MultipleObjectsReturned`, so `resend_verification_email` reports success, sends nothing, and an unverified user cannot log in.
    - No 5 MB or 4000 px profile-picture limit; the model validator checks only the extension.
    - On edit, `username` is only HTML `readonly`, so a crafted POST renames the account. `CustomUserEditForm` already fixed this with `disabled = True`.
    - `validate_password(password1)` gets no user, so the similarity validator does nothing although the help text promises it.
  - Fix: move `clean_email` (case-insensitive) and `clean_profile_picture` to a shared mixin, which also removes the two existing copies of the picture check. Set `username` to `disabled`, and validate the password with the unsaved instance.

- **An admin can deactivate their own account through the edit form** - `users/views.py:819-838`
  - Trigger: an ADMIN opens their own edit page and saves with "active" unticked.
  - Path and outcome: they are logged out at once and cannot log back in. A sole institution admin needs a superuser to recover. Delete and toggle both block this case.
  - Evidence: `admin_user_edit` has no `user == request.user` check; `is_active` is in `AdminUserEditForm.Meta.fields`.
  - Fix: remove or disable `is_active` when the target is the requester.

- **A rejected password change shows a raw Python dict and not the reason** - `users/views.py:343`
  - Trigger: a wrong current password, a mismatch, or a password that fails the policy.
  - Path and outcome: `form.error_messages` is the form's catalogue of possible messages, not the errors that occurred. The page prints that dict, and `templates/users/user_change_password.html` never renders `form.errors`, so a policy failure is unexplained.
  - Evidence: `messages.error(request, form.error_messages)`; `templates/src/messages.html` prints `{{ message }}`.
  - Fix: add each entry of `form.errors` as a message, or render field errors in the template.

- **`last_login_device` cannot be saved on PostgreSQL** - `users/views.py:192-194`, `users/models.py:71`
  - Trigger: any login on a PostgreSQL deployment.
  - Path and outcome: a dict is assigned to a 255-character field. Its text for an ordinary Chrome on Windows browser is 343 characters (measured with the installed parser), so the update should fail, be caught, and log an error at each login. SQLite does not enforce the length and stores a dict dump.
  - Evidence: `user.last_login_device = device_details`, where `getFullDeviceDetails` returns a dict.
  - Fix: store the short summary already built in `create_or_update_user_session()`, cut to 255 characters. Cannot verify from diff: confirm on a real PostgreSQL instance.

- **Activity-log retention is never enforced, and expired sessions stay listed as active** - `users/utils.py:260-275`, `users/views.py:497`
  - Trigger: normal use over time.
  - Path and outcome: nothing calls `cleanup_user_data()`; the scheduled jobs in `DEPLOYMENT.md` and the architecture spine include only `clearsessions`, which does not touch `UserSession`. IP and device logs outlive their `data_retention_date` unless a superuser runs the admin action by hand. Sessions that time out after an hour stay `is_active=True`, so the security page fills with dead sessions.
  - Evidence: a repository search finds only the definition of `cleanup_user_data`; rows are stamped `data_retention_date=... days=90  # GDPR compliance`.
  - Fix: add a `purge_user_activity` command, schedule it in `DEPLOYMENT.md`, and mark rows inactive once `last_activity` is older than `SESSION_COOKIE_AGE`.

- **`EMAIL_VERIFICATION_REQUIRED` has no effect** - `users/utils.py:224-232`, `ndas/settings.py:238`
  - Trigger: an operator sets it to False, for example on a site without SMTP.
  - Path and outcome: unverified non-staff users are still refused at login.
  - Evidence: the function returns `not user.is_email_verified` and never reads the setting; the only other uses are the `env files/.env*.example` profiles.
  - Fix: return False when the setting is False. In the same area, `send_email_verification` tells users "24 hours" regardless of `EMAIL_VERIFICATION_TOKEN_EXPIRY_HOURS`.

- **Resending a verification email reveals which addresses have accounts** - `users/views.py:423-427`
  - Trigger: submit the same address twice within five minutes.
  - Path and outcome: an existing unverified account gives "Please wait a few minutes..."; any other address gives the neutral message. The other branches are deliberately neutral.
  - Evidence: `messages.warning(request, 'Please wait a few minutes before requesting another verification email.')`.
  - Fix: return the neutral message here too, without sending.

- **A non-numeric user id causes a 500 instead of a 404** - `users/urls.py:12`, `14`; `users/views.py:247`, `269`
  - Trigger: a logged-in user opens `/users/view/abc/` or `/users/edit/abc/`.
  - Path and outcome: the `<str:pk>` value reaches `get_object_or_404(CustomUser, id='abc')`, which raises `ValueError`, not `Http404`.
  - Evidence: `path("view/<str:pk>/", views.userView, name="user-view")`.
  - Fix: use `<int:pk>`, as the admin routes do.

- **Subscription updates do not record who made them** - `users/views.py:1174-1183`, `users/admin.py:287`
  - Trigger: a superuser changes the global subscription in the app or in Django admin.
  - Path and outcome: `last_edit_by` stays empty and the app view writes no activity row, although this setting can lock out every non-superuser. It breaks the `AGENTS.md` rule that every create/edit view sets the tracking fields.
  - Evidence: `subscription = form.save()`; `SubscriptionAdmin` shows both tracking fields read-only and has no `save_model`.
  - Fix: set `last_edit_by = request.user` in both places and log an `ADMIN_ACTION`.

- **Legacy per-user subscription rows can overwrite the global one** - `users/migrations/0005_alter_subscription_options_and_more.py:24-27`, `users/models.py:878-885`
  - Trigger: a database that had several users when 0004 ran; a superuser then opens and saves one of the leftover rows in Django admin.
  - Path and outcome: 0004 creates one row per user and 0005 only drops the `user` column, so the rows remain and are listed. `save()` forces `self.pk = 1`, so saving row 5 replaces the global subscription with its dates.
  - Evidence: `self.pk = 1; super().save(*args, **kwargs)`.
  - Fix: add a migration that deletes rows other than pk 1, and limit the admin queryset to pk 1. Cannot verify from diff: check the `Subscription` row count on each deployed database.

- **The single-institution subscription check exists twice** - `users/middleware.py:57-184`, `institution/middleware.py:199-268`
  - Trigger: any later change to one copy. Both are installed, and both run for every request when `MULTI_INSTITUTION_ENABLED=False`.
  - Path and outcome: exempt lists, messages and fail-closed handling must be kept in step by hand; the grace-period wording already differs.
  - Evidence: the second is documented as "Mirrors the old SubscriptionCheckMiddleware exactly".
  - Fix: keep one implementation and have the other call it, leaving the middleware order unchanged.

## Limits of this review

- `users/migrations/0001_initial.py` lines 700-855 (the `DeveloperContacts` table) were not read. A privacy plugin refused a command covering that range, so it was skipped. The matching model in `users/models.py:525-600` was read.
- `git status` showed no uncommitted changes in `users/views.py` or `users/tests/test_security.py` at the start of this review; the live files were reviewed.
- No project tests were run. Checks that need earlier history (removed guards, blame): Cannot verify from diff.

Checked: users/__init__.py (empty), users/admin.py, users/apps.py, users/decorators.py, users/forms.py, users/middleware.py, users/models.py, users/urls.py, users/utils.py, users/views.py, users/tests/__init__.py (empty), users/tests/test_crud.py, users/tests/test_qa_bugfixes.py, users/tests/test_security.py, users/migrations/0001_initial.py (except lines 700-855), users/migrations/0002_add_linkedin_url.py, users/migrations/0003_subscription.py, users/migrations/0004_add_default_subscriptions.py, users/migrations/0005_alter_subscription_options_and_more.py, users/migrations/0006_rename_paid_to_commercial.py, users/migrations/0007_alter_subscription_subscription_type.py, users/migrations/0008_alter_customuser_mobile_primary.py, users/migrations/0009_customuser_institution_customuser_user_type.py, users/migrations/0010_alter_customuser_institution_and_more.py, users/migrations/0011_sync_superuser_user_type.py, users/migrations/__init__.py (empty). Key dependencies: ndas/settings.py, ndas/urls.py, institution/middleware.py, institution/migrations/0002_default_institution_data.py (part), ndas/custom_codes/custom_methods.py (IP and device helpers), django_ratelimit/core.py, related users templates (searched), DEPLOYMENT.md (cron sections), requirements.txt (part), .bmad-loop/policy.toml (part), arch-spine-ndas.md and routes.md (searched).
