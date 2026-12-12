---
title: 'ADV-28: escape formulas in the institution Excel exports'
type: bugfix
ticket: ''
created: '2026-12-12'
status: built
baseline_revision: '1e4790b11c87e3dfb521553acef6fe1e70b97e33'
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

**Problem:** `per_institution_aggregate()` and `cross_institution_aggregate()` in `reports/utils/excel_generator.py` write user-controlled text (patient name, BHT, NNC, institution name and slug) straight into cells. A value starting with `=`, `+`, `-`, `@`, tab or CR is a live formula for the superadmin who opens the file (CODE_REVIEW_FINDINGS ADV-28, GAP-09), against a CLAUDE.md rule.

**Approach:** Pass that text through the existing escaping helpers in both exports, and test both. The network export's own `=SUM(...)` totals must stay live. Sheet-name sanitizing and query counts (ADV-29) and the isolation test (GAP-10) are separate and stay out of scope.

**Success signal:** a patient or institution named `=HYPERLINK(...)` appears in the exported workbooks as text starting with `'=`.

</frozen-after-approval>

## Implementation Notes

Oneshot: two functions in one file, reusing existing helpers, plus tests; no model, migration or template change.

- Data rows now use `ws.append(self.sanitize_row([...]))`, as every other sheet in the file does. The breakdown-sheet title, whose text starts with the institution name, uses `escape_excel_formula()`.
- `Institution: ...` and `Slug: ...` cells start with fixed text, so they cannot become formulas and are unchanged.
- Both new tests failed before the fix and pass after it.

## Review Triage Log

- medium, defer: an institution name containing any of `[]:*?/\` (such as a full `=HYPERLINK("http://...")`) makes openpyxl reject the sheet title, so the network export fails for every institution. Confirmed in openpyxl's `INVALID_TITLE_REGEX`. It predates this change and is ADV-29, outside the frozen scope; no file is produced, so nothing is injected. For such names the success signal holds only for the per-institution export.

## Verification

- `venv/Scripts/python.exe manage.py test institution.tests.test_superadmin_reports reports.tests.test_security --noinput`
