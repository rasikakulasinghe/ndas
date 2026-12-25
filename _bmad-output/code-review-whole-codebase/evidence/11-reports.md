# Wave 11: reports

- **Developmental export always leaves the language and social domains blank**
  - Where: `reports/utils/excel_generator.py:554-559`
  - Trigger: any builder export with Developmental Assessments ticked, where HSL or SEB data was recorded.
  - Outcome: six columns ("Language ...", "Social ...") are empty for every patient, and nothing reports an error. The summary sheet states "Empty cells indicate missing/not applicable data", so researchers read the loss as "not assessed".
  - Evidence: `assessment.language_age_from if hasattr(assessment, 'language_age_from') else ''`. The model (`patients/models.py:2612-2666`) names these fields `hsl_age_from`, `hsl_age_to`, `hsl_details`, `seb_age_from`, `seb_age_to`, `seb_details`. No `language_*` or `social_*` attribute exists.
  - Fix: read the `hsl_*` and `seb_*` fields directly, without `hasattr`. Add a test that asserts the cell values.

- **GM and HINE "Age at Assessment" columns are always empty**
  - Where: `reports/utils/excel_generator.py:483-484, 515-516`
  - Trigger: any export with GM or HINE assessments.
  - Outcome: both age columns are blank on every row of both sheets.
  - Evidence: `getattr(assessment, 'age_at_assessment_weeks', '')`. A search of `patients/models.py` finds no `age_at...` field or property.
  - Fix: compute weeks and days from `date_of_assessment` and `patient.dob_tob` in local time, as the GM PDF does, in one shared helper. Remove the `getattr` defaults.

- **Developmental Assessment PDF omits half of the assessment**
  - Where: `reports/utils/pdf_generator.py:537-572`
  - Trigger: "Download PDF" on any developmental assessment (`reports:pdf-da`).
  - Outcome: the clinical PDF ends after Fine Motor & Vision. Hearing/speech/language, social/emotional/behavioural, assessor, comment and the `is_dx_normal` conclusion are never printed, and nothing says so.
  - Evidence: only `gm_*` and `fmv_*` are read before `doc.build(...)`. The model also has `hsl_*`, `seb_*`, `assessment_done_by`, `comment` and `is_dx_normal`.
  - Related: `if assessment.gm_age_from else 'N/A'` (540, 558) prints a valid range starting at 0 months as N/A, and an unset upper bound as "3-None months".
  - Related: the CDIC and GPA PDFs and the Excel sheets leave out `discharge_plan`. The GPA outputs also leave out `is_discharged` and `discharged_authorized_by`. `builder.html:472` promises "complete field sets".
  - Fix: add the missing sections, and test ages with `is not None`.

- **PDFs print dates and times in UTC, so a birth date can be a day early**
  - Where: `reports/utils/pdf_generator.py:269, 375, 384, 475, 534, 637, 711, 750`; also `reports/utils/excel_generator.py:966`
  - Trigger: `TIME_ZONE` defaults to `Asia/Colombo` (+05:30) with `USE_TZ = True`. An assessment is recorded between 00:00 and 05:29 local time, or at any time of day for the clock value.
  - Outcome: assessment times are 5h30 early. Early-morning values also show the previous date. The GM "Age at Assessment" subtracts UTC dates, so it can be a day off. The per-institution workbook writes DOB as a UTC string such as `... +00:00`, next to a local-time "Created At". The builder workbook is correct because it uses `make_naive`.
  - Evidence: `assessment.date_of_assessment.strftime('%Y-%m-%d %H:%M')` and `assessment.date_of_assessment.date() - patient.dob_tob.date()` on aware ORM datetimes, which Django returns in UTC. Templates convert; `strftime` does not.
  - Fix: apply `timezone.localtime()` through one formatting helper for all DateTimeFields. Use `self.make_naive(patient.dob_tob)` in the aggregate export.

- **Long clinical notes make the assessment PDF fail with a 500**
  - Where: `reports/utils/pdf_generator.py:383-390, 474-481, 541-543, 616-620, 727-734` (the `wrap_cell` tables)
  - Trigger: one free-text field (physical examination, management plan, CDIC assessment and so on) of somewhat over 2,500 characters. These are `TextField`s and their form widgets have no `maxlength`.
  - Outcome: ReportLab cannot split a single table row across pages. `doc.build` raises `LayoutError` and the view does not catch it, so that record's PDF can never be downloaded.
  - Evidence: reproduced with the installed ReportLab 4.4.3 using the same page, margins, style and 252 pt column. 2,500 characters built; 3,000 raised `LayoutError ... tallest row 702`. `PDFWrapCellTest` only calls `cell.wrap()` with 1,000 characters and never builds a page.
  - Fix: pass `splitInRow=1` to these tables, or render long text as Paragraphs outside a table. Add a build test with a note longer than a page.

- **Sinhala and Tamil text cannot be shown in the PDFs**
  - Where: `reports/utils/pdf_generator.py:33`, and every `Helvetica` / sample-stylesheet use
  - Trigger: a baby name or note in Sinhala or Tamil. Notes accept any script, and `patients/forms.py:445` intends names to as well: `# Unicode letters and digits (twins, Sinhala, Tamil)`.
  - Outcome: the built-in Helvetica font has no glyphs for these scripts, so the patient name on a medical document prints as filler boxes.
  - Evidence: `ParagraphStyle('PdfCell', fontName='Helvetica', ...)`. No `registerFont` or `TTFont` call exists in the file.
  - Fix: bundle and register a Unicode TTF covering Latin, Sinhala and Tamil, and use it throughout. Check conjunct shaping by eye, since ReportLab's support for complex scripts is limited.

- **One control character in a note fails the whole Excel export**
  - Where: `reports/utils/excel_generator.py:55-60`, used by every `ws.append`
  - Trigger: any exported text containing a character such as `\x0b` (Word's manual line break, which can arrive by paste). GPA, CDIC and developmental notes have no cleaning step that removes it.
  - Outcome: openpyxl raises `IllegalCharacterError`. The job is marked failed with a generic message, and every export covering that record fails until someone finds it.
  - Evidence: `escape_excel_formula` only checks the first character. `ws.append(['a\x0bb'])` raised `IllegalCharacterError` with the project's openpyxl.
  - Fix: strip `openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE` from strings in `escape_excel_formula`, which also covers the other exports.

- **"Anonymized" exports can be traced back to patients**
  - Where: `reports/utils/excel_generator.py:62-94, 409-448, 550-561, 589-598, 625-633`
  - Trigger: tick "Enable Data Anonymization" and export.
  - Outcome: the file promised for "research ethics compliance" still identifies patients:
    - The pseudonym is the database key (`return f'PATIENT_{patient_id:03d}'`), and the `ID` column holds the same number. Any NDAS user who can open patients can look it up.
    - Exact date and time of birth and created/updated timestamps are unchanged.
    - Free-text notes are copied verbatim and may contain names, phone numbers or BHTs.
    - Staff names and usernames are exported (`assessment_done_by`, `discharged_by`, `healthcare_provider`, `added_by.username`).
  - Also: blank identifiers become values such as `ANON_NNC_NO_007`, so missing data looks present.
  - Test gap: `ExcelPatientFieldAllowListTest` and `ndas/tests/test_remaining_findings.py:145` check identifier cells only. No test looks at notes, DOB, `ID` or staff columns.
  - Fix: use a random per-export pseudonym, drop record IDs and staff names, replace DOB with age or month, and omit or explicitly warn about free text. Keep blank identifiers blank.

- **Anonymization and field choices fail towards identifiable data**
  - Where: `reports/views.py:67-80, 86-94, 193-198`; `reports/templates/reports/builder.html:275`; `reports/utils/excel_generator.py:391-393`
  - Trigger 1: tick anonymize, enter a start date after the end date, submit. The error page is rendered with only `error`, `start_date` and `end_date`, and the checkbox has no `checked` logic. Correcting the date and resubmitting produces an identifiable export. All other filters are lost too.
  - Trigger 2: click "None" for patient fields and leave Patient Demographics ticked. `if not patient_fields:` then selects every field, including names and all identifiers.
  - Also: `disk_no` has no checkbox, and the form always posts an explicit list, so Disk No cannot be exported from the UI.
  - Fix: re-render with the submitted values, above all `anonymize_data`. Reject an empty or wholly unknown field list with a message. Add the `disk_no` checkbox.

- **Clinical filters are not applied to all sheets, although the page says they are**
  - Where: `reports/utils/excel_generator.py:154-229`; `reports/templates/reports/builder.html:257-263`; `reports/views.py:117`
  - Trigger: filter by APGAR 0-3 or "Resuscitated" with assessment sheets ticked.
  - Outcome: only the Patients sheet is filtered. GM, HINE, developmental, CDIC and GPA sheets still contain everyone, so the workbook mixes two cohorts. GM diagnosis and HINE score filters likewise narrow only their own sheet.
  - Evidence: the non-patient branches build `patient_filters` from `pog_min`, `pog_max` and `gender` only. The page says "All filters are applied together (AND logic)" and "Filters apply to patient records and their assessments".
  - Also: "Date range filters are always applied to record creation dates" is false for assessments, which use the assessment date (lines 834, 852, 870, 888, 906). An APGAR range without a timepoint is dropped by the server with no error.
  - Fix: build one filtered patient queryset and apply it to every sheet with `patient__in`. Correct the help text, and reject an APGAR range without a timepoint.

- **Summary quality metrics describe a different dataset from the workbook**
  - Where: `reports/utils/excel_generator.py:240-323, 795`
  - Trigger: an export with a date range or any advanced filter.
  - Outcome: "GM Assessment Data Quality" counts every GM assessment of the institution regardless of the dates. The patient metrics ignore gestation, gender, APGAR and resuscitation filters. The GM figure is also always 100%, because both tested fields are non-nullable.
  - Evidence: `GMAssessment.objects.filter(patient__in=_pts).count()` uses neither `start_datetime` nor filters, and the method receives no filters. `date_of_assessment` and `diagnosis_conclusion` (default `"NORMAL"`) have no `null=True`.
  - Fix: calculate the metrics from the exported querysets, and test fields that can actually be blank.

- **The status page stops working after 15 minutes of polling**
  - Where: `reports/views.py:389`; `reports/templates/reports/export_status.html:42-51`
  - Trigger: an export that runs longer than 15 minutes with the page open, or about 7 minutes with two tabs.
  - Outcome: polling every 3 seconds is 1,200 requests an hour against a limit of 300. Later polls get 429, which `.catch(function () {})` ignores, so the spinner runs forever even once the file is ready. Reloading also gives 429 until the window resets. Jobs may run 60 minutes before they count as stale.
  - Evidence: `@ratelimit(key='user', rate='300/h')` and `setInterval(poll, 3000)`.
  - Fix: raise the limit above the polling rate or poll with back-off, and show a message on 429 and other failed polls.

- **Export download is refused at random when more than one worker runs without Redis**
  - Where: `reports/views.py:397, 419-421`; cache fallback in `ndas/settings.py:493-504`
  - Trigger: no `REDIS_URL` (no Redis client is pinned) and at least two worker processes. The poll that sees `done` reaches worker A and the download reaches worker B.
  - Outcome: 403 "You are not authorized to download this report" for the rightful owner.
  - Evidence: `cache.set(_owner_cache_key(...))` writes to a per-process `LocMemCache`. `DEPLOYMENT.md:489-490` lists this as a known limit. `_owned_job()` has already matched user and session against the job file on disk, so the cache key adds no protection for these jobs.
  - Fix: rely on `_owned_job()` for job downloads and drop the cache check there, then update the matching rule in AGENTS.md and the architecture spine (AD on private files). Otherwise use a shared cache.

- **Report History is always empty, and its download and delete views are unreachable**
  - Where: `reports/views.py:212-355`; `reports/templates/reports/history.html`; link at `builder.html:484`
  - Trigger: generate a report, then open "View History".
  - Outcome: always "No Reports Found". A user who leaves the status page has no link back to the export, and cannot delete a patient-data file early.
  - Evidence: history looks up `report_owner_{filename}_{session}`, but the only production `cache.set` of such a key (line 397) uses the job ID. Builder files are named `report_<uuid4>.xlsx`, unrelated to the job ID.
  - Test gap: `ReportOwnershipTest` sets the filename keys by hand, so it passes on a flow production no longer has.
  - Fix: list the user's jobs from `private_reports/jobs/` for this session, with download and delete by job ID. Remove the filename-based views and rewrite those tests around `create_job`.

- **"Generate Report" on a patient page opens the all-patients export**
  - Where: `templates/patients/partials/patient_identification_details.html:10`; `reports/views.py:200-209`; `reports/utils/pdf_generator.py:207`
  - Trigger: click the button (PDF icon) on a patient's page.
  - Outcome: the link passes `?patient=<id>`, which `report_builder` never reads. Submitting exports every patient in the institution for the date range. The builder text says "For individual patient PDFs, use the patient view page", so each page sends the user to the other. `PatientPDFGenerator` has no production caller apart from the dead `reports/tasks.py`.
  - Fix: add an institution-scoped patient PDF view using `PatientPDFGenerator` and point the button at it, or remove the button and the text.

- **The VPS deployment guide never schedules the report purge**
  - Where: `DEPLOYMENT.md:763-782`; `reports/management/commands/purge_report_files.py`
  - Trigger: deploy using Option 2 (VPS).
  - Outcome: patient exports, assessment PDFs and job files stay in `private_reports/` indefinitely, although `history.html:22` promises automatic deletion after 24 hours. Every assessment PDF request writes a new file.
  - Evidence: `purge_report_files` appears only in the cPanel cron section (line 397). The VPS crontab schedules `clearsessions` but not the purge. The command's own docstring says "nothing else removes them".
  - Fix: add the hourly purge to the VPS crontab. Consider building assessment PDFs in memory so that no file is left behind.

- **Live session keys are written to disk in job files**
  - Where: `reports/utils/export_jobs.py:71-73`; callers `reports/views.py:178`, `institution/views.py:430`
  - Trigger: any export.
  - Outcome: the session key is the value of the login cookie. Someone who can read `private_reports/jobs/` (shared host, file backup) can take over the session while it is live, including a super admin's.
  - Evidence: `'session_key': session_key` is dumped as plain JSON and kept until the purge.
  - Fix: store a keyed hash such as `salted_hmac('export-job', session_key).hexdigest()` and compare with `constant_time_compare`.

- **The builder hides an institution-context denial as a generic error**
  - Where: `reports/views.py:174-198`
  - Trigger: `get_scoped_institution()` raises `PermissionDenied` because the middleware did not set the institution.
  - Outcome: a 200 page saying "Error generating report" instead of a 403. No data leaks, but the misconfiguration signal is lost. AGENTS.md says of this exception: "never swallow it".
  - Evidence: `institution = get_scoped_institution(request)` sits inside `try: ... except Exception as e:`.
  - Fix: resolve the institution before the `try`, or re-raise `PermissionDenied`.

- **The network export query multiplies seven joins**
  - Where: `reports/utils/excel_generator.py:1042-1050`
  - Trigger: a super admin runs the cross-institution export on an institution with many patients, users and repeat assessments.
  - Outcome: users, patients and five assessment tables are joined in one query. Rows per institution are users multiplied by the sum over patients of the product of their assessment counts. With 20 users and 1,000 patients having three of each type, that is about 4.9 million rows to deduplicate. `distinct=True` keeps the numbers right but not the cost.
  - Evidence: seven `Count(..., distinct=True)` calls across separate to-many relations in one `annotate`.
  - Fix: use one grouped count query per model, or `Subquery` counts.

- **The network total row sums "Is Active"**
  - Where: `reports/utils/excel_generator.py:1072-1076`
  - Trigger: any cross-institution export.
  - Outcome: the total under "Is Active" is a meaningless `=SUM(D2:Dn)` of TRUE/FALSE cells, which Excel shows as 0, as if no institution were active.
  - Evidence: `for col_idx in range(4, 12)`, and column 4 is `'Is Active'`. The first count column is 5.
  - Fix: start the range at 5.

- **Report settings in the admin have no effect, and admin edits are not attributed**
  - Where: `reports/migrations/0002_populate_defaults.py:22-46`; `reports/admin.py:6-49`
  - Trigger 1: an admin changes `temp_file_retention_hours`, `async_threshold_records` or `max_async_wait_minutes`.
  - Outcome 1: nothing changes. `purge_report_files` reads `settings.REPORT_FILE_RETENTION_HOURS`, and the only reader of the retention row is the dead Celery task. Only `pdf_page_size` is used.
  - Trigger 2: create or edit a template or setting in the admin.
  - Outcome 2: `added_by` and `last_edit_by` are read-only and never set, because neither admin class defines `save_model`. This breaks the project's audit rule.
  - Fix: have the purge read the setting or delete the unused rows with a migration, and set both user fields in `save_model`.

- **`reports/tasks.py` is dead code that would export every institution if revived**
  - Where: `reports/tasks.py:12, 99-134`
  - Trigger: someone installs Celery and wires up the existing tasks. The file cannot be imported today because `celery` is not installed.
  - Outcome: `generate_excel_report_task` calls `generator.generate(...)` without `institution`, which means all institutions. It also returns raw exception text.
  - Evidence: AGENTS.md and `backend.md:101` already record the file as dead.
  - Fix: delete the file. `run_report_export` and `purge_report_files` replace it.

- **Tests that cannot catch the failures they describe**
  - Where: `reports/tests/test_security.py:100-111, 217-244, 335-394`
  - `test_superuser_can_access_any_institution_gm_pdf` forces the generator to raise and asserts only "not 404". A 302 or 403 before the generator would also pass. Assert that the mock was called.
  - `ExcelExportInstitutionScopingTest` checks record counts only and never opens the workbook. The permanently blank language, social and age columns therefore pass unnoticed.
  - `test_report_history_excludes_other_users_reports` does not override `PRIVATE_REPORTS_ROOT`. It writes to the real `private_reports/temp`, and the view it calls deletes real expired files there.
  - `apply_advanced_filters` has no test showing that a valid filter narrows a sheet.
  - Fix: assert cell values per sheet, use a temporary reports root in `ReportSecurityBase`, and add filter tests.

## Checked and found sound

- Assessment PDF views scope the lookup with `institution_scope()` before generating.
- Export jobs are bound to user and session; malformed job IDs give 404, and output paths are confined to the reports root.
- Builder sheets are all filtered by institution, and unknown patient fields are dropped.
- Formula escaping is applied to every user-text row in the builder and aggregate exports. PDF Paragraph text is escaped.
- The purge does not follow symlinks and touches only files under the reports root.

## Incidental (outside this assignment)

- `patients/forms.py:445`: `\w` does not match Sinhala or Tamil vowel signs, so many names in those scripts are rejected although the comment says they are allowed. Checked with the same regex in Python.

## Cannot verify statically

- Whether production runs more than one worker without Redis (affects the download-refusal item).
- Which characters users actually paste into notes (affects the control-character item).

Checked: reports/utils/__init__.py, reports/utils/excel_generator.py, reports/utils/export_jobs.py, reports/utils/pdf_generator.py, reports/utils/storage.py, reports/tests/__init__.py, reports/tests/export_helpers.py, reports/tests/test_pdf_escaping.py, reports/tests/test_purge_report_files.py, reports/tests/test_report_flow.py, reports/tests/test_security.py, reports/__init__.py, reports/admin.py, reports/apps.py, reports/models.py, reports/tasks.py, reports/urls.py, reports/views.py, reports/templates/reports/builder.html, reports/templates/reports/export_status.html, reports/templates/reports/history.html, reports/management/__init__.py, reports/management/commands/__init__.py, reports/management/commands/purge_report_files.py, reports/management/commands/run_report_export.py, reports/migrations/0001_initial.py, reports/migrations/0002_populate_defaults.py, reports/migrations/__init__.py. Key dependencies inspected in part: patients/models.py, patients/forms.py, institution/views.py (superadmin_reports), institution/managers.py, institution/tests/test_superadmin_reports.py, ndas/custom_codes/custom_methods.py, ndas/custom_codes/detached.py, ndas/custom_codes/validators.py, ndas/settings.py, ndas/tests/test_remaining_findings.py, templates/patients/partials/patient_identification_details.html, AGENTS.md, CLAUDE.md, DEPLOYMENT.md, requirements.txt, and by search only the arch-spine-ndas files. `.bmad-loop/policy.toml` was not opened; it has no bearing on these files.
