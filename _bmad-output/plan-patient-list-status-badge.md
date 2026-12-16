---
title: 'Fix patient list status badge (NEW shown for every patient)'
type: bugfix
ticket: ''
created: '2026-12-16'
status: built
baseline_revision: '5c7ee033bbd5930ceeca1ee2bcc013e7edf1360a'
route: oneshot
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

**Problem:** `templates/patients/manager.html` reads `Patient.has_videos_ann` and `Patient.is_discharged_ann`, which nothing sets, so every patient without a bookmark shows "NEW" and none ever shows DISCHARGED or ACTIVE.

**Approach:** Read the `Patient.isNewPatient` and `Patient.isDischarged` properties instead; they use the `_has_videos` / `_is_discharged` queryset annotations when present. Success signal: a patient with a video shows ACTIVE, one with a discharged CDIC record shows DISCHARGED, one with neither shows NEW.

</frozen-after-approval>

## Implementation Notes

Oneshot: four template lines change and one test is added. Out of scope: the DA list Delete modals (separate deferred entry).

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test patients.tests.test_views.PatientListStatusBadgeTest --noinput` -- expected: pass
