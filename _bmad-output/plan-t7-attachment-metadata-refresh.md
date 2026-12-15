---
title: 'T7: refresh attachment file metadata when the file is replaced'
type: bugfix
ticket: ''
created: '2026-12-15'
status: built
baseline_revision: '95452de0a84ed0d2ca42cd9835cae21201e0219b'
route: oneshot
route_source: auto
risk: low
review: none
review_source: auto
lenses_ran: []
review_loop_iteration: 0
context: ['CODE_REVIEW_FINDINGS.md', 'AGENTS.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Traces:** ADV-36, EDGE-29 (theme T7 in CODE_REVIEW_FINDINGS.md)

**Problem:** `Attachment.save()` re-extracts `file_size`, `original_filename` and `mime_type` only on create or when `update_fields` names the file. `attachment_edit` saves without `update_fields`, so a replaced file keeps the old metadata, and the backup size estimate is wrong.

**Approach:** In `Attachment.save()`, also re-extract the metadata whenever the stored file is an uncommitted new upload (`not self.attachment._committed`). Add model tests: replacing the file refreshes the three fields; an ordinary edit leaves them alone.

**Success signal:** A new test replaces an attachment's file and finds the new size, filename and MIME type.

</frozen-after-approval>

## Implementation Notes

Oneshot: a few lines in one model method plus tests. `_committed` is False on a `FieldFile` that wraps a fresh upload and True once saved or loaded from the database.

Files: `patients/models.py` (`Attachment.save`), `patients/tests/test_models.py` (`AttachmentMetadataRefreshTest`, 2 tests, pass). `LatestAssessmentTiebreakerTest.test_get_latest_gma_assessment_breaks_tie_by_id` fails at the baseline too (video `recorded_on` before birth date) and is unrelated. No review subagent was launched, since none was requested; the diff was self-checked.
