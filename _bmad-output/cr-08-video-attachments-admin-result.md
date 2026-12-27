---
title: "CR-08 Video, attachments and record admin"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "6ca73e4d134636a13c856f3603b0b2a2d4f87bdd"
---

# CR-08 Video, attachments and record admin: result

Both decisions and all 14 fixes are done. There is no migration and no new setting.

**Do once after the deploy:** run `manage.py fix_video_durations`. It replaces video lengths that were guessed from the file size, removes the ones it cannot confirm, and sets the status of older videos, which all say "pending". Try it first with `--dry-run`.

## Decisions by the user

- F-005: only the uploader or a superuser may replace an attachment's file. Each replacement is logged. Colleagues may still correct the title and description.
- F-015: the pages no longer show an access level. The database column stays.

## Verification & AC Proof

Tests: "V" is `video/tests/test_video_fixes.py`, "A" is `patients/tests/test_attachment_fixes.py`, "R" is `patients/tests/test_record_admin.py`. "Browser" is a run in headless Chrome on a scratch database with invented data.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-005 | `attachment_edit` in `patients/views.py`; `PatientFileAdmin` in `ndas/custom_codes/admin_mixins.py` | A `test_colleague_cannot_replace_the_file`, `test_colleague_can_correct_the_text_only`, `test_replacement_by_another_type` (log); R `test_only_the_uploader_or_a_superuser_can_replace_a_file`; browser | pass |
| F-015 | `templates/attachment/view.html`, `edit.html` | A `test_pages_do_not_claim_an_access_level` | pass |
| F-060 | `VideoForm.clean_video_file` | V `test_wrong_extension_names_the_allowed_formats`, `test_wrong_content_says_what_was_found` | pass |
| F-061 | `templates/video/edit.html` | V `test_page_treats_a_reply_that_is_not_json_as_an_error`; browser: edit with an expired session shows an error | pass |
| F-142 | `Video.save`, `video_edit` | V `test_replacement_resets_the_metadata_and_reads_the_new_file` | pass |
| F-143 | `extract_video_metadata`, `fix_video_durations`, `video/metadata_jobs.py` | V `test_unreadable_video_fails_without_a_guess`, `test_backfill_corrects_a_guess_and_the_old_status`, `test_backfill_removes_a_guess_it_cannot_confirm` | pass |
| F-144 | `VideoForm.is_duplicate`, `Video._discard_stored_file` | V `DuplicateTests` | pass |
| F-145 | `_render_video_list` in `video/views.py` | V `ListFilterTests`; browser: clear links on the three lists | pass |
| F-146 | `VideoForm`, `templates/video/add.html`, `edit.html` | V `test_pages_state_the_limits_of_the_settings`, `test_limit_follows_the_settings`; browser: 600 MB accepted, 3 GB and WMV refused | pass |
| F-147 | `video/metadata_jobs.py`, `extract_video_metadata` | V `MetadataStatusTests` | pass |
| F-148 | `VideoAdmin`, `ndas/custom_codes/admin_mixins.py` | R `test_staff_see_only_their_institution`, `test_video_and_its_patient_cannot_be_deleted_here`, `test_replaced_files_are_read_again_and_the_old_ones_removed` | pass |
| F-149 | `Attachment.clean`, `_determine_attachment_type` | A `test_replacement_by_another_type`; browser: PNG replaced by PDF | pass |
| F-150 | `attachment_add`, `templates/attachment/add.html` | A `test_refused_upload_says_why_and_stores_nothing`, `test_too_large_upload_names_the_limit`; browser: the reason is shown and the chosen file stays | pass |
| F-151 | `templates/attachment/edit.html`, `view.html`, `templates/bookmark/view.html` | A `test_scripts_run_after_jquery`; browser: size and type checks run, no script error on the three pages | pass |
| F-152 | `patients/admin.py` | R `test_every_page_opens`, `test_author_and_editor_are_recorded_and_not_editable`, `test_new_patient_needs_an_institution`, `test_gma_conclusion_is_asked_for_and_stored` | pass |
| F-202 | `video_add`, `video_edit` | V `test_recording_before_birth_is_a_form_error` | pass |

Full suites: 1,961 Django tests pass, in four parts with separate databases (391 + 768 + 475 + 327). `manage.py check` finds nothing and no migration is missing. Two of the parts show a run time of more than eight hours because the computer went to sleep during the run.

Against the old code, 52 of the checks in the three new test files fail and 14 stop with an error (counted before the last three admin tests were added).

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them.

Fixed during the review:

- Staff could still replace a colleague's file in Django admin, against F-005.
- The admin pages of a video or attachment would have failed for an account that may only view them.
- An old "Invalid file type" message stayed on the video pages after a good file was chosen.

## Rulings

- All record pages in Django admin are limited by institution, not only videos - the same gap was on every page.
- Videos and attachments cannot be deleted in Django admin, and so neither can a patient who has any - the admin page would leave the files on disk, and for a video also delete its assessment - use the app's delete pages.
- The institution of a patient is required when adding one in Django admin and read-only afterwards - the patient move page also moves the files.
- Django admin refuses a GMA whose video belongs to another patient, or whose Normal conclusion contradicts the diagnoses - as in the app.
- "New Videos" has no status filter - it only holds videos without an assessment.
- A stored length without a resolution counts as an old guess - reading a file always gives both - if wrong, the length is read again.
- Attachment descriptions keep `<` and `&` as typed. Earlier edits stored them as `&lt;`; those are not converted.
- `institution/tests/test_patient_move.py`: one test replaced a file of an unknown uploader. The writer is now its uploader.

## Known limits

- NOT VERIFIED on PostgreSQL. All tests ran on SQLite.
- The metadata job was tested with a simulated reader. No real video file was read in this story.
- The scripts in the pages were checked in the browser by hand; no automated test runs them.
