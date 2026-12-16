---
title: 'Close all remaining CODE_REVIEW_FINDINGS and deferred-work items'
type: bugfix
ticket: ''
created: '2026-12-16'
status: done
baseline_revision: 'bbbe8d651e4f1ac4e82e7b668964e0dfeb13edaf'
route: full
route_source: auto
risk: high
review: ''
review_source: ''
lenses_ran: []
review_loop_iteration: 0
context: ['CODE_REVIEW_FINDINGS.md', '_bmad-output/deferred-work.md', 'AGENTS.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** After the T1-T26 work, about 50 review findings and deferred follow-ups are still open (verified against the code on 2026-12-16): settings hardening, video pipeline bugs, report/PDF edge cases, backup job races, search/form bugs and several test gaps.

**Approach:** User chose "keep all goals": one plan, built in ordered groups (A-H below), one commit per group, running the narrowest test module per group. Already-fixed items are not touched.

## Boundaries & Constraints

**Always:** Use `venv/Scripts/python.exe`; one `manage.py test --noinput` at a time; delete `test_db.sqlite3*` first. Keep middleware order. Set `added_by`/`last_edit_by` in any new create view. Update CODE_REVIEW_FINDINGS.md (strike fixed headings) and remove done entries from deferred-work.md.

**Never:** Change EDGE-10 (staff may keep admin user pages, user decision). Do not reorder security middleware. Do not touch `.bmad-loop/`. ADV-33's out-of-request export build is deferred again if it needs new infrastructure beyond the `backup` detached-command pattern. Do not commit `.env`, `db.sqlite3`.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| EDGE-01 | Bad `days` | POST days=abc / -5 / 99999 | Clamped to 1..365, default 30 | No 500 |
| ADV-24 | HINE score 73 | score == 73 | One consistent normal/abnormal classification everywhere | n/a |
| EDGE-35 | Bad APGAR timepoint | not in 1,5,10 | Filter ignored | No FieldError |
| EDGE-37 | Date range | start > end | Form error, no report | Message shown |
| EDGE-44 | Unknown PtStatus | unhandled member | Empty queryset | No AttributeError |
| ADV-29 | Sheet name | institution name with `[]:*?/\` or duplicate | Sanitized, unique, <=31 chars | No ValueError |

</frozen-after-approval>

## Code Map

- `ndas/settings.py` -- ADV-07/08/09/12/13, ADV-45 (cache, session engine, cookies, upload memory, ratelimit middleware)
- `users/views.py`, `users/forms.py` -- ADV-14, EDGE-01, EDGE-03, ADV-15 (admin_user_delete)
- `patients/views.py`, `patients/models.py`, `ndas/custom_codes/custom_methods.py` -- ADV-15, 24, 37, 50, EDGE-24/26/27/44, getCurrentAge
- `video/views.py`, `video/admin.py`, `video/models.py`, templates `video/*`, `patients/partials/patient_view.html` -- ADV-21/22/23, EDGE-46/47
- `reports/utils/excel_generator.py`, `pdf_generator.py`, `reports/views.py`, `problemlist/views.py` -- ADV-29/32/48, EDGE-32/35/36/37/39/40
- `backup/job_lock.py`, `sweep_stale_jobs.py`, `restore_apply.py` -- EDGE-48/49/50, restore preflight
- `institution/forms.py`, `ndas/views.py`, `static/js/delete-confirmation.js`, templates/users/*.html -- EDGE-53, ADV-55/56, base.html
- `.gitignore`, `env files/.env.production.postgresql.example`, `ndas/settings.py` LOGGING -- small deferred items

## Tasks & Acceptance

**Execution:**
- [ ] A. Settings/config: ADV-07, 08, 09, 12, 13, 14, 45; root logger; `.gitignore` rotated logs; Nginx sample; `::ffff:` unwrap
- [ ] B. Users: EDGE-01, EDGE-03, ADV-15 rate limits and bookmark_add guard, ADV-56, ADV-55, broken `base.html` templates
- [ ] C. Video: ADV-21, 22, 23, EDGE-46, EDGE-47
- [ ] D. Patients/clinical: ADV-24, 37, 50, EDGE-24, 26, 27, 44, getCurrentAge/getCorrectedAge local dates
- [ ] E. Reports: ADV-29, 32 purge, 48/EDGE-32, EDGE-35, 36, 37, 39, 40, PDF wrap, EDGE-53
- [ ] F. Backup: EDGE-48, 49, 50, restore preflight per institution
- [ ] G. Referral/attachments: HTMX closed message, notification savepoint, re-scan on replace, superseded file cleanup, patient-edit-after-move overwrite, repair command for moved patients
- [ ] H. Tests: GAP-03, 05, 08, 10, 12, baseline failing tests, temp MEDIA_ROOT, redirect-target assertions; tests for each fix above

**Acceptance Criteria:**
- WHEN each group is finished, its narrowest test module shall pass with `--noinput`.
- WHEN the work completes, CODE_REVIEW_FINDINGS.md headings of fixed items shall be struck and deferred-work.md entries removed.

## Implementation Notes

Chosen defaults from the findings' own fixes: ADV-14 caps "remember me" at `SESSION_COOKIE_AGE`; ADV-45 makes `SubscriptionCheckMiddleware` a no-op when multi-institution is on.

Outcome (2026-12-16): groups A-H built and committed. Deferred again (see deferred-work.md): ADV-23 background extraction, ADV-32 purge, ADV-33 async exports, ADV-48 pagination, ADV-50, EDGE-14, EDGE-50, PDF long-text wrap. ADV-24 decision: a HINE score of exactly 73 is classed abnormal (normal is > 73, matching `HINEAssessment.is_normal`). EDGE-53 needed no change: the logo is an ImageField, so Django verifies the content. Tests that expected 403 for rate limits now expect 429 (RatelimitMiddleware installed); restore tests that used another institution as a same-identifier collider now use the same institution (identifiers are per institution since T12).

## Plan Change Log

## Review Triage Log

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test <app> --noinput` -- per group: users, video, patients, reports, problemlist, backup (slow), referral, institution, ndas
- `venv/Scripts/python.exe manage.py check` -- no issues
