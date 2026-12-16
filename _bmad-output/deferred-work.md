# Deferred work

- source_plan: none
  summary: T3 -- 'Terminate session' must actually delete the Django session (ADV-06, EDGE-04)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T4 -- Stop trusting client-controlled X-Forwarded-For for audit IPs and geolocation (ADV-11, EDGE-06, EDGE-07)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T5 -- Fix bookmark ownership: added_by vs owner, cross-user filters, .get() crashes, delete rights (ADV-17..20, ADV-53, EDGE-20..23)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T6 -- Set added_by/last_edit_by in all remaining create/edit views and test it (ADV-35, EDGE-28, GAP-04, GAP-05)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T7 -- Refresh attachment file metadata when the file is replaced (ADV-36, EDGE-29)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T8 -- Per-institution Excel export: formula escaping, wrong field sex, isolation test (ADV-27, ADV-28, GAP-09, GAP-10)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T9 -- Whitelist patient_fields in the Excel export (ADV-30, EDGE-34)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T10 -- Escape free text before ReportLab Paragraph (ADV-31, EDGE-38)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T11 -- Fix the validators.py event-handler regex that truncates clinical text (ADV-26, EDGE-41)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T12 -- Make BHT/NNC/PIN uniqueness per institution (ADV-25, EDGE-25)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T13 -- Deny access for deactivated institutions and institution=None non-superusers (ADV-42, EDGE-12, EDGE-13, EDGE-14)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T15 -- Preserve expired_username across logout() session flush (ADV-44, EDGE-11)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T16 -- Remove duplicate logout audit rows (ADV-46, EDGE-05)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T17 -- Referral reply/close race, wrong notification recipient, patient matched by name (ADV-39, ADV-40, EDGE-16..18, GAP-13)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T18 -- Restrict and paginate the clinician enumeration endpoint (ADV-41, EDGE-19)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T19 -- Patient move: validate destination and move media to the new slug (ADV-03, ADV-43, EDGE-51, EDGE-52)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T20 -- Stop echoing raw exception text to users (ADV-33, ADV-34, EDGE-31)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T21 -- Problem-list endpoints: method guards, rate limits, validated GET params (ADV-48, ADV-49, EDGE-32, EDGE-33)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T22 -- Use local dates instead of UTC .date() for ages and dates (ADV-51, EDGE-45)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T23 -- Make calculate_age_string calendar-accurate (ADV-52, EDGE-43)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T24 -- Delete DB row before deleting the stored file (ADV-54, EDGE-30)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T25 -- Per-type size limits and MIME tests in the attachment validator (EDGE-42, GAP-11)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: T26 -- Add tests for delete-permission and institution-isolation gates (GAP-01, GAP-02, GAP-06, GAP-07)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: misc-security-config -- Media serving and settings hardening: ADV-01, ADV-02, ADV-07..10, ADV-12..16, ADV-32
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: misc-bugs -- Unthemed bugs and edge cases: ADV-21..24, ADV-29, ADV-37, ADV-45, ADV-50, ADV-55, ADV-56, and unthemed EDGE findings (EDGE-01, 03, 08, 24, 26, 27, 35..37, 39, 40, 44, 46..50, 53)
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: none
  summary: misc-gaps -- Remaining verification gaps: GAP-03, GAP-08, GAP-12 and any GAP not covered by a theme
  evidence: Split from CODE_REVIEW_FINDINGS.md intent on 2026-12-11; user chose to build T1+T2 (user privilege hierarchy) first.
- source_plan: plan-t1-t2-user-privilege-hierarchy.md
  summary: EDGE-10 -- decide whether admin_required should admit plain is_staff users or only ADMIN/SUPERADMIN/superuser
  evidence: Split from T2 on 2026-12-11; user chose to keep staff access to admin user pages for now.
- source_plan: `_bmad-output/plan-t1-t2-user-privilege-hierarchy.md`
  summary: Untrack compiled `__pycache__/*.pyc` files from git and gitignore them
  evidence: `users/__pycache__/views.cpython-313.pyc` and `users/tests/__pycache__/test_security.cpython-313.pyc` show as modified after a test run, so bytecode is tracked.
- source_plan: none
  summary: GAP-05 -- Repair root tests/test_integration.py (bad URL names add-video/add-gmassessment/patient-timeline, gmassessment_set) so its assertions run
  evidence: Split from T6 build on 2026-12-11; user chose to keep T6 on the tracking-field views and defer the integration-suite rewrite.
- source_plan: `_bmad-output/plan-t6-tracking-fields.md`
  summary: Fix `bookmark_add` not setting `added_by`/`last_edit_by` (with T5), and until then note it in the AGENTS.md `added_by`/`last_edit_by` pitfall
  evidence: `patients/views.py` ~1476 `Bookmark.objects.create(...)` sets only `owner`; T6 removed the "Still missing today" sentence, which never named `bookmark_add`, so AGENTS.md no longer flags any remaining violation.
- source_plan: `_bmad-output/plan-t3-terminate-session.md`
  summary: Track `/admin/` logins in `UserSession` so they can be listed and terminated
  evidence: `create_or_update_user_session()` is called only from `loginPage` (`users/views.py`), so a session opened through Django admin has no row and "Terminate All Others" never reaches it.
- source_plan: `_bmad-output/plan-t3-terminate-session.md`
  summary: Fix `templates/users/send_verification.html` and `verification_expired.html`, which extend a nonexistent `base.html`
  evidence: Same defect as `user_activity.html` (fixed in T3), which raised TemplateDoesNotExist; only `templates/src/base.html` exists.
- source_plan: `_bmad-output/plan-t5-bookmark-ownership.md`
  summary: Fix the patient list status badge, which shows "NEW" for every patient without a bookmark badge
  evidence: `templates/patients/manager.html` (~264, 268, 289, 293) reads `has_videos_ann` and `is_discharged_ann`, which nothing sets; the queryset annotations are `_has_videos` and `_is_discharged`, which templates cannot read.
- source_plan: `_bmad-output/plan-t5-bookmark-ownership.md`
  summary: Fix the DA list's Delete action, whose confirmation modals are never rendered
  evidence: `templates/develop_assemnt/manager.html` (~340) loops over `da_records`, but the views pass `da_record_list`.
- source_plan: `_bmad-output/plan-t5-bookmark-ownership.md`
  summary: Gitignore rotated logs (`logs/django.log.*`)
  evidence: `.gitignore` names only `logs/django.log` and `logs/security.log`, so a rotated `logs/django.log.1` shows as untracked and could be committed with user and patient names in it.
- source_plan: `_bmad-output/plan-t4-trusted-client-ip.md`
  summary: Unwrap IPv4-mapped IPv6 addresses (`::ffff:a.b.c.d`) in `get_ip_address`
  evidence: django-ratelimit masks any address containing `:` to /64, so behind a dual-stack listener every IPv4 client shares one login limit. The documented `listen 80` Nginx config is not affected.
- source_plan: `_bmad-output/plan-t4-trusted-client-ip.md`
  summary: Add a root (or per-app) logger to `LOGGING` so application warnings reach the log files
  evidence: `ndas/settings.py` configures only the `django*` loggers and `users.middleware`; others, including the missing-client-IP warning, go to stderr only.
- source_plan: `_bmad-output/plan-t4-trusted-client-ip.md`
  summary: Fix the sample Nginx config in `env files/.env.production.postgresql.example`, which serves `/media/` from disk without login
  evidence: Line ~334 uses `alias` for `/media/`, while `DEPLOYMENT.md` proxies it to the app so access is checked; copying the sample exposes patient files.
- source_plan: `_bmad-output/plan-t11-clinical-text-truncation.md`
  summary: Stop the tag strip in `sanitize_text_input` deleting clinical text between `<LLN`-style comparisons and a later `>`, and make it catch reassembled tags
  evidence: `Na <LLN today, K 5.9 and CRP >40 since Monday` is stored as `Na 40 since Monday`; the single pass also turns `<<b>script>` into `<script>`. Both predate T11.
- source_plan: `_bmad-output/plan-adv-27-export-crash.md`
  summary: Escape baby_name, bht, nnc_no and institution names in the per-institution Excel export (ADV-28, GAP-09)
  evidence: per_institution_aggregate() writes them with ws.cell(value=...) and no escape_excel_formula(); until ADV-27 was fixed the export crashed before saving any patient row, so this is now reachable.
- source_plan: `_bmad-output/plan-adv-28-export-formula-escaping.md`
  summary: Sanitize and de-duplicate sheet names in the network Excel export (ADV-29)
  evidence: `cross_institution_aggregate()` passes `inst.name[:31]` to `create_sheet()`; openpyxl raises ValueError on any of `[]:*?/\`, so one institution with such a name blocks the export for all.
- source_plan: `_bmad-output/plan-t13-institution-access.md`
  summary: EDGE-14 -- Convert direct `getattr(request, 'institution', None)` reads in views to `get_scoped_institution`
  evidence: Split from T13 on 2026-12-12 by user decision; about 45 sites, and the helper raises PermissionDenied for users with an institution when MULTI_INSTITUTION_ENABLED=False, so Phase 1 needs handling first.
- source_plan: `_bmad-output/plan-t10-pdf-free-text-escaping.md`
  summary: Wrap long free text in the PDF report tables, which currently runs off the page
  evidence: `reports/utils/pdf_generator.py` passes comments, management plan and the GPA clinical fields to `Table` as plain strings; ReportLab does not wrap those, only breaks them at newlines. Wrapping them in `Paragraph` needs the same `escape()`.
- source_plan: `_bmad-output/plan-t17-referral-integrity.md`
  summary: Show the "referral is closed" message when an HTMX reply is rejected
  evidence: The reply form in `templates/referral/thread_panel.html` uses `hx-swap="innerHTML"`; htmx does not swap 4xx responses and no override exists, so the user sees nothing. Not checked in a browser.
- source_plan: `_bmad-output/plan-t17-referral-integrity.md`
  summary: Give `notify_referral_received` its own savepoint
  evidence: It runs on `ReferralSent.objects.create()` inside `referral_initiate`'s `atomic()` block; a failed notification insert is swallowed but leaves the transaction unusable, so the whole referral is lost.
- source_plan: `_bmad-output/plan-t19-patient-move.md`
  summary: Repair the files of patients moved between institutions before T19
  evidence: Earlier moves changed only `patient.institution`, so their videos and attachments are still under the old institution's slug: the new institution gets 403, the old one can still fetch them, and the new one's backups omit them. `PatientMoveLog` lists the affected patients; `institution/media_move.py::PatientMediaMove` can re-home them from a management command.
- source_plan: `_bmad-output/plan-t19-patient-move.md`
  summary: Stop a patient edit that overlaps a move from writing the old institution back
  evidence: A patient edit loaded before a move and saved after it saves the whole row, including the old `institution`. The patient returns to the source institution while the files stay under the destination slug, so the source gets 403 on them.
- source_plan: `_bmad-output/plan-t19-patient-move.md`
  summary: Delete (or track) the files superseded when a video or attachment is replaced
  evidence: `video_edit` never deletes the replaced file, and `attachment_edit` reads `old_file` after form validation has already put the new upload on the instance. No record names the old file, so a patient move leaves it under the source slug, where source users can still fetch it.
- source_plan: `_bmad-output/plan-t7-attachment-metadata-refresh.md`
  summary: Fix `LatestAssessmentTiebreakerTest.test_get_latest_gma_assessment_breaks_tie_by_id`, which errors in `patients/tests/test_models.py`
  evidence: Fails at the baseline commit too: `Video.clean` rejects a `recorded_on` earlier than the patient's birth date.
- source_plan: `_bmad-output/plan-t7-attachment-metadata-refresh.md`
  summary: Re-run the virus scan (and reset `scan_result`) when an attachment's file is replaced
  evidence: `Attachment.save()` schedules the scan only when `is_new`, so a replaced file keeps the old scan verdict.
- source_plan: `_bmad-output/plan-t12-per-institution-identifiers.md`
  summary: Scope the backup restore's patient identifier preflight (`backup/restore_apply.py`, `PATIENT_IDENTIFIER_FIELDS`) per institution
  evidence: It checks `bht`/`nnc_no`/`ptc_no`/`pc_no`/`pin` against all patients and within the whole archive, so after T12 it can reject a valid restore where two institutions share a number.
- source_plan: `_bmad-output/plan-t24-delete-row-before-file.md`
  summary: Fix `VideoDeleteViewTest` superuser cases (and failing `patients.tests.test_views` dashboard, birth-weight and patient-delete tests), which fail with 302 or errors
  evidence: Seen during the T24 run; the superuser test client is redirected (probably the institution middleware). Not compared against the baseline commit.
- source_plan: `_bmad-output/plan-t20-exception-text.md`
  summary: ADV-33 -- Build the Excel exports (`reports/views.py` builder, `institution/views.py` superadmin reports) outside the request using the detached-command pattern from `backup`
  evidence: T20 fixed only the echoed error text; the exports still run synchronously in the request thread, so a large export can hit the worker timeout. The ADV-33 heading in CODE_REVIEW_FINDINGS.md is struck for the text half only.
- source_plan: none
  summary: T22 + T23 -- Fix dates and ages: use `timezone.localdate()` instead of the UTC `.date()` and guard a missing `dob_tob` (`video/models.py:362-367`), and replace the 30/365-day approximation in `calculate_age_string` so it cannot print "12 months" (`custom_methods.py:576-595`).
  evidence: Split from the T21/T22/T23/T25/T26 request; each is an independently shippable goal. T22 and T23 are kept together because both change age and date calculation.
- source_plan: none
  summary: T25 -- Choose the attachment size cap per extension (`IMAGE_MAX_SIZE` or `DOCUMENT_MAX_SIZE`) in `validators.py:661-666`, and add tests for the attachment MIME sniffing (GAP-11).
  evidence: Split from the T21/T22/T23/T25/T26 request; independently shippable.
- source_plan: none
  summary: T26 -- Add tests for the delete-permission and institution-isolation gates (GAP-01, GAP-02, GAP-06, GAP-07). Tests only, no production change.
  evidence: Split from the T21/T22/T23/T25/T26 request; best built last so the tests cover the code the earlier themes changed.
- source_plan: `_bmad-output/plan-t22-t23-dates-and-ages.md`
  summary: Use local dates in `Patient.getCurrentAge` / `getCorrectedAge` (`patients/models.py:~651`)
  evidence: They still use `timezone.now().date()` and `dob_tob.date()` (UTC dates), the same defect T22 fixed in `video/models.py`.

- source_plan: `_bmad-output/plan-t25-t26-attachment-limits-and-delete-gate-tests.md`
  summary: T25/T26 tests write real files to MEDIA_ROOT (DeleteGateTest, CrossInstitution404Test) without temp-dir redirection or cleanup.
  evidence: Tests create Video/Attachment rows with SimpleUploadedFile under FileSystemStorage; reports tests already use a tempfile pattern.
- source_plan: `_bmad-output/plan-t25-t26-attachment-limits-and-delete-gate-tests.md`
  summary: Cross-institution 302 assertions for attachment-view/edit and gpa-view should compare the redirect target against the same-institution success case.
  evidence: assertNotIn on a redirect body is vacuous; a redirect for another reason would still pass.
