---
title: 'ADV-27: per-institution Excel export must not crash on patient rows'
type: bugfix
ticket: ''
created: '2026-12-12'
status: built
baseline_revision: '1cb616edcd3a182179d970ab384e504a836768a6'
route: oneshot
route_source: auto
risk: low
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `ExcelReportGenerator.per_institution_aggregate()` reads `patient.sex`, which does not exist on `Patient` (the field is `gender`). The superadmin per-institution export therefore raises `AttributeError` for any institution that has a patient (CODE_REVIEW_FINDINGS ADV-27).

**Approach:** Read `patient.gender`, and cover the export with a test that has a patient. The other T8 findings (formula escaping ADV-28/GAP-09, isolation test GAP-10) are separate and stay out of scope.

**Success signal:** the export of an institution with a patient downloads as xlsx, and its Gender column holds the patient's gender.

</frozen-after-approval>

## Implementation Notes

Oneshot: one attribute name in one function, plus tests; no model, migration or template change.

- The new test failed before the fix (the view catches the error and re-renders the form with status 200) and passes after it.
- `reports/tests/test_security.py` exported the empty institution to avoid this crash; it now exports the one with a patient and one record of each assessment type.
- Results: the Verification command ran 34 tests, all OK.

## Review Triage Log

- medium, patch: the new test left a workbook with a patient row in the real `private_reports/` on every run (so did the older view tests in the class). `PerInstitutionExcelTest.setUp` now points `PRIVATE_REPORTS_ROOT` at a temp directory.
- high, defer: `baby_name`, `bht` and `nnc_no` are written unescaped (ADV-28, GAP-09), and fixing the crash makes that path reachable. Real, but outside the frozen scope; added to `deferred-work.md`.

## Verification

- `venv/Scripts/python.exe manage.py test institution.tests.test_superadmin_reports reports.tests.test_security --noinput`
