---
title: "CR-04 Assessment pages and records"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "f18c9ae61104caced454fab04ff2abbd8c50de4e"
---

# CR-04 Assessment pages and records: result

All 15 findings are fixed; F-045 and the HINE part of F-105 were fixed before this story. Migration `patients.0014` is new: run `manage.py migrate`, then take a new in-app backup, because archives made before a migration cannot be restored after it. It clears the stored result of developmental assessments with missing or half-filled age ranges, which were stored as normal.

## Verification & AC Proof

Tests are in `patients/tests/test_assessment_pages.py`. "Browser" is a run in Chrome on a scratch database.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-043 | `DevelopmentalAssessment.is_normal`, form `clean`, migration 0014 | `DevelopmentalResultTest`; browser: the error is shown; migration run forward, back and forward on a scratch database: only the two incomplete records changed | pass |
| F-044 | `GMAssessmentForm.clean`, `contradicts_diagnoses`, `assessment/view.html` | `test_nothing_is_preselected`, `test_normal_conclusion_rejects_abnormal_diagnoses`, `test_edit_rejects_the_conflict`, `test_old_conflicting_record_shows_its_diagnoses`; browser | pass |
| F-046 | `cdic_assessment_edit` | `test_invalid_cdic_edit_keeps_the_text` | pass |
| F-102 | `CDICRecord.clean` | `test_cdic_discharge_without_assessment_date` | pass |
| F-103 | `validate_not_before_birth`, `PatientRecordFormMixin` | `test_dates_before_birth_are_refused_by_every_form`, `test_add_and_edit_pages_refuse_dates_before_birth`, `test_cdic_on_the_day_of_birth_is_allowed` | pass |
| F-104 | `domain_details`, `develop_assemnt/view.html` | `test_social_domain_shows_both_ages` | pass |
| F-105 | HINE: commit `f18c9ae`. The DA pages already printed the age correctly | browser: DA list and page | pass |
| F-106 | `assessment/view.html` | `test_page_shows_the_date_and_the_age`; browser | pass |
| F-107 | list badges, `CDICRecord.filter_by_follow_up` | `test_cdic_badges_and_filters_agree`, `test_bookmark_does_not_hide_the_status`; browser | pass |
| F-108 | `_existing_assessment_response`, `assessment/add.html` | `test_duplicate_is_reported_with_a_link`; browser: saved elsewhere, then saved again | pass |
| F-109 | `src/partials/list_pagination.html` | `test_every_page_of_records_can_be_opened`; browser | pass |
| F-110 | `src/partials/list_search.html`, `_list_controls`, list views | `test_search_and_filters_are_real_controls`, `test_search_on_a_patients_own_list`, `test_da_filters`, `test_gpa_filter_works_on_a_patients_own_list` | pass |
| F-195 | form ids on the HINE, CDIC and DA pages | `test_scripts_select_their_own_form` | pass |
| F-196 | record pages, `form_error.html` includes, `_form_error_text` | `test_blank_fields_are_not_printed_as_none`, `test_pages_show_the_errors` | pass |

Full suites: 1,810 Django tests and 15 script tests pass (2 script tests skipped). The Django tests ran in four parts, each with its own database.

## Review

Level `low`, inline by the builder. No separate reviewer. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them.

Fixed during the work: `scripts/benchmark_dashboard.py` and eight test fixtures relied on the removed "Normal" default and now set a conclusion.

## Rulings

- One complete developmental area is enough for a result - all local records have only gross motor - blank areas are shown as "Not recorded".
- An incomplete record does not replace the last real result - it has no result to compare - the patient page shows it as "Incomplete".
- Only "Normal" and "FMs" agree with a Normal GMA conclusion - every other or new diagnosis counts as abnormal - a new normal finding must be added to `DiagnosisList.NORMAL_ABBREVIATIONS`.
- Old GMA records with a conflict keep their conclusion and show a warning - only a clinician can decide which part is wrong.
- The dead export buttons are removed - Reports already exports to Excel - exporting from a list would be a new feature.

## Known limits

- An old record dated before the birth cannot be edited until its date is corrected.
- NOT VERIFIED on PostgreSQL: only SQLite was used.
