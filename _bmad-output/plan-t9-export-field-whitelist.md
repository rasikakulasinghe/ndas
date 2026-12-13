---
title: 'T9: allow only known patient fields in the Excel export'
type: bugfix
ticket: ''
created: '2026-12-13'
status: built
baseline_revision: '9107df35a38e4d7dac7fb9cecd01b7e0564d26a8'
route: oneshot
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `ExcelReportGenerator.add_patients_sheet()` (`reports/utils/excel_generator.py:416-418`) reads any POSTed `patient_fields` name it does not know with `getattr(patient, field, '')`. A crafted name such as `tp_mobile`, `address` or `__str__` exports patient data the anonymizer never touches, and a name that returns a non-cell value (a method, a related object) makes openpyxl raise and aborts the export (CODE_REVIEW_FINDINGS ADV-30, EDGE-34).

**Approach:** Keep only field names that are keys of `get_field_header_map()`, in the order requested, and drop the dynamic `getattr` fallback. When nothing valid remains, export the default (all known) fields, as an empty selection does today.

**Success signal:** an export requesting `['baby_name', 'tp_mobile', '__str__']` with anonymization on has exactly one column, `Baby Name`, holding `PATIENT_<id>`.

</frozen-after-approval>

## Implementation Notes

Oneshot: one method in `reports/utils/excel_generator.py` plus a test in `reports/tests/test_security.py`; no view, template, model or migration change.

- The `else: getattr(...)` fallback is gone; every allow-listed key already had its own branch.
- Names are de-duplicated, and non-string entries are dropped.
- Without the fix both new crafted-input tests error: `__str__` returns a bound method and openpyxl rejects it (the EDGE-34 crash).
- Review surprise: `reports/templates/reports/builder.html` posts `mo_delivery`, but the header-map key is `mode_of_delivery`. Before this change it reached the getattr fallback under a raw header. The generator now aliases `mo_delivery` to `mode_of_delivery`, and a test posts the builder's real field list.
- Results: `reports.tests.test_security` 16 OK.

## Review Triage Log

- Builder's `mo_delivery` column silently dropped by the allow-list -- high, patch: confirmed at `builder.html:369`; added the alias and a test that reads the field names from the template.
- An all-unknown selection widens to all identifier columns -- medium, same root cause as above, fixed by the alias: every value the builder posts is now valid, so only crafted input reaches the fallback, which the frozen Approach requires. Anonymization still applies to it.
- Tests use only crafted names -- medium, same root cause, patched by `test_builder_form_field_names_are_all_exported`.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test reports.tests.test_security --noinput` -- expected: all pass; the new test fails without the fix.
