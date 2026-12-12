---
title: 'T5: Bookmarks belong to their owner'
type: bugfix
ticket: ''
created: '2026-12-12'
status: built
baseline_revision: '1f189f3e5b7bfd6d73ea4f4e3102b721712ec1dd'
route: full
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: [AGENTS.md]
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Bookmark code disagrees on who a bookmark belongs to. Some lookups ignore the user, so colleagues' private notes leak and pages return a 500 when two users bookmark one record; others key on `added_by`, which is never set, so video bookmark state is always empty. Non-staff users cannot delete their own bookmarks. (CODE_REVIEW_FINDINGS T5: ADV-17..20, ADV-53, EDGE-20..23.)

**Approach:** `Bookmark.owner` is the only ownership key. Every bookmark indicator, link and filter shows the requesting user's own bookmark, loaded with one query per page. One shared rule decides which bookmarks a user may list or open. Owners may delete their own bookmark whatever their staff status.

**Success signal:** two clinicians bookmark the same record; each sees only their own bookmark everywhere, no page errors, and each can delete theirs.

## Boundaries & Constraints

**Always:**
- Visibility: own bookmarks always; another user's only if `is_public` and the owner is in the requester's active institution. Decision: a superuser also sees every bookmark in the active institution, private included, as today.
- Edit and delete stay limited to the owner or a superuser; the UI hides those actions from anyone else.
- Deleting still needs the password.
- Decision: the HINE, DA and CDIC detail pages show the user's own bookmark, and their Add buttons use types `HINE`, `DA` and `CDICR`.
- `bookmark_add` sets `owner`, `added_by` and `last_edit_by`.

**Never:**
- No migration or backfill: nothing reads a bookmark's `added_by` after this change.
- No UI to set `is_public`. No change to `for_institution(None)` (T13), delete rate limits (ADV-15), `Video.is_new_file` (ADV-21) or exception echoing (T20).

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| ADV-19 | Two users bookmark one record | A opens the GMA, CDIC, GPA, attachment lists and attachment page | 200; links go to A's bookmark | None |
| ADV-18, EDGE-21 | Only B bookmarked it | A opens the patient, GMA or list page | "Add Bookmark"; B's is not shown | None |
| ADV-17, EDGE-22 | A bookmarks a video through `bookmark_add` | A opens the video page, list and `bookmarked_only=1` | Shown as bookmarked and included | None |
| EDGE-20 | B bookmarked an attachment | A filters attachments by `type=bookmarked` or `bookmarked_only=1` | Not included | None |
| ADV-20 | B has a private and a public bookmark, same institution | A opens the bookmark manager | A's own plus B's public one | None |
| ADV-20 | B's private bookmark id | A requests view or delete | Not disclosed | 404 |
| ADV-20 | B's public bookmark id | A requests delete | Not deleted | 403 |
| ADV-53, EDGE-23 | Non-staff owner, correct password | DELETE own bookmark | Deleted | 200 JSON |
| -- | Superuser, B's private bookmark | Lists, views or deletes it | Allowed | None |
| -- | A bookmarked a HINE, DA or CDIC record | A opens its detail page | "View Bookmark"; without one, Add posts the right type | None |
| -- | User has no institution | Views or deletes own bookmark | Works; others' public ones stay hidden | None |

</frozen-after-approval>

## Code Map

- `patients/models.py` -- `Bookmark` (~2083, `owner` FK). User-blind lookups: `Patient.isBookmarked` (~595); `is_bookmarked`/`isBookmarked` on GMA (~980, 1081), CDIC (~1270, 1324), GPA (~1542), Attachment (~1975, 1989), HINE (~2650), DA (~2923, 2958). `with_status_annotations(user)` (~62, 150) builds `_is_bookmarked` on `added_by`.
- `ndas/custom_codes/custom_methods.py` -- `institution_scope()` (44; already allows `owner__institution`); `getPatientList(user=None)` (608), whose `user` no caller passes.
- `ndas/custom_codes/delete_helpers.py` -- `has_delete_permission` Bookmark branch (~50) and its docstring.
- `patients/views.py` -- `patient_manager` 201, patient view ~394, `assessment_view` ~987, `assessment_view_by_fileid` ~1025, assessment managers 1242/1292, `bookmark_manager` 1340, `bookmark_add` ~1476, `bookmark_view` 1563, `bookmark_delete` 1593, attachment managers 1792/1912 (two filters each), `attachment_view` 2125, CDIC managers 2455/2560, HINE 2883/2971, DA 3268/3386, GPA 3711/3770 (annotation loop; its template shows no bookmark).
- Detail views `cdic_assessment_view` 2441, `hine_assessment_view` 2871, `da_assessment_view` 3256 -- pass no `bookmark`; `develop_assemnt/view.html:176` posts type `HINE`, `cdic_record/view.html:110` posts `Assessment`.
- `video/views.py` -- `video_view` ~126, `video_manager` ~319, `video_manager_new_only`, `video_manager_by_patient`.
- `video/models.py` -- `with_bookmark_status` (33, 68) and `get_bookmark_for_user` (376) key on `added_by` and have no callers.
- Templates reading bookmark state: `assessment/`, `attachment/`, `cdic_record/`, `develop_assemnt/`, `hine/`, `patients/`, `video/` `manager.html`; `attachment/view.html`; `patients/partials/patient_view.html:745`. `patients/manager.html` reads `is_bookmarked_ann` and `video/manager.html` reads `is_bookmarked`/`get_bookmark`; none of these exist.
- `templates/bookmark/manager.html` (edit/delete ~437-444, modals ~566), `templates/bookmark/view.html` (~176, 200).
- Tests to extend: `patients/tests/test_bookmark_security.py`, `ndas/tests/test_delete_helpers.py`. Reuse `STATIC_OVERRIDE`.

## Tasks & Acceptance

**Execution:**
- [x] `patients/models.py` -- add to `Bookmark` a lookup for one object's bookmark by owner and a helper that sets `user_bookmark` (a `Bookmark` or `None`) on a page of objects in one query; delete every user-blind property and the `_is_bookmarked` annotation with its `user` parameter.
- [x] `ndas/custom_codes/custom_methods.py` -- drop `getPatientList`'s unused `user` parameter; add the shared visibility queryset beside `institution_scope`.
- [x] `ndas/custom_codes/delete_helpers.py` -- Bookmark branch grants on ownership alone; update the docstring.
- [x] `patients/views.py` -- owner-filter the lookups and attachment filters; set tracking fields in `bookmark_add`; use the visibility queryset in `bookmark_manager`, `bookmark_view` and `bookmark_delete`, replacing their no-institution 403 guards; attach `user_bookmark` in every view rendering a template listed above; pass `bookmark` in the three detail views; drop the GPA loops.
- [x] `video/views.py`, `video/models.py` -- key on `owner`; attach `user_bookmark` in all three managers; delete the uncalled helpers and the comments naming them.
- [x] Templates -- read `user_bookmark`; fix the DA and CDIC Add types; hide Edit/Delete and their modals unless the viewer is the owner or a superuser.
- [x] `patients/tests/test_bookmark_security.py`, `ndas/tests/test_delete_helpers.py` -- cover every matrix row through the views.
- [x] `CODE_REVIEW_FINDINGS.md` -- strike the nine T5 headings, following the T3/T6 format.

**Acceptance Criteria:**
- WHEN a listed page renders, the system shall load bookmark state with one query whatever the row count.
- The system shall contain no bookmark lookup that omits the user, except the visibility rule and aggregate counts.
- WHEN a superuser deletes another user's bookmark, the system shall allow it as before.

## Implementation Notes

- 2026-12-12, user decision at planning: write the code in the main session; use subagents for review only.
- Six existing superuser tests in `test_bookmark_security.py` failed before this change because `MULTI_INSTITUTION_ENABLED` defaults to on; that module's `STATIC_OVERRIDE` now pins it off.
- Removed four uncalled `Bookmark` class methods whose lookups could omit the user.

## Plan Change Log

## Review Triage Log

| # | Finding | Verdict | Route | Evidence |
|---|---------|---------|-------|----------|
| 1 | Single-match patient search renders the patient page without `bookmark`, so it always offers "Add Bookmark" | medium | patch | All five `patients/view.html` renders in `search_results` omitted it. Older than this change, but the intent covers every indicator; fixed and tested. |
| 2 | `bookmark_manager_user` gives 403 for the user's own list when multi-institution mode is off | medium | patch | Caused by this change: `visible_bookmarks()` was applied to an owner-only page. Own list now uses `get_by_user`; tested. |
| 3 | `bookmark_edit` looks up by id and answers 403, so ids can be probed | low | reject | Real, but the owner check runs before any content is used, and existing tests assert the 403. Matrix row ADV-20 names only view and delete. |

## Design Notes

A property cannot know the requester, so the properties go rather than gain a workaround. Views attach the state:

```python
Bookmark.attach_for_user(page_obj, "GMA", request.user)
# template: {% if Assessment.user_bookmark %} ... {% url 'bookmark-view' Assessment.user_bookmark.id %}
```

Visibility needs care with empty scopes: `institution_scope()` returns `{}` with no institution, and `Q(owner=u) | Q()` collapses to `Q(owner=u)`. For a non-superuser with no scope, return own bookmarks only.

## Verification

**Commands:**
- `rm -f test_db.sqlite3*; venv/Scripts/python.exe manage.py test patients.tests.test_bookmark_security ndas.tests.test_delete_helpers --noinput` -- expected: all pass.
- `venv/Scripts/python.exe manage.py test patients video ndas --noinput` -- expected: no new failures versus baseline.
- `grep -rnE "is_?bookmarked\b|get_bookmark\b|is_bookmarked_ann|user_bookmarked" --include=*.py --include=*.html patients video ndas templates` -- expected: no matches.
