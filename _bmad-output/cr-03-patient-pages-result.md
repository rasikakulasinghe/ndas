---
title: "CR-03 Patient pages, search and lists"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "d37cb0b5cf282f54b94521adf280201a2d2a1d4e"
---

# CR-03 Patient pages, search and lists: result

All 29 findings are fixed, and F-045 from CR-04 with them. Migration `patients.0013` is new: run `manage.py migrate`, then take a new in-app backup, because archives made before a migration cannot be restored after it. The migration changes choices and a default only, not stored data.

## Decision by the user

F-012: add admission date, discharge date and problems to the add and edit pages. All are optional. The patient page and referrals show them.

## Verification & AC Proof

Tests are in `patients/tests/test_patient_pages.py`. They failed on the baseline, or could not run because the code did not exist, except where noted. "Browser" is a run in headless Chrome on a scratch database.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-012 | `patients/forms.py`; `Patient.clean`; `add.html`, `edit.html`, `patient_view.html`; `referral/utils.py`, `thread_panel.html` | `test_admission_discharge_and_problems`; browser: saved and shown again | pass |
| F-036 | `patients/results.html` | `test_name_search_with_two_matches_lists_both` | pass |
| F-037 | `patients/views.py` search branches redirect to the patient page | `test_single_match_opens_the_real_patient_page` | pass |
| F-038 | `patients/manager.html`; `getPatientList` annotations | `test_diagnosis_badge`; browser | pass |
| F-039 | `patient_view.html` | `test_blank_history_is_not_a_normal_finding` | pass |
| F-040 | `patients/models.py` latest-record queries; `patient_view` | `LatestAssessmentTest` | pass |
| F-041 | `Patient.save`, `_validate_birth_date_against_records` | `test_correcting_the_birth_date_recalculates_stored_results`, `test_birth_date_cannot_pass_the_earliest_record` | pass |
| F-042 | `GeneralPaediatricAssessmentForm.__init__` | `test_discharge_authorizer_is_limited_to_own_active_staff` | pass |
| F-045 | `hine/view.html` | `test_hine_filter_and_labels` | pass |
| F-085 | `with_status_annotations`, `isDischarged`, `getPatientList`, dashboard | `test_discharged_follows_the_latest_record_everywhere` | pass |
| F-086 | `patients/manager.html` | `test_active_filter_is_shown_and_can_be_cleared`; browser | pass |
| F-087 | `ndas/custom_codes/validators.py` | `test_single_match_opens_the_real_patient_page` (`NNC/123/2023`) | pass |
| F-088 | `date_range_start` | `test_today_starts_at_local_midnight`, `test_date_filter_on_each_list` (the second guards behaviour that was right) | pass |
| F-089 | `patients/timeline_utils.py` | `test_timeline_age_follows_the_calendar`, `TimelineCdicTest` | pass |
| F-090 | `patients/index.html`; `print` view and route removed | `test_links_work_and_view_all_appears` | pass |
| F-091 | `HINEAssessment.SCORE_BANDS`, `DevelopmentalAssessment.AGE_RANGES` | `test_every_hine_score_is_in_exactly_one_band`, `test_hine_filter_and_labels`, `test_age_filter_uses_real_months` | pass |
| F-092 | `PatientForm.clean_dob_tob` | `test_child_over_ten_stays_editable` | pass |
| F-093 | `is_valid_person_name` | `test_sinhala_and_tamil_names`, `test_person_names` | pass |
| F-094 | `PatientForm.other_indication_ids`; `add.html`, `edit.html`, `patient_view.html` | `test_other_indication_is_found_by_title`, `test_other_indication_details_are_shown`; browser: the box opens and closes with another id | pass |
| F-095 | `Patient.getRC`; `patient_view.html` | `test_recommendations_box_only_when_something_is_due` | pass |
| F-096 | `Patient._diagnosis_list`; `patient_view.html` | `test_developmental_result_is_worded_and_coloured` | pass |
| F-097 | `attachment/manager.html`, `video/manager.html` | `test_patient_lists_show_birth_date_and_bht` (video list; the attachment list has the same edit) | pass |
| F-098 | `_filter_bookmarks` | `test_filters_work_on_both_lists` | pass |
| F-099 | `patients/views.py` log lines | `test_names_do_not_reach_the_log` (patient and GMA deletes; the other deletes have the same edit) | pass |
| F-100 | `custom_methods.py` charts; dashboard card | `test_charts_count_patients_not_records`, `test_monthly_chart_uses_the_registration_date` | pass |
| F-101 | `choice.py`; migration 0013 | `test_gestation_of_44_weeks_and_default_delivery_mode` | pass |
| F-191 | bookmark, HINE and attachment templates; `setFieldMessage` in `event-handlers.js` | `test_creation_date_is_shown`, `test_gpa_can_be_filtered_and_opened`, `test_attachment_filter_offers_every_type`; browser: messages replace and clear | pass |
| F-192 | `help_article` | `test_unpublished_help_article_is_not_found` | pass |
| F-193 | unused statistics and prefetches removed; `attach_diagnosis_lists` | `test_query_count_does_not_grow_with_abnormal_patients` | pass |
| F-194 | `mo_delivery` default; `PhoneNumberField`; first `file_size_display` removed | `test_phone_separators_are_removed_but_letters_refused`, `test_gestation_of_44_weeks_and_default_delivery_mode` | pass |

Full suites: 1,780 Django tests and 15 script tests pass (2 script tests skipped).

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them.

Fixed during the work:

- The dashboard card "Diagnosed Patients" also counted assessments. It now uses the same patient counts as the chart.
- An unknown patient-list filter showed all patients but was passed on as an active filter. It is now "all". One existing test changed for this.
- The single-match search test in `test_bookmark_security.py` now follows the redirect.

## Rulings

- Clinic-number and PHN search accept any text - the form accepts any text too - a typing mistake gives "not found" instead of a format error.
- Developmental age keeps 30-day months - the shown age and stored results use them; calendar months are decision F-009 - ages near a limit can differ by days.
- The birth date is checked against records only when it moves later - patients with old wrong records stay editable - those records stay wrong until corrected.
- The admissions chart now shows registrations by month - admission dates were never collected - it can go back to admissions when enough dates exist.

## Follow-up (2026-12-26)

Two faults found during this work, not in the report, are fixed in a later commit. Baseline: `792497b`. Both tests failed before the fix.

| Fault | Implementation | Executed test | Observed result |
|---|---|---|---|
| The age was blank in the HINE list and on the HINE page: the templates used a name that only the developmental model has | `hine/manager.html`, `hine/view.html` use `assessment_age_in_months` | `test_hine_age_is_shown`; browser | pass |
| The "Normal" filter listed children with a video but no assessment, and left out assessed children without a video | `getPatientList`, `PtStatus.DX_NORMAL` | `test_normal_filter_lists_exactly_the_patients_with_a_normal_badge`, `test_video_alone_is_not_a_normal_diagnosis`; browser | pass |

- Ruling: the filter lists exactly the patients with the NORMAL badge - the list and its filter must agree - children with a normal HINE or DA but no video are now listed too.

Full suites: 1,782 Django tests and 15 script tests pass (2 script tests skipped). Reviewed inline by the builder (`low`).

## Known limits

- Old log files still contain patient names. Remove them by hand if needed.
- NOT VERIFIED on PostgreSQL: only SQLite was used.
