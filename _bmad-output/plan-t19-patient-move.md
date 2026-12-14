---
title: 'T19 -- Patient move: validate the destination and move media with the patient'
type: bugfix
ticket: ''
created: '2026-12-14'
status: built
baseline_revision: 'b9a736352e4902cb906b533092daccf729e34b05'
route: 'full'
route_source: 'auto'
risk: 'high'
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 1
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `superadmin_patient_move` changes only `patient.institution`, so video and attachment files stay under the old institution's slug: the new institution gets 403, the old one can still fetch them, and the new one's backups omit them. It also accepts an inactive or same destination (ADV-03, ADV-43, EDGE-51, EDGE-52).

**Approach:** Accept only an active institution other than the source, and re-home the patient's files to the destination slug as part of the move. Success: after a move, destination users can fetch every file of the patient and source users get 403.

## Boundaries & Constraints

**Always:** A failed move leaves the institution, stored file names and files as they were. An original file is removed only after the database commit, and only if no other record still names it.

**Decided:** A record whose file is missing on disk does not block the move. Only new moves are fixed; no repair command for patients moved earlier (record it in deferred work).

**Never:** Change upload path functions, `_can_access_media`, models or migrations. No background task queue. Do not call `Video.save()` or `Attachment.save()` to rename (they re-validate and re-read metadata).

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| R1 | Move with media | videos and attachments under the source slug | files at `{dest}/videos|attachments/`, records renamed, originals gone | No error expected |
| R2 | Files outside the source slug | names under `pending/` or pre-partition folders | moved to the destination slug too | No error expected |
| R3 | Name collision | destination already holds that file name | new unique name of at most 100 chars; existing file untouched | No error expected |
| R4 | Bad destination | inactive or same institution, at confirm or execute | nothing changes, no log rows | redirect with error |
| R5 | File I/O or DB failure mid-move | second file cannot be placed | nothing changes, new copies removed | error message, logged |
| R6 | File missing on disk | a record names a file that is not there | patient moves, that name unchanged | superadmin warned, logged |
| R7 | Upload during a move | a new video or attachment, or a replacement file, saved with the source slug after the move listed files | that file ends up under the destination slug | a re-home failure is logged; the upload still succeeds |
| R8 | Video edit during a move | edit without a new file, loaded before the move and saved after it | the edit is saved; the stored file name stays the moved one | No error expected |

</frozen-after-approval>

## Code Map

- `institution/views.py:520-640` `superadmin_patient_move` -- `all_institutions` (active, excluding source) exists but only feeds the preview; confirm and execute use unfiltered `get_object_or_404(Institution, pk=...)`. Execute holds `transaction.atomic()` with two `PatientMoveLog` rows.
- `institution/views.py:907-957` `_can_access_media` -- authorizes by the slug in the path; do not change.
- `ndas/custom_codes/validators.py:706-723` -- `{slug}/videos|attachments/{sanitized name}` layout.
- `video/models.py:66` `Video.video_file`, `patients/models.py:1544` `Attachment.attachment` -- the only patient file fields; both `max_length` 100.
- `ndas/settings.py:186` -- local `FileSystemStorage` only.
- `institution/tests/test_patient_move.py` -- existing flow tests with `make_superadmin`, `make_patient`.

## Tasks & Acceptance

**Execution:**
- [x] `institution/media_move.py` -- new: plan the patient's renames, place new copies (hard link, falling back to copy), undo on failure, remove originals after commit -- keeps the view small.
- [x] `institution/views.py` -- resolve the destination from `all_institutions` at confirm and execute; call the helper inside the atomic block, renaming with `QuerySet.update()`.
- [x] `institution/tests/test_patient_move.py` -- cover R1-R6 with a temporary `MEDIA_ROOT`.
- [x] `_bmad-output/deferred-work.md` -- append an entry: repair files of patients moved before this fix.
- [x] `institution/media_move.py` -- add `rehome_if_moved(record)`: in a short transaction, no-op update the patient row (`institution=F('institution')`, waits for a running move), re-read it, and if the record's file is outside its slug, move that one record only. Never raises. Skip a patient with no institution.
- [x] `video/views.py` -- `video_add` and `video_edit` with a new file: call it after save. `video_edit` without a new file: save with `update_fields` of every concrete field except the primary key, `video_file` and `patient`.
- [x] `patients/views.py` -- `attachment_add`, and `attachment_edit` with a new file: call it after save.
- [x] `institution/tests/test_patient_move.py` -- cover R7 and R8 through the views, running the move between the view's read and its save.
- [x] `_bmad-output/deferred-work.md` -- append an entry: a patient edit loaded before a move and saved after it writes the old institution back.

**Acceptance Criteria:**
- WHEN a move succeeds, the system shall serve each moved file to destination users and return 403 to source users.

## Implementation Notes

- `institution/media_move.py` does not use `storage.get_available_name()`: it ignores names held by records whose file is missing, and raises on long names with several dots.
- A new name is checked against both disk and every `Video`/`Attachment` record.
- Beyond the plan: the superadmin is warned if an original cannot be removed after commit.
- `rehome_if_moved` first closes the record's file: `Attachment.save()` leaves it open, and Windows cannot then remove the original.

## Plan Change Log

- 2026-12-14, review loop 1. Finding: concurrent uploads and video edits are not covered. Human chose "Close it now". Added R7, R8 and five tasks. Departs from the workflow: the reviewed code is kept, not reverted, because the change only adds to it. KEEP: `PatientMediaMove` behaviour and all existing tests.

## Review Triage Log
- medium, patch (fixed) -- `institution/media_move.py`: `os.path.isfile()` is False on any `OSError`, so an unreadable file was treated as missing and left under the source slug. Now only a missing or non-regular path counts; other errors fail the move; test added.
- low, rejected -- `institution/media_move.py` rename skips `last_edit_by`/`updated_at`: true, but the move is audited in `PatientMoveLog`, users are unlikely to meet it, and setting them means a new parameter and overwriting the last content editor.
- low, rejected -- `institution/views.py` destination check is outside the transaction: two overlapping executes can log twice or record a stale `from_institution`; needs two concurrent superadmin submits, the stale read predates this change, and the fix adds row locking and a re-check.
- medium, intent_gap (human: close it now) -- concurrent writers: a `video_edit` loaded before the move and saved after it restores the old name of a file the move deleted (`video/views.py:177`, full-row save); an upload in flight lands under the source slug.
- medium, patch -- `patients/forms.py` `clean_attachment`, `validators.py` `validate_attachment_file`: both open the stored file, so an attachment details edit that overlaps a move (the original is deleted), or one whose file is missing, raises `FileNotFoundError` (500, edit lost).
- medium, defer -- files superseded by a replacement are never deleted (`video_edit` has no cleanup; `attachment_edit` captures `old_file` after validation swapped it), so no record names them and the move leaves them under the old slug; pre-existing.
- low, rejected -- SQLite: `Video.save` reads before writing in a deferred transaction, so a save during a move fails at once with "database is locked" instead of waiting; the window is milliseconds with hard links, and fixing it changes the global transaction mode.
- low, rejected -- Django admin saves of videos and attachments are not re-homed; needs a superuser admin save overlapping a superadmin move, and the fix adds hooks to two admin classes.

## Design Notes

A hard link puts a 2 GB video at its new path at once and leaves the original in place until commit, so rollback is just deleting the new link. Where linking fails (different volume, unsupported filesystem), copy.

Writers are checked after saving rather than locked while saving: holding a lock over a 2 GB upload and its metadata read would block every other writer on SQLite. `select_for_update()` is a no-op on SQLite, so the wait uses a no-op `UPDATE`, which also takes the row lock on PostgreSQL.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test institution --noinput` -- expected: all pass except the known `test_admin_cannot_create_admin_type_user` and `test_multi_institution_enabled_is_false_by_default`
- `venv/Scripts/python.exe manage.py test video patients --noinput` -- expected: no new failures
