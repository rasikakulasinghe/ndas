---
title: "CR-15 Clinical rules"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "7d956ae57fd3a1fa7fcad2355fa2225ad1f85eea"
---

# CR-15 Clinical rules: result

The user answered the 8 decisions on 2026-12-31. The report says each one needs a clinician. This file records the answers; it does not show who approved them.

## Decisions

| ID | Decision |
|---|---|
| F-007 | Keep: the referral message needs an abnormal GMA **and** a HINE that is not normal. An abnormal HINE alone shows no message |
| F-008 | Only delay is abnormal. A child ahead of their age is normal |
| F-009 | Correct the age for a birth before 37 weeks, until 24 months after birth. Use calendar months |
| F-010 | APGAR can be "Not recorded". Old 10/10/10 rows stay and are marked for checking. Gestation has no preselected value and is required |
| F-021 | Before term, show the postmenstrual age. Stop the correction at 24 months |
| F-022 | Reminders in corrected age: writhing GMA before 9 weeks, fidgety GMA at 9 to 20 weeks, HINE from 3 months until 24 months. Each ends when the work is done |
| F-023 | Keep: HINE is normal above 73 at every age. The value is now in one constant |
| F-025 | The system calculates the DA result. The architecture document says so |

## Verification & AC Proof

Tests are in `patients/tests/test_clinical_rules.py`.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-007 | `Patient.isScreeningPositive`, used by `getRC` | `ReferralTest` | pass |
| F-008 | `DevelopmentalAssessment.is_normal` | `DevelopmentalResultTest.test_only_delay_is_abnormal` | pass |
| F-009 | `Patient.age_start_on`, `corrected_months_on`; `Patient.save` recalculates after a change of gestation | `CorrectedAgeTest`, `DevelopmentalResultTest` | pass; browser shows "3 completed months (corrected for prematurity)" |
| F-010 | `PatientForm`, `Patient.apgar_unconfirmed`, migrations 0016 and 0017 | `UnrecordedBirthDataTest` | pass; browser: nothing preselected, mark cleared after a correction |
| F-021 | `Patient.getCorrectedAge` | `CorrectedAgeTest` | pass; browser shows "Before term: 32 + 0 weeks postmenstrual age" |
| F-022 | `Patient.getRC` | `ReminderTest` | pass |
| F-023 | `HINEAssessment.NORMAL_ABOVE` | `HineCutOffTest` | pass |
| F-025 | `backend.md`, clinical thresholds | `StoredResultsMigrationTest` | pass |
| Migration | 0016, 0017 on a copy of the local database, forward, back and forward | Counts before and after | 20 of 27 patients marked; 7 of 7 DA results changed from Abnormal to Normal (a 2-day-old baby at 12-14 months); none stale |

All 2,100 Django tests and 28 script tests pass (2 skipped, Linux only). `makemigrations --check` finds nothing. The first full run had 2 failures. One report fixture relied on the old automatic APGAR of 10 and was corrected. `test_thirty_first_preview_view_is_rejected` (`backup`) failed once and passed in two reruns; a rate limit counted per clock minute can cause this when the test runs across a minute boundary. After the correction, the `reports` lane and the affected `backup` lane were run again in full.

The `venv` of the project held only `pip`. It was filled from `requirements-dev.txt`.

## Review

Level `low`, inline by the builder. The workflow default is `medium`, which uses separate reviewer agents; none were started because the user did not ask for them. No defect found.

## Rulings

- An abnormal GMA with no HINE still shows the referral message - this is the old behaviour and F-007 was "keep" - if wrong, babies without a HINE are referred too early.
- A video recorded inside the fidgety window ends that reminder, also when it is scored later - the recording shows the movements - if wrong, a late scoring hides a reminder.
- Before term, the age for DA scoring is 0 months - a negative age has no meaning - none.
- The age filter and "Age of Assessment" stay chronological - the DA page shows the age used for the result on its own line - if wrong, lists need a second age.

## After deployment

- Run `migrate`. Then make a new backup: a restore accepts only archives of the same database version.
- Developmental results, filters and dashboard counts can change for existing records.
- PostgreSQL: `NOT VERIFIED`. The migrations and the age filter ran on SQLite only.
