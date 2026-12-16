# Deferred work

- source_plan: `_bmad-output/plan-remaining-review-findings.md`
  summary: EDGE-10 -- decide whether admin_required should admit plain is_staff users or only ADMIN/SUPERADMIN/superuser
  evidence: User chose on 2026-12-11 to keep staff access to admin user pages for now; unchanged.
- source_plan: `_bmad-output/plan-t13-institution-access.md`
  summary: EDGE-14 -- Convert direct `getattr(request, 'institution', None)` reads in views to `get_scoped_institution`
  evidence: About 45 sites; the helper raises PermissionDenied for users with an institution when MULTI_INSTITUTION_ENABLED=False, so Phase 1 needs handling first.
- source_plan: `_bmad-output/plan-remaining-review-findings.md`
  summary: ADV-33 -- Build the Excel exports (`reports/views.py`, `institution/views.py` superadmin reports) outside the request using the detached-command pattern from `backup`
  evidence: Only the echoed error text was fixed; exports still run in the request thread and can hit the worker timeout.
- source_plan: `_bmad-output/plan-remaining-review-findings.md`
  summary: ADV-23 -- Run video metadata extraction in a background command instead of synchronously in `Video.save()`
  evidence: The moviepy 2.x import and the new-upload path (EDGE-46) are fixed, but ffprobe/moviepy still run in the request (up to 30 s).
- source_plan: `_bmad-output/plan-remaining-review-findings.md`
  summary: ADV-32 -- Purge generated report files under `PRIVATE_REPORTS_ROOT` periodically (or stream PDFs from memory)
  evidence: Files are private now, but nothing deletes them; `reports/tasks.py` has an unused Celery cleanup.
- source_plan: `_bmad-output/plan-remaining-review-findings.md`
  summary: ADV-50 -- Stop `patient_view` loading every relation and the timeline re-querying them (`patients/views.py`, `patients/timeline_utils.py`)
  evidence: Cards are sliced to 5 but the lists are still fully materialised and `get_patient_timeline_events` queries the same 7 relations again.
- source_plan: `_bmad-output/plan-remaining-review-findings.md`
  summary: ADV-48 -- Paginate the problem analysis page and load its patient list via AJAX
  evidence: Filter values are validated now; results are still unpaginated.
- source_plan: `_bmad-output/plan-remaining-review-findings.md`
  summary: EDGE-50 -- Stop the stale-job sweep failing a slow but live restore (heartbeat or re-check under `select_for_update`), and never revert an upload with committed patients
  evidence: `sweep_stale_jobs.py` judges staleness by `updated_at` only; a restore with a long silent final stage is marked failed, its lock freed, and a retry can re-import duplicates.
