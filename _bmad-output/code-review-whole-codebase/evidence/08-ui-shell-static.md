# Wave 08: UI shell, static assets, users templates (static review, nothing executed)

- **1. Every Django message (error, success, warning) renders as a blue "info" alert**
  - Location: `templates/src/messages.html:4-8` (root: `ndas/settings.py:241-247`)
  - Trigger: any `messages.error/success/warning(...)`, e.g. a failed login or "Please correct the errors below."
  - Outcome: errors look like neutral information on every page. `MESSAGE_TAGS` sets the level tag to an `alert-*` class, but the template compares it to Django's default names, so it always reaches the final `else`.
  - Evidence: settings `messages.ERROR: 'alert-danger'`; template `{% if message.tags == 'error' %}alert-danger ... {% else %}alert-info{% endif %}`.
  - Related: `templates/institution/{add,selector,superadmin_patient_move,superadmin_reports}.html` build `alert-{{ message.tags }}`, which gives `alert-alert-danger`.
  - Fix: use `class="alert {{ message.tags }} alert-dismissible"` in the partial (or compare `message.level_tag` after removing `MESSAGE_TAGS`), and drop the duplicate loops in the institution pages. Add a test that asserts the rendered class.

- **2. The 429 rate-limit page has an empty body**
  - Location: `templates/errors/rate_limited.html:6`
  - Trigger: any `Ratelimited` response, such as repeated login POSTs, rendered by `ndas/views.py:20-25`.
  - Outcome: a blank page with only a title. The template fills `{% block content %}`, but its parent `src/basic_plane.html` defines only `title`, `extra_css`, `body_class`, `mainbody` and `extra_js`; Django discards unknown blocks. Existing tests check only the 429 status.
  - Evidence: `{% extends 'src/basic_plane.html' %}` ... `{% block content %}`.
  - Fix: rename the block to `mainbody`; assert body text in a test. The copy also talks only about logins although all apps use this page.

- **3. The notification bell never loads its panel**
  - Location: `templates/src/navbar.html:121-124`
  - Trigger: an institution user opens the bell menu.
  - Outcome: it stays on "Loading notifications…". Bootstrap 4.6.2 emits `show.bs.dropdown` only through jQuery `.trigger()`, which does not dispatch a native DOM event; htmx listens with `addEventListener`. No script bridges the two (the only other `show.bs.dropdown` use is in `manager.js`). Mark-as-read, which lives in the panel, is therefore unreachable too. Tests only call the endpoint directly.
  - Evidence: `hx-trigger="show.bs.dropdown from:closest .nav-item once"`; vendored Bootstrap `o=i.default.Event("show.bs.dropdown",n)`.
  - [Claim] `_bmad-output/arch-spine-ndas/frontend.md` says the panel loads on "First opening of the bell menu".
  - Fix: use a native event, `hx-trigger="click from:closest .nav-item"` (add `once` only if a stale panel is acceptable). Confirm in a browser.

- **4. "Contact Support" is a blank page for signed-out users**
  - Location: `templates/users/contact-developer.html:1`, with `templates/src/base.html:5`
  - Trigger: a signed-out user follows "Contact Support" from `password_reset.html`, `password_reset_form.html`, `password_reset_sent.html` or `password_reset_done.html`.
  - Outcome: `developerContacts` (`users/views.py:352`) is public, but the page extends `src/base.html`, which wraps everything, including `main_content`, in `{% if user.is_authenticated %}`. Locked-out users see nothing.
  - Fix: for anonymous users, extend `src/basic_plane.html` and use `mainbody`.

- **5. Password-reset confirmation hides validation errors and expired links**
  - Location: `templates/users/password_reset_form.html:76-126`
  - Trigger: (a) the new password is under 12 characters, common or mismatched; (b) the link is expired or already used.
  - Outcome: (a) the same empty form returns with no reason. (b) `PasswordResetConfirmView` renders with `validlink=False`, but the template still shows the password form, and submitting just shows it again. The user cannot recover the account or learn why.
  - Evidence: inputs are hand-written; the file never references `validlink` or `form.errors`.
  - Fix: wrap the form in `{% if validlink %}` with an "expired link, request a new one" branch, and include `src/form_error.html`.

- **6. Change-password failure prints the form's error dictionary, not the actual error**
  - Location: `users/views.py:343`, `templates/users/user_change_password.html:55-140`
  - Trigger: a wrong current password or a rejected new one.
  - Outcome: the alert shows the Python dict of all possible messages (`{'password_mismatch': ..., 'password_incorrect': ...}`) whatever failed; password-validator messages never appear because the template does not render `form.errors`.
  - Evidence: `messages.error(request, form.error_messages)`.
  - Fix: send a generic message and include `src/form_error.html`. Also redirect on success: `users/views.py:341` renders `user_view.html` directly from the POST, so a refresh resubmits the old password.

- **7. Phone auto-formatting on Edit Profile makes typed numbers invalid**
  - Location: `templates/users/user_edit.html:177-203`
  - Trigger: typing in any phone field.
  - Outcome: the script strips `+`, inserts hyphens and cuts to 10 digits, so `+94771234567` becomes `947-712-3456`. `validate_phone_number` (`ndas/custom_codes/validators.py:530`) accepts only `^\+?1?\d{9,15}$`, so any number edited by typing is rejected on save.
  - Evidence: `value.slice(0, 3) + '-' + value.slice(3, 6) + '-' + value.slice(6, 10)`.
  - Fix: delete the formatter, and the unused copy in `static/js/app-utils.js` (`formatPhoneNumber`).

- **8. Unverified users are blocked at login with no way to request a link**
  - Location: `templates/users/login.html` (context from `users/views.py:115-123`)
  - Trigger: a non-staff user with an unverified email signs in, e.g. one just created through `admin_user_add`, which sends no verification email.
  - Outcome: "Please verify your email address" with no action. The view passes `show_resend_verification` and `unverified_user_email`, but no template reads them and nothing links to `send-verification`. An administrator must tick "Email Verified" by hand.
  - Fix: render a resend form in the login page when `show_resend_verification` is set, and send the verification email on user creation.

- **9. Pressing Enter on Cancel or Close in the logout dialog logs the user out**
  - Location: `static/js/logout-modal.js:81-89`
  - Trigger: open the dialog, Tab to Cancel or the close button, press Enter.
  - Outcome: a document-level `keydown` handler prevents the button's own action and clicks the logout link; unsaved clinical entry is lost.
  - Evidence: `if (e.keyCode === 13) { e.preventDefault(); $('.logout-confirm-btn').click(); }`.
  - Fix: remove the handler. The confirm button already receives focus, so Enter works natively.

- **10. The sidebar highlights the wrong item, or none**
  - Location: `static/js/main.js:94-127`
  - Trigger: `/backup/history/` or `/backup/restore/` highlights "Backup"; `/reports/history/` highlights "Generate Report"; `/users/admin/users/add/` highlights "Users"; `/institution/add/` highlights "All Institutions" for super admins. Detail pages such as `/gpa/view/1/` lose the server-rendered highlight and open menu.
  - Outcome: the script clears the correct server-side `active`/`menu-open` state, then stops at the first link whose href is a substring of the path.
  - Evidence: `currentPath.includes(linkHref)` ... `return false;`.
  - Fix: delete this logic and rely on the template's `resolver_match` conditions; or choose the longest prefix match and clear server state only when a match exists.

- **11. The 60-second notification poll resets widgets across the page**
  - Location: `static/js/main.js:135-144`, with `main.js:80-83` and `templates/src/navbar.html:112-115`
  - Trigger: an institution user stays on a page; the bell count swaps every 60 seconds and fires a bubbling `htmx:afterSwap`.
  - Outcome: every `.select2` is rebuilt with default options. On Problem Analysis (`templates/problemlist/analysis.html:252`) this drops `theme: 'bootstrap4', width: '100%'` and closes an open dropdown. Sidebar `menu-open` state is also reset (finding 10). The first poll fires on load, so the effect is immediate.
  - Fix: initialize only inside `event.detail.target`, skip `.select2-hidden-accessible`, and do not call `initAdminLTE()` after swaps.

- **12. Help articles show raw HTML tags**
  - Location: `templates/help/article.html:21`
  - Trigger: open any article written in the rich-text editor.
  - Outcome: `Help.description` is a `RichTextField` (`patients/models.py:2389`), and autoescaping prints `<p>…</p>` literally. The page is also titled "Videos (Documents) - Add" (line 3), shows the literal text "video 1"/"video 2" instead of players (lines 24-31), and hard-codes the author (line 37).
  - Fix: render through a filter that calls `sanitize_html()` (not bare `|safe`); correct the title, videos and author.

- **13. Subscription page states the opposite of the real rule for staff**
  - Location: `templates/users/subscription_update.html:31`
  - Trigger: a superuser reads the page before setting an expiry.
  - Outcome: it says staff are exempt, but only superusers are; staff get locked out.
  - Evidence: template "Superusers and staff are exempt."; `users/views.py:126` "Skip for superusers only (staff are subject to subscription)" and `users/middleware.py` `if request.user.is_superuser: return None`.
  - Fix: say "Only superusers are exempt." With `MULTI_INSTITUTION_ENABLED=True`, also state that institution subscriptions apply after login.

- **14. Password hints say 8 characters; the policy requires 12**
  - Location: `templates/users/admin/user_add.html:109`, `templates/users/user_change_password.html:127` and `:486`
  - Trigger: choosing an 8-11 character password by following the hint.
  - Outcome: rejected by `MinimumLengthValidator` (`ndas/settings.py:140`, `min_length: 12`), after the page may have called it "Strong". With finding 6 the user never learns why.
  - Fix: show the form field's `help_text` and change the strength check to 12.

- **15. "Username cannot be changed" is enforced only in the browser**
  - Location: `templates/users/admin/user_edit.html:41`, `users/forms.py` (`AdminUserEditForm`)
  - Trigger: an administrator edits the readonly input or POSTs a different `username`.
  - Outcome: the login name changes. `AdminUserEditForm` sets only `'readonly': 'readonly'`; the sibling `CustomUserEditForm` sets `disabled = True` for exactly this reason.
  - Fix: set `self.fields['username'].disabled = True` in `AdminUserEditForm.__init__`.

- **16. Profile page offers actions that target the wrong account or are refused**
  - Location: `templates/users/user_view.html:476-497` and `:511`
  - Trigger: viewing a colleague's profile.
  - Outcome: "Change Password" and "View Activity" act on the viewer's own account; "Edit Profile" is shown to everyone, but `userEdit` refuses non-staff. "Admin Edit" is gated on `user.is_staff`, while `admin_required` needs superuser/ADMIN/SUPERADMIN, so plain staff are bounced and an ADMIN without `is_staff` never sees it. The help text "User can access admin features" beside Staff Status (`admin/user_add.html:218`, `admin/user_edit.html:197`) repeats the same wrong rule.
  - Fix: show self-service actions only when `user.pk == custom_user.pk`; gate admin links on `user_type == 'ADMIN' or is_superadmin or user.is_superuser`; correct the help text.

- **17. Admin actions appear as "Logout" in Account Activity**
  - Location: `templates/users/user_activity.html:186-188`
  - Trigger: an administrator deactivates or deletes a user, then opens their own activity page.
  - Outcome: `login_status='admin'` falls into the `else` branch and is shown as a logout, giving a misleading security history.
  - Fix: add an explicit `logout` branch and use `{{ activity.get_login_status_display }}` in `else`, as the admin pages do.

- **18. "Export Data" opens raw JSON instead of downloading**
  - Location: `templates/users/user_activity.html:31-37`
  - Trigger: click the button.
  - Outcome: the form POST navigates to `user-activity-api`, which returns a `JsonResponse` with summary counts and no attachment header; the user leaves the app for a JSON page.
  - Fix: provide a CSV response with `Content-Disposition: attachment`, or remove the button.

- **19. A made-up phone number is shown as the support contact**
  - Location: `templates/users/contact-developer.html:84`, social links at `:41-50`
  - Trigger: `DeveloperContacts.mobile_phone` is empty; the view auto-creates the row with `get_or_create(pk=1)`.
  - Outcome: users see and can dial `+1 (234) 567-8900`. Empty social links open a duplicate tab (`href="#" target="_blank"`).
  - Evidence: `{{ developer.mobile_phone|default:'+1 (234) 567-8900' }}`.
  - Fix: wrap each item in `{% if %}`, as the login modal does.

- **20. Image-failure fallbacks never run**
  - Location: `static/js/event-handlers.js:248-315`, used by `templates/users/login.html:151`
  - Trigger: the developer logo fails to load on the login page.
  - Outcome: a broken image. The handlers are delegated on `document`, but `error` events on `img` and `link` do not bubble. Fixing only the event would expose a second bug: `img.parent().html(...)` writes attribute content as HTML.
  - Fix: use `document.addEventListener('error', handler, true)` and build the fallback node with DOM methods. The two `data-fallback-url` handlers have no users; delete them.

- **21. Login discards the page the user asked for**
  - Location: `templates/users/login.html:71`, `users/views.py:214`
  - Trigger: a session expires (1 hour) and the user opens a deep link; `login_required` redirects to login with `?next=...`.
  - Outcome: the form posts to a fixed URL without `next`, and the view always does `redirect('home')`.
  - Fix: carry `next` in a hidden field and redirect only after `url_has_allowed_host_and_scheme`.

- **22. Pressing Enter in the login password field skips browser validation**
  - Location: `static/js/login.js:73-78`
  - Trigger: Enter in the password box.
  - Outcome: `loginForm.submit()` bypasses `required` checks and the submit listener, so empty submissions reach the server and use up the 3-per-minute IP limit; no loading state is shown.
  - Fix: remove the handler; Enter submits natively.

- **23. Delete dialog shows a JSON parser error when the session has expired**
  - Location: `static/js/delete-confirmation.js:134-152`, `:199-201`
  - Trigger: confirm a deletion after the session ends.
  - Outcome: `login_required` redirects, `fetch` follows it and gets the login page with status 200, `response.json()` throws, and the user sees text like "Unexpected token '<'". Nothing is deleted.
  - Fix: if `response.redirected` or the content type is not JSON, show "Your session has expired" and go to login.

- **24. User-list pagination breaks for searches containing `&`, `#` or `+`**
  - Location: `templates/users/admin/user_list.html:181-201`
  - Trigger: search for `name+tag@example.org` and go to page 2.
  - Outcome: HTML escaping is not URL encoding, so `+` becomes a space and `&`/`#` cut the query; page 2 shows a different result set.
  - Evidence: `&search={{ request.GET.search }}`.
  - Fix: use `|urlencode`, or Django 5.1+'s `{% querystring page=... %}`, which also replaces the four repeated chains.

- **25. Logout is a state-changing GET**
  - Location: `templates/src/logout_modal.html` (confirm link), `templates/users/subscription_expired.html`, `users/views.py:239`
  - Trigger: an external link or top-level navigation to `/users/logout/`.
  - Outcome: the user is signed out without a CSRF check or confirmation, and unsaved work is lost. Impact is limited to forced logout.
  - Fix: add `@require_POST` and submit a small CSRF form from the modal and the JS fallbacks. `users/tests/test_security.py:708,717` currently use GET.

- **26. Extra closing tags break the page shell**
  - Location: `templates/users/user_edit.html:146-153` (52 opening, 54 closing `div`), `templates/users/contact-developer.html:135-142` (26/27), `templates/src/main_sidebar_menu.html:79`
  - Trigger: open those pages; the sidebar one affects every signed-in page.
  - Outcome: surplus `</div>` tags close the shell's containers early, so the footer and logout modal land outside `.wrapper`. A stray `>` is printed under the user's position in the sidebar.
  - Fix: delete the surplus tags and the stray `>`.

- **27. Suspicious-IP warning can never appear**
  - Location: `templates/users/admin/activity_logs.html:78`, `templates/users/admin/user_activity.html:117`
  - Trigger: any activity row.
  - Outcome: `activity.is_suspicious_ip` does not exist on `UserActivityLog` (the model has the method `is_suspicious_activity()`), so the condition is silently false. "User Type" on the change-password page is blank for the same reason: `custom_user.possition` (`user_change_password.html:43`).
  - Fix: store a flag when the log is written and read that (calling the method per row would add queries), or remove the icon; change `possition` to `position`.

- **28. Error pages offer controls that do nothing**
  - Location: `templates/404.html:39-46` and `:69-76`, `templates/500.html` ("Contact Support")
  - Trigger: use the 404 search box, "Help Center" or "Contact Support".
  - Outcome: the search button is outside any form, and the links are `href="#"`.
  - Fix: wrap the search in a form for `search-results` (signed-in users only) and link to `help-home` and `developer-contact`; or remove them.

- **29. Dead code that hides broken behaviour**
  - `static/js/manager.js:77-165, 208-335, 470-500`: targets `#searchInput`, `#patientsTable` and `.patient-actions-select`, none of which exist in a template. Its hard-coded URLs (`/patients/view/…`, `/patients/delete/confirm/…`, `/bookmark/add/…`) match no route.
  - `static/js/manager.js:511-517`: Bootstrap 4 triggers dropdown events on the toggle's parent, so handlers bound to the toggle never run and `DropdownManager` positioning is unused. The `module.exports` block names an out-of-scope class.
  - `static/js/app-utils.js`: only `init`, form validation and lazy loading are called. `showNotification` has no callers but inserts `message` through `innerHTML`, an XSS trap for the first caller; delete it or use `textContent`.
  - `static/js/video-manager.js:104-111`: checks `window.zoomRotate`, which is never defined.
  - `templates/users/user_view.html:548-552`: unused `confirmLogout`. `password_reset_form.html`: strength score is computed and discarded.
  - Unreferenced templates: `src/content_headder.html`, `src/control_sidebar.html`, `src/logout_modal_simple.html`, `src/main_content.html`, `src/search.html`, `src/error_404.html` (extends a missing `base_temp/base.html`), `users/password_reset_done_new.html`, `users/password_reset_sent_new.html`, `print/patients.html`.
  - `templates/users/emails/login_alert.html` and `send_login_alert_email` (`users/utils.py:195`) have no caller, so new-device alerts are never sent. If enabled, "Change Password" and "Report Unauthorized Access" are `href="#"` (lines 110-111).
  - `password_reset_done.html` and `password_reset_sent.html` duplicate about 200 lines of CSS that `css/auth-pages.css` could replace.
  - `_bmad-output/arch-spine-ndas/frontend.md` ("Unused files") lists only part of these; update it with the cleanup.
  - Fix: delete the unused code; decide whether login alerts are a requirement, then wire them up with real links or remove them.

## Incidental (outside the assigned files)

- `patients/urls.py:8` serves `test_js_fixes.html`, which does not exist (already tracked as OQ-3 in the architecture spine), so `/test-js-fixes/` returns a 500. `patients/urls.py:12` routes to `views.print`, whose body is `pass`, so `/print/` also returns a 500 for signed-in users.
- `EMAIL_VERIFICATION_REQUIRED` (`ndas/settings.py:238`) is never read; verification is always enforced for non-staff.

## Checked clean

- Inline scripts in the assigned templates carry a CSP nonce, and there are no inline event-handler attributes. POST forms include `{% csrf_token %}`.
- No exploitable template or DOM XSS was confirmed: timeline previews, delete messages and form errors are escaped.
- `{% url %}` names used in the assigned templates were compared with the URL files; no missing name was found.

## Cannot verify from diff

- Findings 3, 10, 11 and 26 rest on reading the vendored library behaviour and markup; confirm them in a browser.
- History-based checks (removed guards, blame) were not possible: `base_revision` is `NO_VCS`.

Checked:
- templates/users/admin/activity_logs.html
- templates/users/admin/admin_dashboard.html
- templates/users/admin/user_activity.html
- templates/users/admin/user_add.html
- templates/users/admin/user_edit.html
- templates/users/admin/user_list.html
- templates/users/contact-developer.html
- templates/users/emails/login_alert.html
- templates/users/emails/verify_email.html
- templates/users/login.html
- templates/users/password_reset.html
- templates/users/password_reset_done.html
- templates/users/password_reset_done_new.html
- templates/users/password_reset_form.html
- templates/users/password_reset_sent.html
- templates/users/password_reset_sent_new.html
- templates/users/send_verification.html
- templates/users/subscription_detail.html
- templates/users/subscription_expired.html
- templates/users/subscription_update.html
- templates/users/user_activity.html
- templates/users/user_change_password.html
- templates/users/user_edit.html
- templates/users/user_view.html
- templates/users/verification_expired.html
- static/js/app-utils.js
- static/js/delete-confirmation.js
- static/js/event-handlers.js
- static/js/login.js
- static/js/logout-modal.js
- static/js/main.js
- static/js/manager.js
- static/js/patient-timeline.js
- static/js/rotate.js
- static/js/video-manager.js
- static/js/videojs-failsafe.js
- static/js/zoomrotate.js
- static/css/auth-pages.css
- static/css/custom_css.css
- static/css/delete-confirmation.css
- static/css/login.css
- static/css/ndas-sidebar.css
- static/css/patient-timeline.css
- static/css/social.css
- templates/src/base.html
- templates/src/basic_plane.html
- templates/src/content_headder.html
- templates/src/control_sidebar.html
- templates/src/error_404.html
- templates/src/form_error.html
- templates/src/logout_modal.html
- templates/src/logout_modal_simple.html
- templates/src/main_content.html
- templates/src/main_footer.html
- templates/src/main_sidebar_menu.html
- templates/src/messages.html
- templates/src/navbar.html
- templates/src/partials/delete_confirmation_modal.html
- templates/src/search.html
- templates/404.html
- templates/500.html
- templates/help/article.html
- templates/help/article_index.html
- templates/help/home.html
- templates/errors/rate_limited.html
- templates/print/patients.html
- Dependencies: users/{urls,views,forms,utils,decorators}.py; parts of users/{models,middleware}.py, ndas/{settings,urls,views}.py, institution/{middleware,context_processors}.py, patients/{urls,views,timeline_utils}.py, referral/views.py; ndas/templatetags/delete_modal_tags.py; vendored Bootstrap 4.6.2, AdminLTE 3.2, Select2 (targeted search); AGENTS.md, CLAUDE.md
- Rule files (Pass 2): arch-spine-ndas.md (first 24 KB), frontend.md, requirements.txt, DEPLOYMENT.md (keyword search), .bmad-loop/policy.toml (first part), AGENTS.md, CLAUDE.md
