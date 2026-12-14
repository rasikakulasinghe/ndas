---
title: 'ADV-16: make CSP-blocked scripts and handlers work'
type: bugfix
ticket: ''
created: '2026-12-14'
status: built
baseline_revision: '6e595a4775084d04aad145fe888cc368d36450a9'
route: full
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

**Problem:** `CSP_SCRIPT_SRC` is `'self'` plus nonces, so un-nonced inline scripts, `on*=` handlers and `javascript:` URLs never run. The patient-move button cannot be enabled, and the backup scope toggle, report delete, search dropdowns, error-page buttons and "Clear Search" do nothing.

**Approach:** Nonce the inline scripts and replace handlers and `javascript:` URLs with listeners or the existing `data-action` attributes. Success: every listed control works, and a test fails if a blocked pattern comes back.

## Boundaries & Constraints

**Always:** Keep each control's current behaviour, including the confirm prompt on report delete and the typed-name match on patient move. Use `nonce="{{ request.csp_nonce }}"`.

**Never:** Do not change CSP settings or middleware, add `unsafe-inline`/`unsafe-eval`, redesign pages, or touch view logic or `static/vendor/`.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| R1 | Move confirm | Typed name equals destination | Execute Move enabled | Any other text keeps it disabled |
| R2 | Backup scope | "Selected institutions" chosen, or form re-rendered with it | Institution list shown | Hidden for other scopes |
| R3 | Report delete | Delete clicked, confirm accepted | POST sent, page reloads | Cancel sends nothing; failure alerts |
| R4 | Patient search | Record type, then parameter chosen | Matching dropdown, then text box, shown | Blank type hides all |
| R5 | Error pages | "Go Back" / "Try Again" clicked | History back / reload | No error expected |
| R6 | Clear Search | List search with no matches, button clicked | Input cleared, all rows shown | No error expected |

</frozen-after-approval>

## Code Map

- `templates/institution/superadmin_patient_move.html:206` -- `<script>` without nonce.
- `backup/templates/backup/create.html:77,85,93` `onchange="ndasToggleBackupScope()"`; `:114` script without nonce. Keep the run-on-load call.
- `reports/templates/reports/history.html:102` `onclick="deleteReport(...)"`; `:135` script without nonce. CSRF input comes from `templates/src/base.html:8`.
- `templates/patients/search.html:18,25` `onchange="CRT(this)"`/`"CPPT(this)"`; `:51` script without nonce. This is the template `patients/views.py` renders.
- `templates/src/advance_search.html` -- has blocked handlers, but no view, include or URL renders it.
- `templates/404.html:57`, `templates/500.html:46` -- `javascript:` hrefs. Both extend `basic_plane.html`, which loads `static/js/event-handlers.js`; it already handles `data-action="back"` and `"reload"`.
- `static/js/manager.js:139` -- `onclick=` inside an `innerHTML` string.
- Already nonced, leave alone: `templates/institution/partials/superadmin_overlay.html`.

## Tasks & Acceptance

**Execution:**
- [x] `templates/institution/superadmin_patient_move.html` -- add nonce -- R1
- [x] `backup/templates/backup/create.html` -- nonce; drop `onchange`, bind `change` listeners in the script -- R2
- [x] `reports/templates/reports/history.html` -- nonce; button carries `data-report-id`, bound by listener -- R3
- [x] `templates/patients/search.html` -- nonce; drop `onchange`, bind listeners -- R4
- [x] `templates/404.html`, `templates/500.html` -- `href="#"` with `data-action` -- R5
- [x] `static/js/manager.js` -- create the button, then `addEventListener` -- R6
- [x] `templates/src/advance_search.html` -- delete the unrendered file -- nothing can verify a fix to it
- [x] `patients/tests/test_csp_templates.py` -- new `SimpleTestCase` scanning all project templates and `static/js` for inline `<script>` without `src` or nonce, `on*=` attributes and `javascript:` URLs -- regression guard
- [x] `CODE_REVIEW_FINDINGS.md` -- strike the ADV-16 heading

**Acceptance Criteria:**
- The system shall pass the template scan with no exclusions.
- WHEN each page in R1–R6 is used in a browser, the system shall log no CSP violation in the console.

## Implementation Notes

- R1-R6 have no automated behaviour test: the repo has no JavaScript test harness. `patients/tests/test_csp_templates.py` guards only against the blocked patterns returning. Behaviour was checked by hand in Chrome against a throwaway database.
- R6 is unreachable in the app: no template has `#searchInput` or `#patientsTable`, so `static/js/manager.js` returns before building the panel. It was checked by injecting those elements.

## Plan Change Log

## Review Triage Log

| # | Finding | Verdict | Evidence | Route |
|---|---------|---------|----------|-------|
| 1 | Scanner misses unquoted handlers with spaces around `=` | low | Ran the regex: `onclick = go()` and `onchange =go(this)` do not match | patch (with 2) |
| 2 | Scanner flags CSP-safe code | low | Ran the regex: `const onlyOne = "x"` and `?online=1` match | patch (with 1) |
| 3 | Re-choosing the blank patient parameter leaves the search box shown | low | `CPPT` in `templates/patients/search.html` tests `!= "0"` but the placeholder value is `""`; the new listener makes it reachable | patch |

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test patients.tests.test_csp_templates reports backup.tests.test_views institution.tests.test_patient_move --noinput` -- expected: all pass apart from known baseline failures
- `node --check static/js/manager.js` -- expected: no output

**Manual checks:**
- Run the server and exercise R1–R6 in Chrome with the console open (R5 needs `DEBUG=False`; if not run, say so).
