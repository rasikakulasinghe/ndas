---
title: "CR-09 Reports and exports"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "ae2c1d2618e0b76346933f7e1145ca9f1187a56e"
---

# CR-09 Reports and exports: result

All six decisions and all 14 fixes are done.

**Do at the deploy:**

1. Run `pip install -r requirements.txt`. The new package `uharfbuzz` joins Sinhala and Tamil letters in PDFs.
2. Run `manage.py migrate`. The migration `reports/0003` deletes three settings that no code reads.
3. On a VPS, add the hourly `purge_report_files` cron job (`DEPLOYMENT.md` 2.8).
4. Exports made before the deploy can no longer be downloaded. Their job files in `private_reports/jobs/` still hold session keys until the purge deletes them.

## Decisions by the user

- F-006: the option is now called "Remove names and hospital numbers". The page and the workbook say that the export is not anonymous. The data in the export did not change.
- F-016: Noto fonts are bundled in `reports/fonts/`, with letter joining.
- F-017: the download checks the user and session in the job file.
- F-018: Report History lists the exports of the current session.
- F-019: "Generate Report" on a patient page makes a PDF of that patient, with a list of all assessments.
- F-020: the three settings without effect are deleted. Django admin records who edits templates and settings.

## Verification & AC Proof

Tests are in `reports/tests/test_report_fixes.py`. The pages were also used in Chrome with invented data: patient PDF, form errors that keep the entered values, export, the message after a 429, download, history and delete. The only page errors were a missing favicon and the 429 made for the test.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-006 | `builder.html`; `add_summary_statistics_sheet` in `reports/utils/excel_generator.py` | `test_names_removed_note`, `test_first_page_ticks_all_data_but_not_the_removal_of_names` | pass |
| F-016 | `reports/utils/fonts.py`, `text_paragraph` in `reports/utils/pdf_generator.py` | `test_every_script_gets_a_font_that_has_its_letters`, `test_letters_are_joined`; page images of a sample checked by eye | pass |
| F-017 | `_owned_job`, `export_download` in `reports/views.py` | `test_download_does_not_depend_on_the_cache`, `test_other_users_and_sessions_get_404` | pass |
| F-018 | `report_history`, `export_delete`; `list_jobs`, `delete_job` in `reports/utils/export_jobs.py` | `test_history_lists_and_deletes_the_exports_of_the_session`, `test_running_export_is_listed_but_not_deleted`, `test_purged_file_is_not_listed` | pass |
| F-019 | `download_patient_pdf`, `PatientPDFGenerator` | `test_patient_pdf_is_limited_to_the_institution`, `test_patient_page_links_to_the_pdf` | pass |
| F-020 | `reports/migrations/0003_remove_unused_config.py`, `reports/admin.py` | `ReportSettingsTest` | pass |
| F-062 | `add_developmental_assessments_sheet` | `test_developmental_sheet_has_language_and_social_values` | pass |
| F-063 | `age_cells`; `reports/utils/dates.py` | `test_age_at_assessment_uses_local_dates` | pass |
| F-064 | `DAAssessmentPDFGenerator`; CDIC and GPA in both generators | `test_developmental_pdf_has_every_part`, `test_age_range_with_one_end`, `test_discharge_details`, `test_discharge_fields_are_exported` | pass |
| F-065 | `format_date`, `format_datetime`; `per_institution_aggregate` | `test_times_are_local`, `test_institution_workbook_has_local_birth_time` | pass |
| F-066 | `info_table` (`splitInRow`) | `test_notes_longer_than_a_page` | pass |
| F-067 | `_render_builder`, `_parse_builder_form` | `test_error_keeps_the_submitted_values`, `test_no_known_patient_field_is_refused` | pass |
| F-068 | `generate` in `reports/utils/excel_generator.py` | `OnePatientGroupTest`, `test_filters_that_cannot_be_used_are_refused` | pass |
| F-153 | `escape_excel_formula` in `ndas/custom_codes/custom_methods.py` | `test_control_characters_do_not_break_the_export` | pass |
| F-154 | `calculate_quality_metrics` | `test_quality_figures_describe_the_exported_rows`, `test_quality_figures_follow_the_dates` | pass |
| F-155 | `export_status`, `export_status.html` | `test_status_allows_an_hour_of_polling` | pass |
| F-156 | `DEPLOYMENT.md` 2.8 | read | done |
| F-157 | `_session_hash`, `is_owner` in `reports/utils/export_jobs.py` | `test_job_files_do_not_hold_the_session_key` | pass |
| F-158 | `cross_institution_aggregate` | `test_network_workbook_counts_and_totals` | pass |
| F-203 | `report_builder`; totals from column 5; `reports/tasks.py` deleted | `test_missing_institution_stays_a_permission_error`, `test_network_workbook_counts_and_totals` | pass |

Full suites: 1,992 Django tests pass, in three parts with separate databases (758 + 432 + 802). `makemigrations --check` finds no missing migration.

Against the old code, 34 of the 36 new tests fail.

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them.

Fixed during the review: the workbook note claimed that names were present even when no name was exported.

## Rulings

- With a GM or HINE filter, every sheet holds only patients with a matching assessment in the date range - one workbook must hold one group.
- The date range still means the registration date on the Patients sheet and the assessment date elsewhere - the page now says so - if wrong, a patient registered earlier is missing from the Patients sheet but present on the others.
- A filter value that cannot be used is refused, not ignored - an ignored filter exports other patients.
- The GM quality figure now counts recorded management plans - the old one tested two fields that are never empty.
- A fourth font, Noto Sans Math, prints signs such as ≥ and → - Noto Sans does not have them.
- A word that mixes two scripts gets a space between the parts - ReportLab joins letters with one font per word.
- The status poll does not keep a session signed in, like the other polls.
- Tests that relied on the old rules were changed: the ownership tests with cache keys were removed, a pending download is now 404 (was 403), and a list of unknown fields is refused.

## Known limits

- NOT VERIFIED on PostgreSQL or Linux. All tests ran on SQLite and Windows.
- A native reader should check a real Sinhala and Tamil PDF.
- With names removed, an empty hospital number still becomes a code such as `ANON_PIN_007`, so it looks recorded.
