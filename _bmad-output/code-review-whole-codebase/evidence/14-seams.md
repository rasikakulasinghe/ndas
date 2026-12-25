# 14 - Cross-app seams

- **Login still enforces the legacy global subscription in multi-institution mode, locking out every non-superuser**
  - Where: `users/views.py:127-165` (`loginPage`), against `users/middleware.py:85-89`; row defaults at `users/models.py:858`.
  - Trigger: `MULTI_INSTITUTION_ENABLED=True` (the default). `Subscription` row pk=1 is auto-created with `duration_days: 30`, `grace_period_days: 7`, and nobody extends it.
  - Outcome: 38 days after that row's start date, every clinician and institution admin of every hospital is refused at login ("The system subscription expired..."), although their own `Institution.subscription_status` is `ACTIVE`. Already-open sessions keep working, so it shows up gradually.
  - Evidence: the middleware states the opposite contract: "a global expiry must not log out institutions whose own subscription is active", then `if getattr(settings, 'MULTI_INSTITUTION_ENABLED', False): return None`. `loginPage` has no such check: `if not user.is_superuser:` ... `subscription = Subscription.get_global_subscription()` ... `if subscription.is_expired:` ... `return render(request, 'users/login.html', ...)`.
  - Docs agree with the middleware: `arch-spine-ndas.md:320` says only `False` "returns to single-institution mode with one global subscription".
  - Fix: run the global check in `loginPage` only when `MULTI_INSTITUTION_ENABLED` is False. In multi mode use the user's institution status. Add a login test with an expired global row and an ACTIVE institution.

- **Clinicians and admins created through `/institution/` have `is_staff=False`, but video viewing and every delete require `is_staff`**
  - Where: `institution/forms.py:184` and `institution/views.py:169` (creators); `ndas/custom_codes/delete_helpers.py:57` and `video/views.py:132` (consumers).
  - Trigger: a superadmin onboards an institution, or its admin adds a clinician. Neither path sets `is_staff`.
  - Outcome, viewing: such a user, including the institution's own ADMIN, cannot open a colleague's video in the same institution. `video_view` redirects with "You do not have permission to view this video", although the patient page, video manager and GMA pages link to it, the same user may create or edit its GMA assessment, and `/media/` serves the file by institution.
  - Outcome, deleting: they can never delete their own videos, attachments, assessments or problems (403), although `video_edit` lets them edit the same record on ownership alone.
  - Evidence: `if not request.user.is_staff and video.added_by != request.user:`; `if user.is_staff and entity.added_by == user: return True`; the form sets only `user_type`, `institution` and `is_active`. The separate `/users/admin/` forms expose `is_staff`, so it can be granted by hand there.
  - Fix: decide the rule from role and institution. Viewing: institution scope is enough. Deleting: the owner in scope, or set `is_staff` consistently at both creation points. Test with an account made by `InstitutionClinicianForm`; `video/tests/test_crud.py:192` covers only a staff colleague.

- **Accounts created through `/institution/` cannot log in until an email verification nobody sends, and `EMAIL_VERIFICATION_REQUIRED` is ignored**
  - Where: `users/utils.py:224-232`, `users/views.py:116`, `ndas/settings.py:238`, `institution/views.py:133` and `:815`.
  - Trigger: an onboarded admin or new clinician (non-staff, `is_email_verified=False` by default) signs in with the password they were given.
  - Outcome: login is refused. The creating view reported success, sent no verification email and gave no hint. The user must find the resend button, which needs working SMTP. Setting `EMAIL_VERIFICATION_REQUIRED=False` changes nothing.
  - Evidence: `if user.is_superuser or user.is_staff: return False` then `return not user.is_email_verified`. In Python, `EMAIL_VERIFICATION_REQUIRED` appears only at its definition in settings, yet the `env files/.env*.example` profiles offer it.
  - Fix: return False when the setting is False, and call `send_email_verification` (or mark the address verified) from both creation views, with a message saying which happened.

- **Subscription status is not enforced on `/institution/` pages**
  - Where: `institution/middleware.py:75-76` and `_check_institution_access`.
  - Trigger: the ADMIN of an institution whose status is `GRACE` or `EXPIRED` uses `/institution/clinicians/add/`, `/institution/clinicians/<id>/toggle-status/` or `/institution/settings/` directly.
  - Outcome: under GRACE ("Only read access is permitted") they can still create or disable accounts and change branding. Under EXPIRED, a session that stays on `/institution/` pages is not logged out and can do the same.
  - Evidence: `if request.path.startswith('/institution/'): return self._check_institution_access(request)`; that method only calls `get_access_denial_message`, which tests for a missing or inactive institution. `_check_subscription` is reached only from `_resolve_user_context`. The views have no subscription check. The bell poll that would hit the check is not rendered there (next item).
  - Fix: for non-superadmins on `/institution/`, also run the subscription check against `request.user.institution`.

- **Institution admins lose their branding and notification bell on their own institution pages**
  - Where: `institution/middleware.py:75-76`, `institution/context_processors.py`, `templates/src/navbar.html:107`, `templates/src/main_sidebar_menu.html:25-54`.
  - Trigger: an ADMIN opens `/institution/admin/`, `/institution/clinicians/` or `/institution/settings/`.
  - Outcome: the bell disappears and the sidebar shows the generic "NDAS" name instead of the institution's name and logo, including on the page where the logo is uploaded. `/institution/admin/` is headed "NDAS Network".
  - Evidence: `{% if request.user.is_authenticated and request.institution %}`; `active_institution = getattr(request, 'institution', None)`; the middleware returns before setting `request.institution` on this prefix. The views work only because of their own fallback, `_get_admin_institution`.
  - Fix: for non-superadmins, have the context processor fall back to `request.user.institution`, and test `active_institution` in the navbar.

- **The GRACE exemption for `/referral/` also allows brand-new referrals**
  - Where: `institution/middleware.py:177-180`; `referral/views.py:61` (`referral_initiate`).
  - Trigger: a clinician of a GRACE institution POSTs `/referral/initiate/<patient_id>/`.
  - Outcome: a new cross-institution referral with a full patient snapshot is created while the institution is meant to be read-only.
  - Evidence: `if request.method != 'GET' and not request.path.startswith('/referral/'):` with the comment "active referrals continue to completion". `referral_initiate` has no status check. `referral/tests/test_lifecycle.py:189` covers only closing under GRACE.
  - Fix: exempt reply, close and notification URLs by name instead of the whole prefix, and test that initiate is blocked. If new referrals in GRACE are intended, correct the comment and the message.

- **A full restore permanently loses records saved between the snapshot and the apply step**
  - Where: `backup/restore_apply.py:1137-1144` and `_delete_scope` (`:868`); no counterpart in `patients`, `video`, `problemlist` or `institution`.
  - Trigger: during a full restore, a clinician adds a patient, video or assessment, or a superadmin moves a patient into the scope, after `take_snapshot` has exported that model and before `apply_restore` runs. The snapshot copies all media after its database pass, so with large media this window can be long.
  - Outcome: `_delete_scope` deletes by scope at apply time, so the new row goes. It is in neither the uploaded archive nor the pre-restore snapshot, so rollback cannot recover it. The user had been told the save succeeded.
  - Evidence: `snapshot, snapshot_skipped = take_snapshot(...)`, then `preflight(...)`, then `apply_restore(upload, job)`. The lock in `backup/job_lock.py` covers only other `BackupJob`s, and no other app checks for a running restore. The start page says only "First takes a snapshot of the current data, then replaces it with the archive's in one step."
  - Fix: block writes for the affected institutions while a full restore is pending or running (the institution middleware is the natural place), or compare in-scope rows with the snapshot inside the apply transaction and abort if any was added or changed. At minimum, warn on the start page.

- **After a full restore on PostgreSQL, primary keys can be reused, so old bookmarks and referral links attach to a different patient**
  - Where: `backup/restore_apply.py:965-974` (`_reset_sequences`); consumers `patients/models.py` `Bookmark` (`object_id`, no foreign key) and `referral/views.py:568`.
  - Trigger: PostgreSQL. A backup is taken when the highest patient id is 100; patients 101-110 are added and some are bookmarked or referred; the backup is restored; a new patient is then registered.
  - Outcome: the new patient gets id 101. An existing bookmark titled for the old patient 101 now opens the new one, and an incoming referral whose snapshot holds `patient_id` 101 can be listed under the wrong child. Bookmarks of videos, attachments and assessments are affected the same way. SQLite is not affected (`AUTOINCREMENT` keeps its counter).
  - Evidence: Django's PostgreSQL `sequence_reset_sql` issues `setval(..., coalesce(max(id), 1), ...)`, which can move the sequence backwards. The module says "Referral models and `Bookmark` are never read or changed".
  - Fix: only ever advance the sequence (the greater of its current value and `max(id)`), and delete or report bookmarks whose target no longer exists after the restore.

- **Rolling back with the pre-restore snapshot does not bring back referral links or patient-move history**
  - Where: `backup/restore_apply.py:927-944` (`_fix_references`); `backup/services.py` `_model_export_plan`.
  - Trigger: a full restore of an older archive that lacks some current patients, then a restore of the automatic snapshot to undo it.
  - Outcome: the patients return with their original ids, but `ReferralSent.patient` stays null, so their sent referrals vanish from the patient's Referrals tab. Their `PatientMoveLog` rows, the database audit trail of institution transfers, are gone.
  - Evidence: `.update(patient=None)` and `orphaned_logs._raw_delete(orphaned_logs.db)`. `PatientMoveLog` is not among the 13 exported models, and referral rows are skipped on load. `restore_preview.html:189` tells the user "existing referrals are left untouched".
  - Fix: before clearing, save the affected `(referral pk, patient pk)` pairs and move-log rows with the snapshot job and re-apply them when that snapshot is restored; at least relink from `snapshot_data['patient_id']`. Correct the preview text.

- **Clicking a referral notification opens an unstyled page fragment**
  - Where: `referral/signals.py:40, 93, 135, 147`, `templates/referral/notification_panel.html`, `referral/views.py:686-687`.
  - Trigger: a clinician clicks any referral notification in the navbar bell.
  - Outcome: the bell submits a normal form POST, the view redirects to the HTMX partial, and the browser shows bare `thread_panel.html` with no layout, CSS or scripts. The Reply form has only `hx-post` and no `method` or `action`, so submitting it there is a plain GET and the reply is not saved.
  - Evidence: `return redirect(target)`; `thread_panel.html` has no `{% extends %}`; `<form hx-post="{% url 'referral:referral-reply' referral_uuid %}" ...>`. Backup notifications, which share the model, link to full pages.
  - Fix: have `referral_thread_panel` render a full page when the request is not from HTMX; this also repairs links already stored. Alternatively link to the inbox with the thread preselected.

- **Shared delete helpers use names that do not exist on the patient models, so delete dialogs omit data**
  - Where: `ndas/custom_codes/delete_helpers.py:175, 216, 312-313`; rendered through `{% delete_modal %}`, for example `templates/patients/edit.html:662`, `templates/attachment/view.html:464`, `templates/gpa_record/view.html:224`.
  - Trigger: open the delete dialog from the patient edit page, an attachment page or a GPA page.
  - Outcome: deleting a patient from the edit page never says how many assessments go with it, the attachment dialog never shows the file, and the dialog's redirect after deleting a GPA record is the dashboard (`/`) instead of the patient manager.
  - Evidence: `entity.assessments.count() if hasattr(entity, 'assessments') else 0`, but the related names are `gm_assessments`, `hine_assessments`, `developmental_assessments`, `cdic_records` and `gpa_assessments`; `hasattr(entity, 'file')`, but the field is `attachment`; the redirect key is `'GPARecord'`, but the class is `GeneralPaediatricAssessment`. The `hasattr` guards hide the mismatch.
  - Fix: use the real related names, field and class name, drop those `hasattr` fallbacks, and test each entity's warnings and redirect.

- **The patient delete dialog promises that bookmarks are deleted; they are not**
  - Where: `patients/views.py:412`; `patients/models.py` `Bookmark`.
  - Trigger: delete a patient when the patient, or one of their videos or assessments, has been bookmarked.
  - Outcome: every user's bookmarks remain, with titles and descriptions that may identify the child, and point at nothing.
  - Evidence: `"All bookmarks related to this patient will be deleted"`; `Bookmark.object_id` is a `PositiveIntegerField` with no foreign key, and no signal or delete path removes the rows.
  - Fix: delete matching bookmarks through `Bookmark.MODEL_MAPPING` in the same transaction, for the patient and its children, or correct the text.

- **Patient move: wrong statement about open referrals, and the old institution keeps reading the live name**
  - Where: `templates/institution/superadmin_patient_move.html:96`; `referral/views.py:254`.
  - Trigger: move a patient who has an open referral.
  - Outcome: the page says "Active referrals will continue to their conclusion before the move takes full effect", but the record and files leave the source institution in that same request. Afterwards the source clinician's inbox still shows `ref.patient.baby_name` from the record the other institution now owns, including later edits. The thread itself uses the frozen snapshot.
  - Evidence: `patient.institution = destination` then `patient.save(...)` with no referral condition; `'patient_name': ref.patient.baby_name if ref.patient else ref.snapshot_data...`.
  - Fix: state that the move is immediate, and take the inbox name from `snapshot_data`.

## Seams traced without a finding

- `for_institution(None)`: the callers in patients, video, problemlist and reports pass `get_scoped_institution(request)`, which denies a non-superuser with an unresolved institution. Referral uses `for_institution_or_none`.
- Referral access: a referral grants no live patient, video, report, problem or `/media/` access. The receiver sees only the frozen snapshot; attachments are listed by file name.
- Patient move and files: videos and attachments are re-homed. Patient edit, video edit, attachment edit and metadata extraction do not write a stale institution or file name back.
- `/media/` shared prefixes cover the profile, developer, tutorial, report and legacy logo folders.
- Backup covers both patient-linked file fields. Leaving out users, institutions and bookmarks is documented (`arch-spine-ndas.md:334`).
- Detached commands pass only ids, re-read their request from storage and load settings through `manage.py`.
- URL names: a static check of `{% url %}`, `reverse` and `redirect` names against every `urls.py` found no broken name in live code. The one unresolved name (`patient-manager`) is in a docstring.

Known and documented, so not raised: per-process `LocMemCache` can refuse report downloads across workers (`DEPLOYMENT.md` 1.9).

Cannot verify statically: PostgreSQL sequence behaviour in this project (no driver is pinned; read from Django source), and the real length of the snapshot-to-apply window.

Checked: seams - `request.institution` and `get_scoped_institution` consumers; subscription enforcement; delete and ownership rules; referral access and snapshot; patient move and media; bookmarks; backup/restore model and media coverage; detached commands; signals and on_delete; delete modal, notification and overlay partials; URL names; shared settings.
Key files (whole or the relevant parts) - institution/{middleware,managers,models,media_move,views,forms,urls,context_processors}.py, institution/templatetags/institution_tags.py, institution/management/commands/repair_moved_patient_media.py; ndas/{settings,urls,views}.py; ndas/custom_codes/{custom_methods,delete_helpers,detached,validators,error_handlers}.py; ndas/templatetags/delete_modal_tags.py; referral/{models,views,urls,signals,utils,forms,apps,admin}.py; patients/{models,views,urls,admin}.py; video/{models,views,admin,metadata_jobs}.py and its commands; problemlist/{models,views}.py (scoping and delete calls only); reports/views.py, reports/utils/{export_jobs,storage}.py, reports/utils/{pdf_generator,excel_generator}.py (scoping only) and its commands; backup/{services,job_lock,restore_apply,restore_import,notifications,views,restore_preview,restore_validation}.py and run_restore.py; users/{views,middleware,models,utils,forms}.py; templates for referral, institution move, backup preview and status, navbar, sidebar and delete modal.
Rules - AGENTS.md and CLAUDE.md (in context); arch-spine-ndas.md with its companions and DEPLOYMENT.md searched, not read in full; requirements.txt and .bmad-loop/policy.toml not opened.
