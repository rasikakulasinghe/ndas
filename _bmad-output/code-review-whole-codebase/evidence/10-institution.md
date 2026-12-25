# Findings: wave 10, institution

Static review only; nothing was executed against the app. Django internals quoted below were read from the project venv.

- **1. A successful patient move sends the superadmin to a 404**
  - Where: `institution/views.py:677`; `patients/views.py:341`; hidden by `institution/tests/test_patient_move.py:192-203` and `:348-351`
  - Trigger: a superadmin viewing as institution A opens a patient of A, uses "Move Patient" (`templates/patients/partials/patient_view.html:873`) and moves the patient to B.
  - Outcome: the move commits, then the redirect lands on a 404, because the session context is still A and the patient now belongs to B. A completed, irreversible action looks like a failure, and the warnings about missing or unremoved files are not shown where the user is looking.
  - Evidence: `return redirect('view-patient', pk=patient.id)`. The target does `get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=pk)`, and the middleware resolves `request.institution` from `session['active_institution_id']`, which the move never changes. Both tests assert the redirect with `fetch_redirect_response=False`, so the target is never loaded.
  - Fix: redirect to a page valid in the current context (`manage-patients`), or switch the active institution to the destination (with an `InstitutionSwitchLog` row) first. Test by following the redirect.

- **2. The GRACE write block and EXPIRED lockout are skipped for every `/institution/` URL**
  - Where: `institution/middleware.py:75-76`, `:134-138` (compare `:126-132`)
  - Trigger: an ADMIN of a GRACE institution POSTs to `/institution/clinicians/add/`, `/institution/clinicians/<id>/toggle-status/` or `/institution/settings/`. An ADMIN of an EXPIRED institution with an open session requests any `/institution/` page.
  - Outcome: accounts are created or toggled and settings changed during the read-only period; an expired institution keeps this area until the user requests a non-exempt URL. The views have no subscription check of their own. This contradicts AD-103 ("logs out users whose institution is missing, inactive or `EXPIRED`, and blocks non-GET requests during `GRACE` (except `/referral/`)").
  - Evidence: `if request.path.startswith('/institution/'): return self._check_institution_access(request)`. That method only calls `get_access_denial_message()`, which tests for a missing or inactive institution; `_check_subscription()` is called only from `_resolve_user_context()`.
  - Fix: for non-superadmins on `/institution/`, also run the subscription check against `request.user.institution`. Add GRACE POST and EXPIRED GET tests for these URLs (existing gate tests cover only `/`, `/patient/add/` and `/referral/`).

- **3. The grace period never ends: `grace_period_end` is stored but never read**
  - Where: `institution/models.py:23`; `institution/middleware.py:158-193`; `institution/forms.py` (`SuperadminInstitutionEditForm.Meta.fields`)
  - Trigger: an institution in GRACE passes its `grace_period_end` date.
  - Outcome: it stays in GRACE until a superadmin changes the status by hand, and the date can be neither seen nor edited in the edit form.
  - Evidence: a repository search finds the institution field used only in the model, migrations 0001/0002 and a test fixture. The middleware reads only `subscription_status`. The form's fields are `['name', 'short_name', 'logo', 'is_active', 'subscription_status']`.
  - Fix: treat GRACE with a past `grace_period_end` as EXPIRED in `_check_subscription()` and expose the date in the edit form; or, if status is meant to be manual, remove the field.

- **4. A missing logo file makes an institution impossible to edit, deactivate or reactivate**
  - Where: `institution/forms.py:219-233` and `:258-272` (both `clean_logo` methods)
  - Trigger: the logo file is absent from disk (for example a database restored without its media) and anyone saves the edit or settings form without uploading a new logo.
  - Outcome: every save fails with the generic "Failed to save institution settings", including a superadmin's change of `is_active` or `subscription_status`. Uploading a new logo or ticking "Clear" avoids it, but nothing tells the user so.
  - Evidence: with no upload, `cleaned_data['logo']` is the stored `FieldFile`. `if logo and hasattr(logo, 'size')` evaluates the property, which returns `self.storage.size(self.name)`; that raises `FileNotFoundError`, and `hasattr` suppresses only `AttributeError`. The exception leaves form validation and `handle_view_errors` redirects.
  - Fix: validate only new uploads (`if 'logo' in self.changed_data and logo:`), in one shared mixin, since the two methods are identical copies.

- **5. Accounts created here start unverified, and some can never be verified by their owner**
  - Where: `institution/forms.py:159-196` (`InstitutionClinicianForm`); `institution/views.py:169-180`, `:833-841`; `users/views.py:100`, `:409-440`; `users/utils.py:225-232`
  - Trigger: an institution admin adds a clinician. The template marks Email as optional, and the form does not check that it is unique.
  - Outcome: the page reports success, but login is refused with "Please verify your email address". No verification mail is sent at creation; the user must request one from the login page. With a blank email, or one shared with another account, that request does nothing while showing the neutral "link has been sent" message. The clinician pages offer no way to fix it. The first ADMIN created by onboarding also starts unverified, though its email is required and checked.
  - Evidence: neither path sets `is_email_verified` (default `False`), and `check_email_verification_required()` exempts only superusers and staff. The only caller of `send_email_verification()` is the resend view, which does `CustomUser.objects.get(email=email)` and swallows `DoesNotExist` and `MultipleObjectsReturned`.
  - Fix: require a unique email in `InstitutionClinicianForm`, send the verification mail after creating either account, and say in the success message that verification is needed.

- **6. "Manage Clinicians" and "Institution Settings" never appear on the admin dashboard**
  - Where: `templates/institution/admin_dashboard.html:12-13`, `:32`, `:37`
  - Trigger: any ADMIN opens `/institution/admin/`.
  - Outcome: the action bar is always empty; the pages are reachable only from the sidebar.
  - Evidence: `{% url 'institution:institution-clinician-list' as clinician_url %}` and the matching `settings_url` tag sit outside every `{% block %}` in a template that extends `src/base.html`. `ExtendsNode.render()` renders the parent and uses only the child's blocks, so neither variable is set and both `{% if %}` tests are false. No test looks for the buttons.
  - Fix: use `{% url %}` directly in the two `href`s and drop the conditions. Assert both links in `test_admin_dashboard.py`.

- **7. The "Active" checkbox on the institution edit page does not show its state**
  - Where: `templates/institution/edit.html:84-89`; `institution/forms.py` (`is_active` widget)
  - Trigger: a superadmin opens the edit page of an active institution.
  - Outcome: Bootstrap draws an empty custom box over the real checkbox, so an active institution looks unchecked. Clicking to "activate" it clears the flag, and saving logs out every user of that institution.
  - Evidence: the wrapper and label use `custom-control custom-checkbox` / `custom-control-label`, but the widget is `CheckboxInput(attrs={'class': 'form-check-input'})`. The checked styling depends on a sibling `.custom-control-input`, which is absent. Derived from the markup and CSS; confirm in a browser.
  - Fix: give the widget the class `custom-control-input`, or use `form-check` / `form-check-label` markup.

- **8. The active institution is unknown on every `/institution/` page**
  - Where: `institution/middleware.py:75-76`; `institution/context_processors.py:26`; `templates/institution/admin_dashboard.html:21`; `templates/institution/superadmin_dashboard.html:9`, `:22`; `institution/views.py:772-777`, `:905-918`
  - Trigger: an ADMIN opens the admin dashboard, or a superadmin viewing as A opens any `/institution/` page.
  - Outcome: the ADMIN's banner reads "NDAS Network" instead of the hospital name, and the sidebar falls back to generic NDAS branding. For the superadmin, the "viewing as" banner and the patient menu vanish although the context is still active. `institution_settings`, documented as "or SUPERADMIN viewing institution context", ignores that context: it redirects home, or edits the superadmin's own `user.institution` if one is set.
  - Evidence: the context processor uses `getattr(request, 'institution', None)`, which the middleware never sets on these paths. `test_admin_dashboard_shows_institution_banner_card` passes because the name also appears in the page header.
  - Fix: resolve `request.institution` for `/institution/` without enforcing it (user's institution, or the session's active one for a superadmin). Until then use `institution.name` in the admin banner, and limit `institution_settings` to ADMIN or read the session context.

- **9. Onboarding skips the user model's validators for the first admin**
  - Where: `institution/forms.py:65-81` (`admin_username`, `admin_mobile`), `:53-61` (`admin_first_name`, `admin_last_name`); `institution/views.py:169-180`
  - Trigger: a superadmin enters a mobile number such as `abc`, or one of 16-20 characters, or a username with spaces.
  - Outcome: SQLite stores the invalid value, and later edits of that user fail validation. On PostgreSQL an over-long mobile raises `DataError`, not the `IntegrityError` the view catches, so the whole form is lost to a generic redirect. A last name that fails validation shows no message, because `templates/institution/add.html:113-116` does not render its errors.
  - Evidence: the form declares `admin_mobile = forms.CharField(max_length=20, ...)`; the model has `max_length=15, validators=[validate_phone_number]`. `create_user()` does not run `full_clean()`.
  - Fix: add the model's validators and `max_length=15` to these form fields, and render the last-name errors.

- **10. Onboarding accepts slugs that break uploads, and slugs cannot be changed later**
  - Where: `institution/forms.py:32-41`, `:105-111`; `ndas/custom_codes/validators.py:721-753`; `institution/media_move.py:75-77`; `institution/views.py:979-984`
  - Trigger: (a) a slug close to the permitted 100 characters; (b) the slug `pending`.
  - Outcome: (a) every video and attachment upload for that institution fails, as does moving a patient with files into it, because the path no longer fits. (b) `pending/` is reserved for files of patients without an institution, so the institution's own logo returns 403.
  - Evidence: upload paths are `{slug}/videos/{name}` in a `FileField` with the default `max_length=100`; `_unique_name()` raises `ValueError` when `keep < 1`. `_can_access_media()` excludes `parts[0] != 'pending'` from the partition rule and falls through to a Video/Attachment lookup, which a logo never matches.
  - Fix: limit new slugs to about 50 characters and reject `pending` in `clean_institution_slug`.

- **11. `repair_moved_patient_media --apply` reports success when old copies remain or nothing was fixed**
  - Where: `institution/management/commands/repair_moved_patient_media.py:51-63`
  - Trigger: an original cannot be deleted after commit (locked file, permissions), or a patient's only misplaced files are missing on disk.
  - Outcome: in the first case the previous institution can still fetch the patient's file, yet the command counts the patient as "repaired". A rerun does not find the leftover, because the records already carry the new name. In the second case the patient is counted as repaired on every run.
  - Evidence: the command prints `media_move.missing` but never reads `media_move.not_removed`, which `remove_originals()` fills instead of raising; `fixed += 1` is unconditional. The view handles both lists (`institution/views.py:665-676`).
  - Fix: print `not_removed` paths to stderr, exit non-zero if there are any, and count a patient as fixed only if both lists are empty.

- **12. Move and switch audit records break the project's audit rules**
  - Where: `institution/models.py:59-78`, `:102-103`; `institution/views.py:103-108`, `:239-240`, `:633-647`, `:922-923`
  - Trigger: (a) a source institution with no patients left is deleted; (b) any patient move, context switch or institution edit.
  - Outcome: (a) `PatientMoveLog.from_institution` becomes NULL; the "moved by" row then says nothing about where the patient came from. (b) `added_by` is never set on either log, and `last_edit_by` is not updated on institution edits.
  - Evidence: both institution FKs use `on_delete=models.SET_NULL`, whereas AGENTS.md requires historical references to be `IntegerField` so the ID survives deletion. AD-107 requires views to set authorship explicitly. The `InstitutionSwitchLog` docstring says `added_by` "is auto-populated by UserActivityMiddleware", which AGENTS.md states is false; `institution/tests/test_models.py` repeats the claim.
  - Fix: add from/to institution IDs (and ideally names) to `PatientMoveLog`, set the tracking fields in the four views, and correct the docstring and comment.

- **13. Migration 0007 discards the original time of every context switch**
  - Where: `institution/migrations/0007_institutionswitchlog_add_timestamped_mixin.py:22-31`, `:73-76`
  - Trigger: migrating a database that already has `InstitutionSwitchLog` rows from 0006.
  - Outcome: all earlier switches get the migration's run time as `created_at`, and the real time is lost.
  - Evidence: `created_at` is added with `default=django.utils.timezone.now`, then `switched_at` is removed, with no data copy between them.
  - Fix: for databases still below 0007, insert a `RunPython` step copying `switched_at` to `created_at` before the removal. Already migrated databases can recover the times only from a backup.

- **14. Migration 0002 loses track of files stored outside `videos/` or `attachments/`**
  - Where: `institution/migrations/0002_default_institution_data.py:118-122`, `:144-147`, `:166-177`, `:92-96`, `:195`
  - Trigger: upgrading a database where a Video or Attachment path has any other prefix.
  - Outcome: the record is renamed to `{slug}/videos/{basename}`, but the file stays where it was, so the media is broken. It is only counted as "skipped". Two such files with the same basename end up sharing one name.
  - Evidence: the move step derives the source as `'videos/' + ...` from the new name and does `if not os.path.exists(old_path): skipped += 1`; the original name is no longer known. The failure message recommends `manage.py fix_media_paths`, which does not exist in the repository. The "OUTSIDE transaction" comment is also wrong: a migration is atomic by default, so the files move before the commit.
  - Fix: relevant only to databases not yet migrated. Collect old-to-new name pairs while renaming, move by those pairs, and warn about each missing file. Remove the reference to the absent command.

- **15. Every message appears twice on four institution pages**
  - Where: `templates/institution/add.html:20-31`, `selector.html:32-43`, `superadmin_reports.html:20-31`, `superadmin_patient_move.html:20-31`
  - Trigger: any message on these pages, such as "Institution ... successfully onboarded".
  - Outcome: the alert is rendered twice.
  - Evidence: `templates/src/base.html` already includes `src/messages.html` just before `{% block main_content %}`, and Django's message storage returns the same loaded list on a second iteration.
  - Fix: delete the four local message blocks.

- **16. Two texts on these pages are wrong**
  - Where: `templates/institution/superadmin_patient_move.html:96`; `templates/institution/edit.html:72`, `templates/institution/settings.html:60`
  - Trigger: moving a patient with open referrals; uploading a GIF logo.
  - Outcome: the move page says "Active referrals will continue to their conclusion before the move takes full effect", but the move is immediate and never looks at referrals. The logo help says "JPG, PNG, or GIF", but GIF is rejected.
  - Evidence: `superadmin_patient_move()` uses `open_referral_count` only for display. `image_extension_validation()` allows `[".jpg", ".jpeg", ".png"]`.
  - Fix: say that the move takes effect at once and open referrals stay with the sending institution; remove "or GIF".

- **17. Several institution tests cannot fail for the behaviour they name**
  - `institution/tests/test_data_migration.py:17-64`: the four "post-migration" tests count bad rows in an empty test database, so they always find 0. The `DEFAULT_INSTITUTION_*` override applies after migrations ran. Broken assignment logic in 0002 would pass.
  - `institution/tests/test_institution_add.py`, `AtomicRollbackTest`: the duplicate username is caught by form validation, so `transaction.atomic()` is never entered. Removing it would not fail the test. Fix: patch `create_user` to raise `IntegrityError`.
  - `institution/tests/test_branding.py:99-115`: the logo path checks are inside `if self.inst.logo:`, so an upload that saves nothing passes. It also writes to a fixed `/tmp/ndas_test_media_3_3` and never cleans up.
  - `institution/tests/test_middleware.py:260-300` and `test_feature_flag.py:50-65`: `assertIn(status, [200, 302])` accepts the logout redirect these tests should rule out, a trap AGENTS.md describes. Fix: assert 200.
  - `institution/tests/test_pdf_branding.py`: every test checks only that the constructor stores `institution`; no PDF is built, so missing branding or a crash on a missing logo would pass.
  - `institution/tests/test_superadmin_reports.py:228-246`: `CrossInstitutionExcelTest` does not override `PRIVATE_REPORTS_ROOT` as `PerInstitutionExcelTest` does, so the export test leaves job and workbook files in the real `private_reports/` folder.

## Checked and sound

- `/media/` authorization: traversal, backslash, NUL, near-miss folder names, other slugs, deactivated users and infected files are all refused before any byte is sent.
- Range, ETag and `If-Range` handling in `media_serving.py`, including file closing.
- Rollback of file copies when a patient move fails, and re-homing of uploads that overlap a move.
- Role checks on all institution views; admins can act only on USER accounts of their own institution, and `user_type` cannot be forged.
- `get_object_or_404` misses becoming redirects (through `handle_view_errors`) is asserted by existing tests, so it is not reported.

Cannot verify from diff: how many production rows were affected by items 13 and 14 (needs the pre-migration data), and the rendered look of item 7 (needs a browser).

Checked: every file in `assign/10-institution.txt`:
- `institution/__init__.py`
- `institution/apps.py`
- `institution/context_processors.py`
- `institution/forms.py`
- `institution/managers.py`
- `institution/media_move.py`
- `institution/media_serving.py`
- `institution/middleware.py`
- `institution/models.py`
- `institution/urls.py`
- `institution/views.py`
- `institution/tests/__init__.py`
- `institution/tests/test_admin_dashboard.py`
- `institution/tests/test_branding.py`
- `institution/tests/test_clinician_management.py`
- `institution/tests/test_context_switching.py`
- `institution/tests/test_cross_institution_404.py`
- `institution/tests/test_data_migration.py`
- `institution/tests/test_feature_flag.py`
- `institution/tests/test_file_storage.py`
- `institution/tests/test_institution_add.py`
- `institution/tests/test_isolation.py`
- `institution/tests/test_middleware.py`
- `institution/tests/test_models.py`
- `institution/tests/test_patient_move.py`
- `institution/tests/test_pdf_branding.py`
- `institution/tests/test_selector.py`
- `institution/tests/test_sidebar_access.py`
- `institution/tests/test_superadmin_dashboard.py`
- `institution/tests/test_superadmin_reports.py`
- `institution/migrations/0001_initial.py`
- `institution/migrations/0002_default_institution_data.py`
- `institution/migrations/0003_patientmovelog.py`
- `institution/migrations/0004_institution_logo_path_callable.py`
- `institution/migrations/0005_institution_short_name.py`
- `institution/migrations/0006_institutionswitchlog.py`
- `institution/migrations/0007_institutionswitchlog_add_timestamped_mixin.py`
- `institution/migrations/0008_rename_institution_switch_user_created_idx_institution_user_id_e25104_idx_and_more.py`
- `institution/migrations/__init__.py`
- `institution/management/__init__.py`
- `institution/management/commands/__init__.py`
- `institution/management/commands/repair_moved_patient_media.py`
- `institution/templatetags/__init__.py`
- `institution/templatetags/institution_tags.py`
- `templates/institution/add.html`
- `templates/institution/admin_dashboard.html`
- `templates/institution/clinician_add.html`
- `templates/institution/clinician_list.html`
- `templates/institution/edit.html`
- `templates/institution/partials/superadmin_overlay.html`
- `templates/institution/selector.html`
- `templates/institution/settings.html`
- `templates/institution/superadmin_dashboard.html`
- `templates/institution/superadmin_patient_move.html`
- `templates/institution/superadmin_reports.html`

Key dependencies inspected (relevant parts): `ndas/custom_codes/{error_handlers,validators,custom_methods}.py`, `ndas/settings.py`, `ndas/views.py`, `users/{models,views,utils,forms,decorators}.py`, `patients/{models,views}.py`, `video/{models,views}.py`, `referral/{models,views}.py`, `reports/views.py`, `reports/utils/excel_generator.py`, `reports/tests/export_helpers.py`, `templates/src/{base,messages,main_sidebar_menu}.html`, `templates/patients/partials/patient_view.html`, and the rule files (AGENTS.md, CLAUDE.md, the architecture spine's AD-101 to AD-112, DEPLOYMENT.md media sections; `requirements.txt` and `.bmad-loop/policy.toml` only skimmed).
