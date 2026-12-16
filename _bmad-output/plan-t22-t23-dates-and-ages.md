---
title: 'T22 + T23: local dates, missing dob guard, calendar-based age string'
type: bugfix
ticket: ''
created: '2026-12-16'
status: built
baseline_revision: 'f2fba6ed0a8c62cf5d02d3190db39a86c19619c2'
route: oneshot
route_source: auto
risk: low
review: quick
review_source: pinned
lenses_ran: []
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `Video.age_on_recording`, `age_string_recorded`, `age_string_uploaded` take `.date()` of timezone-aware datetimes (UTC date, not the Asia/Colombo date) and compare with `timezone.now().date()`; `age_on_recording` raises `AttributeError` when `patient.dob_tob` is `None` (`hasattr` is true for a None field). `calculate_age_string` approximates months as 30 days and years as 365, so 360-364 days prints "12 months" and 1 year + 360 days prints "1 year and 12 months".

**Approach:** Convert datetimes to local dates with `timezone.localtime(...).date()` and `timezone.localdate()`, return `None` when `dob_tob` is missing, and compute `calculate_age_string` months/years with `relativedelta` calendar arithmetic, keeping the existing output shapes per `format_type`.

</frozen-after-approval>

## Code Map

- `video/models.py` (`age_on_recording`, `age_string_recorded`, `age_string_uploaded`, `clean`) -- local-date conversion and None guard
- `ndas/custom_codes/custom_methods.py::calculate_age_string` -- replace 30/365 divmod with `relativedelta`
- `ndas/tests/test_custom_methods.py` -- existing home for tests of this function

## Tasks & Acceptance

- [ ] `video/models.py` -- local dates + dob_tob guard
- [ ] `ndas/custom_codes/custom_methods.py` -- calendar-based months/years; never output 12 months
- [ ] `ndas/tests/test_custom_methods.py` -- tests: 360-364 days, 1y+360d, same-day/days/weeks unchanged, leap year

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test ndas.tests.test_custom_methods --noinput` -- expected: pass

## Review Triage Log

- Self-review by inspection (no subagent was launched): no findings. `video.tests.test_crud` has 6 failures/errors, identical before and after this change (already in deferred-work).
