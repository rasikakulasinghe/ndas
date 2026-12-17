---
title: 'ADV-48: paginate problem analysis and load its patient list via AJAX'
type: feature
ticket: ''
created: '2026-12-17'
status: done
baseline_revision: '6109573'
route: full
route_source: auto
risk: low
review: none
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `problem_analysis` rendered every matching problem and embedded every patient of the institution in the page, with five count queries.

**Approach:** Paginate the rows (50 a page), compute totals in one aggregate query, and feed the Select2 patient picker from a JSON endpoint.

**Success signal:** the page renders one page of rows, totals still cover the whole filtered set, and the patient list is fetched as the user types.

</frozen-after-approval>

## Implementation Notes

- `problemlist/views.py`: `ANALYSIS_PAGE_SIZE = 50`; totals via one `aggregate()`; new `problem_analysis_patients` (`analysis/patients/`, institution-scoped, searches BHT / baby / mother name, 25 a page, `{results, pagination.more}`); only the currently selected patient is rendered as an option.
- `templates/problemlist/analysis.html`: Previous/Next controls that keep the filters; Select2 `ajax` config (the picker no longer carries the `select2` class so it is not initialised twice).
- Export is unchanged and still exports all matches (it ignores `page`).
- Tests: `ProblemAnalysisPaginationAndPatientsTest` in `problemlist/tests.py`.
- Not browser-tested: the Select2 AJAX behaviour was checked through the endpoint only.

## Verification

- `venv/Scripts/python.exe manage.py test problemlist institution.tests.test_sidebar_access --noinput` -- OK (problemlist: 47 tests)
