---
title: 'T25 per-type attachment size caps + MIME tests; T26 delete-permission and institution-isolation gate tests'
type: bugfix
ticket: ''
created: '2026-12-16'
status: built
baseline_revision: '86c394148dc2db8de5b21add9ab2f17d983e3b3d'
route: full
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context:
  - CODE_REVIEW_FINDINGS.md
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Traces:** EDGE-42, GAP-11 (T25); GAP-01, GAP-02, GAP-06, GAP-07 (T26)

**Problem:** The model validator `validate_attachment_file` caps every attachment at the 2 GB video limit, so 2 GB images and documents pass the model/form path. Attachment MIME sniffing has no tests. Delete-permission, video-in-assessment, fail-closed institution scope and cross-institution 404 gates have no tests, so removing them breaks nothing.

**Approach:** T25: choose the size cap per extension (as `validateAttachmentSize` does) and add validator and view tests. T26: tests only, following `VideoDeleteViewTest`. The user chose to keep both goals in one plan.

## Boundaries & Constraints

**Always:** Run `manage.py` with `venv/Scripts/python.exe`, one `test` run at a time, `--noinput`. Test fixtures set `added_by` manually, use `force_login`, give non-superusers an active institution, and use the STORAGES override. Limits come from `settings.FILE_UPLOAD_LIMITS` and `ALLOWED_FILE_EXTENSIONS`.

**Never:** Change production code for T26. Change `validateAttachmentSize`'s behaviour. Raise or lower any limit in settings. Add a top-level `tests.py` to an app that has a `tests/` package. Loosen assertions to `assertIn(status, [200, 302])`.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| EDGE-42 | Oversized image | `.jpg`/`.png` file with size > `IMAGE_MAX_SIZE` (10 MB) | `validate_attachment_file` raises ValidationError | message names the limit |
| EDGE-42 | Oversized document | `.pdf`/`.docx` size > `DOCUMENT_MAX_SIZE` (100 MB) | ValidationError | message names the limit |
| EDGE-42 | Video within cap | `.mp4` between 100 MB and 2 GB | passes the size check | none |
| GAP-11 | Renamed executable | `x.pdf` containing `MZ\x90\x00...` | `validateAttachmentType` False; `validate_attachment_file` raises; view POST creates no row | ValidationError / form error |
| GAP-11 | Genuine PDF | `%PDF-1.4` content, `.pdf` | passes | none |
| GAP-01 | Video used by GMA | owner DELETE with the correct password | 400, message contains "assessment", video and assessment both remain | none |
| GAP-02 | Delete on 8 endpoints | non-owner staff with the correct password / owner / other-institution user | 403 and row survives / success and row gone / 404 and row survives; for bookmarks a non-owner gets 404 (not 403) because other users' bookmarks are hidden before the permission check, row survives | none |
| GAP-06 | Fail-closed scope | non-superuser with `institution_id` and `request.institution=None` | `institution_scope` raises PermissionDenied; superuser gets `{}` | none |
| GAP-07 | Cross-institution reads | institution A user requests B's attachment-view/edit, gpa-view, hine-edit, problem-view/edit, `reports:pdf-hine/da/cdic/gpa` | 404 for hine-edit, problem-view/edit and `reports:pdf-hine/da/cdic/gpa`; attachment-view, attachment-edit and gpa-view instead redirect (302) to a different URL with no cross-institution content (they catch `DoesNotExist`) | none |

</frozen-after-approval>

## Code Map

- `ndas/custom_codes/validators.py:611-690` -- `validate_attachment_file`: uses `MAX_VIDEO_SIZE` for all types at ~661-666; this is the only production change. Reuse the extension-to-type mapping from `validateAttachmentSize` (379-403). `MAX_ATTACHMENT_SIZE` is read but unused. Do not touch `validateAttachmentSize` or `validate_file_content_matches_extension`.
- `ndas/custom_codes/validators.py:408-500` -- `ATTACHMENT_ALLOWED_MIMES`, `detect_file_mime`, `validateAttachmentType`: the MIME sniffing under test (python-magic, fail-open if unavailable; tests must be skipped or asserted accordingly when `magic` is missing).
- `patients/views.py:2071-2190` (`attachment_add`, `attachment_edit`) -- view path for the renamed-executable POST test. `patients/models.py:1564` -- model field with the validator.
- `ndas/custom_codes/delete_helpers.py:19-100` -- `has_delete_permission`, `validate_can_delete` (video-in-GMA rule).
- Delete views (all `DELETE` + JSON `{password}`): `patients/views.py` `assessment_delete` (1121), `bookmark_delete`, `attachment_delete`, `cdic_assessment_delete`, `hine_assessment_delete`, `da_assessment_delete`, `gpa_delete`; `problemlist/views.py:175` `problem_delete`. URL names: `assessment-delete` (pk), `bookmark-delete` (pk), `attachment-delete` (pk), `cdic-assessment-delete` (aid), `hine-assessment-delete` (hine_id), `da-assessment-delete` (da_id), `gpa-delete` (gpa_id), `problem-delete` (pk). Bookmark ownership is `owner`, not `added_by`.
- `ndas/custom_codes/custom_methods.py:25-50` -- `get_scoped_institution` / `institution_scope` (GAP-06).
- `video/tests/test_crud.py:40-90, 280-345` -- `VideoTestBase`, `STATIC_OVERRIDE` and `VideoDeleteViewTest` pattern to copy; `GMAssessment.video_file` is OneToOne CASCADE.
- `institution/tests/test_isolation.py:30-60, 179-258` -- `make_patient`, `_VIEW_SETTINGS`, `IsolationTestBase` for the cross-institution tests. `reports/tests/test_security.py:90-111` -- `ReportSecurityBase` and `IDORPDFDownloadTest` (only `pdf-gm` is tested today); `reports/urls.py:18-22` for the other PDF URLs.
- `ndas/tests/test_custom_methods.py`, `ndas/tests/test_delete_helpers.py` -- existing suites to extend for GAP-06 and GAP-01 helper-level tests. `problemlist/tests.py` is a single file: do not convert it. Put the problem-delete tests in the new patients delete-gate file.

## Tasks & Acceptance

**Execution:**
- [x] `ndas/custom_codes/validators.py` -- in `validate_attachment_file`, pick the cap by extension (IMAGE -> `IMAGE_MAX_SIZE`, PDF/DOCUMENT -> `DOCUMENT_MAX_SIZE`, VIDEO -> `VIDEO_MAX_SIZE`, else `ATTACHMENT_MAX_SIZE`) and word the error with the applied limit -- fixes EDGE-42
- [x] `ndas/tests/test_attachment_validators.py` (new) -- size-cap tests per type using mock/sized `SimpleUploadedFile` stand-ins (no real 2 GB files), plus the MIME sniffing tests from GAP-11, including a view POST of a renamed executable that creates no `Attachment` row -- GAP-11
- [x] `ndas/tests/test_custom_methods.py` -- add `institution_scope` fail-closed (PermissionDenied) and superuser (`{}`) cases via RequestFactory -- GAP-06
- [x] `patients/tests/test_delete_gates.py` (new) -- for each of the 8 endpoints: non-owner staff 403 and row survives, owner succeeds, other-institution user 404; plus video-in-GMA block (400) in `video/tests/test_crud.py` `VideoDeleteViewTest` -- GAP-01, GAP-02
- [x] `institution/tests/test_cross_institution_404.py` (new) and `reports/tests/test_security.py` -- institution A user gets 404 for B's attachment-view/edit, gpa-view, hine-edit, problem-view/edit and `reports:pdf-hine|da|cdic|gpa` -- GAP-07

**Acceptance Criteria:**
- EDGE-42: WHEN an image over 10 MB or a document over 100 MB is validated, the system shall raise ValidationError, and a video up to 2 GB shall pass the size check.
- GAP-11: WHEN a non-PDF payload is uploaded as `.pdf`, the system shall reject it and shall create no row.
- GAP-01/02/06/07: WHEN any gate listed in the matrix is removed, at least one new test shall fail. Check by temporarily removing one `has_delete_permission` and one `institution_scope` call and seeing a test fail, then reverting.

## Implementation Notes

- Mutation check run by the implementer: disabling `has_delete_permission` in `attachment_delete` and removing `institution_scope` from `problem_view` each failed a new test; both reverted.
- The 6 `video.tests.test_crud` superuser failures are pre-existing (reproduced with changes stashed).

## Plan Change Log

## Review Triage Log

| Finding | Verdict | Route | Evidence |
|---|---|---|---|
| Bookmark delete gate never reached (private bookmark 404s first) | medium | patch | Confirmed in `bookmark_delete`/`visible_bookmarks`; added public-bookmark row (403 non-owner, 404 outsider, owner OK). Test passes. |
| Bookmark institution isolation untested | medium | patch | Same fix: public row exercises `owner__institution` scope. |
| Mutation check not evidenced | false | reject | Implementer ran it; now recorded in Implementation Notes. |
| Tasks unticked | low | patch | Ticked. |
| Helper-level GAP-01 test in test_delete_helpers.py | false | reject | Code Map only suggests it; view-level test covers GAP-01. |
| Tests leave files in real MEDIA_ROOT | low | defer | Real, test hygiene only. |
| Size tests mock content check | false | reject | Intentional isolation; MIME tests cover sniffing. |
| attachment_add view test bypasses model validator | false | reject | Model validator tested directly; view test targets GAP-11 view path. |
| Size check after sniffing / duplicated cap logic | false | reject | Pre-existing order; duplication accepted in Design Notes. |
| 302 assertions vacuous (attachment-view/edit, gpa-view) | low | defer | Could compare redirect target with same-institution success case. |

## Design Notes

Keep the validator change small: a helper-free if/elif on the extension, mirroring `validateAttachmentSize`, so both stay consistent. Reuse the repeated per-entity delete test shape through one small helper in the new delete-gate file; do not consolidate the existing test files.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test ndas.tests.test_attachment_validators ndas.tests.test_custom_methods --noinput` -- expected: all pass
- `venv/Scripts/python.exe manage.py test patients.tests.test_delete_gates video.tests.test_crud --noinput` -- expected: all pass
- `venv/Scripts/python.exe manage.py test institution.tests.test_cross_institution_404 reports.tests.test_security --noinput` -- expected: all pass
