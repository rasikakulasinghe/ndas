---
title: 'T10: escape free text in the PDF reports'
type: bugfix
ticket: ''
created: '2026-12-13'
status: built
baseline_revision: 'd25c2c765b1923d9d61427d9a754fefe92c2a47d'
route: oneshot
route_source: auto
risk: medium
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `reports/utils/pdf_generator.py` interpolates stored free text into ReportLab `Paragraph` markup (ADV-31, EDGE-38). Text such as `a <b>bold` aborts the PDF with a 500, tags silently change the output, and `<img src="...">` makes the server try to open that file.

**Approach:** XML-escape every value from the database before it enters `Paragraph` markup. Success: all six PDF types build with markup characters in those fields, and each `Paragraph` shows the text exactly as stored.

</frozen-after-approval>

## Implementation Notes

- Oneshot: one source file, about ten call sites, plus one test module.
- Only `Paragraph` parses markup. Plain-string `Table` cells and canvas `drawString` calls print literally, so escaping them would put `&lt;` on the page.
- No `html.unescape` first: the values that reach a `Paragraph` (`baby_name`, `bht`, diagnosis `title`, `diagnosis_other`) are stored unencoded. The form regexes for `baby_name` and `bht` reject `&` and `;`.

- Changed `reports/utils/pdf_generator.py` and added `reports/tests/test_pdf_escaping.py`. 45 tests pass; the new test fails for all six generators without the fix.
- Independent review skipped at the user's choice.

## Review Triage Log

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test reports --noinput` -- expected: all pass
- `venv/Scripts/python.exe manage.py test institution.tests.test_pdf_branding institution.tests.test_superadmin_reports --noinput` -- expected: all pass
