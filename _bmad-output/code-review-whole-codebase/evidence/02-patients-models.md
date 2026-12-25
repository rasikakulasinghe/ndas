# 02 patients models, forms, admin, migrations

Static review only; nothing was run. Items marked **[Clinical decision]** are real code behaviour whose correct value a clinician must confirm.

## Clinical calculations and scoring

- **`getRC` misses screening-positive babies: abnormal HINE alone never triggers the referral message**
  - `patients/models.py:764`
  - Trigger: baby has no GMA or a normal one, and the latest HINE is 73 or below (for example 45).
  - Outcome: the patient page (`templates/patients/partials/patient_view.html:102-110`) shows no "Screening positive. Please refer baby to the MDT" message. An abnormal GMA with a HINE above 73 is also not flagged. The unused sibling `isScreeningPositive` (`models.py:505-535`) returns True in both cases, so the model contradicts itself.
  - Evidence: `if self.isLastGMANormal == False and last_hine_score <= 73:`; with no GMA, `isLastGMANormal` returns `True`.
  - Existing tests (`patients/tests/test_models.py:100-150`) cover only abnormal GMA cases, so they do not catch it.
  - Fix: use OR over "GMA exists and abnormal" and "HINE exists and is not normal"; share one implementation with `isScreeningPositive`. **[Clinical decision]** on the abnormal GMA + normal HINE case, which a current test expects to stay silent.

- **Developmental assessment with no usable age ranges is saved and shown as Normal**
  - `patients/models.py:2769-2794`, `2818-2821`; `patients/forms.py:941`
  - Trigger: submit the DA form with only date and assessor, or with only "from" (or only "to") filled in for a domain. All eight fields are optional and no validation requires a pair.
  - Outcome: `is_dx_normal=True` is stored, and drives the list badge, filters and dashboard counts; the detail page ribbon also shows Normal. A half-entered delayed domain is silently ignored.
  - Evidence: `if age_from is not None and age_to is not None:` ... falls through to `return True`; `save()` does `self.is_dx_normal = self.is_normal`.
  - Fix: require both ends of a range and at least one domain in `clean()`; treat no data as "not assessed", not normal.

- **DA scoring marks children ahead of their age as abnormal**
  - `patients/models.py:2789-2792`
  - Trigger: a 10-month-old assessed at 12-14 months in any domain.
  - Outcome: `is_normal` is False, so the child is labelled Abnormal/DELAY and counted as diagnosed.
  - Evidence: `if not (age_from <= age_in_months <= age_to): return False`.
  - Fix: flag only when `age_to < age_in_months`. **[Clinical decision]**

- **DA and HINE ages use 30-day months and DA ignores prematurity**
  - `patients/models.py:2528-2531`, `2765-2767`, `2775-2776`
  - Trigger: a child of 1,800 days (4 years 11 months) is computed as 60 months; 360 days is computed as 12. Separately, a 28-week baby at 6 months chronological (about 3 months corrected) with a 3-4 month range is marked abnormal.
  - Outcome: wrong stored `is_dx_normal` near range edges, and preterm babies, the main population here, are flagged by chronological age although the DA pages display corrected age beside the form.
  - Evidence: `age_in_months, _ = divmod(age_in_days, 30)`.
  - Fix: use `relativedelta`, as `CDICRecord.assessment_age` already does. Correct for gestation up to the agreed age **[Clinical decision]**.

- **Stored `is_dx_normal` goes stale when the date of birth is corrected, and a DOB can be moved past existing records**
  - `patients/models.py:2818`, `453-466`; `patients/views.py:606-626`
  - Trigger: save a DA, then edit the patient's `dob_tob`.
  - Outcome: lists, filters and the dashboard use the old stored flag, while `templates/develop_assemnt/view.html:13` and the timeline recompute `isNormal`, so the same record shows Normal in one place and DELAY in another. `Patient.clean()` also allows a DOB later than existing assessments and videos, producing negative ages.
  - Evidence: only `DevelopmentalAssessment.save()` writes the flag; `Patient.clean()` checks only future dates and admission/discharge order.
  - Fix: reject a DOB after the earliest dependent record, and recompute the patient's DA flags in the same transaction when `dob_tob` changes.

- **"Latest" assessment means last typed in, not most recent by date**
  - `patients/models.py:89, 103, 118, 498, 511, 526, 559, 572, 583, 610-633, 784`
  - Trigger: enter an older paper record (backdated HINE, GMA, DA or CDIC) after a newer one.
  - Outcome: status properties, list annotations, the diagnosis summary and the discharge state all follow the old result. `getRC` mixes both rules: GMA by `-id`, HINE by date.
  - Evidence: `.order_by('-id')` in these places, while `get_latest_*_assessment` (`models.py:804-836`) uses `("-date_of_assessment", "-id")`. The same bug was already fixed for HINE inside `getRC`.
  - Fix: use the date-then-id ordering everywhere, including the subqueries.

- **Discharge status differs between list and patient page for a re-opened patient**
  - `patients/models.py:83-85` against `models.py:491-499` and `784`; also `patients/views.py:115-117`, `ndas/custom_codes/custom_methods.py:714`
  - Trigger: a patient has an older CDIC record with `is_discharged=True` and a newer active one.
  - Outcome: list badge, Discharged filter and dashboard count say discharged; the un-annotated property and `getRC` say active.
  - Evidence: annotation is `Exists(CDICRecord.objects.filter(patient=OuterRef('pk'), is_discharged=True))`, the property reads the latest record.
  - Fix: annotate from the latest record by `-assessment_date, -id`, and reuse that for the filter and count.

- **Corrected age goes negative before term, and is applied at every age**
  - `patients/models.py:655-678`
  - Trigger: born at 28 weeks, viewed four weeks later.
  - Outcome: the patient, GMA and DA pages show about "0 Years -1 Months -26 Days".
  - Evidence: `relativedelta(timezone.localdate() - timedelta(days=days_till_term), timezone.localdate(self.dob_tob))` with no guard for a date before birth.
  - Fix: before term, show postmenstrual age (as `getCorrectedGestationalAge` does). Decide whether correction should stop, commonly at 24 months **[Clinical decision]**.

- **Assessment reminders use exact counts and chronological age, and never clear correctly**
  - `patients/models.py:720, 737, 746, 755`
  - Trigger and outcome:
    - The HINE reminder needs exactly two GMAs, so babies with 0, 1 or 3 never get it. It also ignores whether a HINE has been done, so it stays on after the HINE is recorded.
    - "Fidget movements" GMA is recommended for any age over 2 months with no upper limit, including a 5-year-old.
    - Age is chronological, so a 28-week baby at 3 months is prompted for fidgety movements at about term age.
  - Evidence: `if 4 <= current_age <= 6 and current_age > 2 and gma_count == 2:`; `if gma_count == 0 and current_age > 2:`.
  - Fix: use corrected age, bounded windows, `gma_count >= n` and "no HINE yet" **[Clinical decision]** on the windows.

- **One HINE cut-off (above 73) is applied at every age**
  - `patients/models.py:101-113, 2534-2548`
  - Trigger: a healthy 4-6 month infant, the age at which `getRC` asks for the HINE, scores in the high 60s or low 70s.
  - Outcome: labelled "Mild Abnormality" and counted as diagnosed. Published optimality cut-offs vary with age, and the 73 figure is usually quoted for 9-12 months, often as 73 or above being optimal. The rule is documented (`backend.md:83`), so this is a check of the rule, not a coding slip.
  - Fix: have a clinician confirm the cut-off by age and whether 73 itself is normal, then keep it in one constant; it is now repeated in models, views and helpers. **[Clinical decision]**

- **A GMA can be stored as NORMAL while abnormal diagnoses are ticked, and the page can hide them**
  - `patients/models.py:891-896, 928-950, 971-997`; `patients/forms.py:660`
  - Trigger: tick an abnormal diagnosis but leave the preselected `NORMAL` conclusion; or tick "Normal" with another diagnosis.
  - Outcome: every status, filter and referral prompt treats the baby as normal. In the second case the patient page shows only "Normal".
  - Evidence: `default="NORMAL"`; no cross-check in form or model; `if abr == "Normal": return "Normal"` returns before listing the others.
  - Fix: no preselected conclusion; validate conclusion against diagnoses in the form; return "Normal" only when it is the sole diagnosis.

## Validation and form/model agreement

- **GPA form lists every user of every institution**
  - `patients/forms.py:1026-1073` (field at `1067`); rendered at `templates/gpa_record/add.html:181` and `edit.html:184`
  - Trigger: any clinician opens Add GPA in a multi-institution deployment.
  - Outcome: the "Discharge Authorized By" select exposes the names and positions (`CustomUser.__str__`) of other institutions' staff, and a user from another institution is accepted as the authorizer.
  - Evidence: `discharged_authorized_by` is a default `ModelChoiceField`; the form has no `__init__`, and `gpa_add`/`gpa_edit` pass no institution or queryset (`patients/views.py:3701, 3716, 3739, 3753`).
  - Fix: take the institution in `__init__` and filter to its active users, keeping the current value on edit.

- **GMA, CDIC and GPA records can be dated before birth**
  - `patients/models.py:928, 1176, 1420`
  - Trigger: a mistyped year in the assessment date.
  - Outcome: accepted; negative ages and a "Before birth" timeline entry. HINE, DA and Video all reject this.
  - Evidence: these three `clean()` methods check only the future and follow-up dates.
  - Fix: add one shared "not before birth" check, and pass `patient` to the forms as HINE and DA do, so it shows as a field error.

- **A patient older than 10 years can no longer be edited**
  - `patients/forms.py:490-495`
  - Trigger: open Edit for a child past 3,650 days and change a phone number.
  - Outcome: the form is rejected with "Date of birth cannot be more than 10 years ago", so the record is frozen unless the DOB is falsified.
  - Evidence: `clean_dob_tob` applies `dob_tob < ten_years_ago` with no check for an unchanged value or existing instance.
  - Fix: apply the limit only to new patients or when the DOB changes.

- **Replacing an attachment with a different file type is always rejected**
  - `patients/models.py:1796-1799, 1812-1830`; `patients/views.py:2198-2211`
  - Trigger: edit a PDF attachment and upload a JPG.
  - Outcome: form error "File extension '.jpg' is not allowed for PDF Document", although the type is meant to be derived from the file.
  - Evidence: `is_valid()` runs `Attachment.clean()` with the old `attachment_type`; the view sets `attachment_type = getAttachmentType(attachment)` only afterwards, and `_determine_attachment_type` returns early when a type is set.
  - Fix: when the file is uncommitted, re-derive the type in the form's `clean_attachment` (or at the start of `Attachment.clean()`).

- **Clinical notes are HTML-escaped on save and then shown with raw entities**
  - `patients/forms.py:559-565, 771-777`
  - Trigger: resuscitation note "HR < 60, bag & mask", or a note containing a URL.
  - Outcome: stored as `HR &lt; 60, bag &amp; mask`; the autoescaped templates (`patient_view.html:164`, `attachment/view.html:167`) show the entities literally, and URLs appear as raw `<a href=...>` markup. The escaped text also goes to anything else that reads the field. Attachment descriptions are affected on edit only, since add does not use the form.
  - Evidence: `resustn_note = sanitize_html(resustn_note, strip=True)`, which runs `bleach.clean` and `bleach.linkify`; the templates do not use `|safe`.
  - Fix: store plain text and rely on template autoescaping, or use `sanitize_text_input()`, which the project says preserves medical notation (confirm). Repair existing rows.

- **Mother's name rejects Sinhala, Tamil and accented letters**
  - `patients/forms.py:469`
  - Trigger: enter the mother's name in Sinhala or Tamil.
  - Outcome: the patient cannot be registered, although the baby's name in the same script is accepted.
  - Evidence: `r"^[A-Za-z\s\-'\.]+$"` against the baby-name pattern `r"^[\w\s\-'\.]+$"`, commented "Unicode letters ... Sinhala, Tamil".
  - Fix: share one Unicode name pattern.

- **Unrecorded APGAR scores are saved as a perfect 10**
  - `patients/models.py:242-265`; `patients/forms.py:118-135`
  - Trigger: register a home delivery or a transfer whose APGAR is unknown and leave the selects alone.
  - Outcome: 10/10/10 is stored as real data and exported; there is no way to record "not known".
  - Evidence: `default=10`, `initial="10"`, field not nullable, no blank choice.
  - Fix: make the fields nullable with a "Not recorded" option and no default. The preselected 40-week gestation deserves the same treatment, since it feeds corrected age.

- **Gestation of 43-44 weeks is allowed by the rule but cannot be entered**
  - `ndas/custom_codes/choice.py` `POG_WKS`, used at `patients/models.py:196` and `patients/forms.py:111`
  - Trigger: a post-term baby at 43 weeks.
  - Outcome: must be recorded as 42. The validator, form message and `CLAUDE.md` all say 20-44; `data-model.md` notes the mismatch without resolving it.
  - Fix: add 43 and 44 to the choices, or lower the stated limit.

- **Default mode of delivery is not a valid choice**
  - `patients/models.py:236`
  - Trigger: `Patient(...)` created without `mo_delivery`, in a script or test.
  - Outcome: `save()` calls `full_clean()` and always fails; the web form is unaffected because the browser selects the first option.
  - Evidence: `default="NVD"`, while the choice value is `"Normal vaginal delivery (NVD)"`.
  - Fix: use the real value (with a migration) or drop the default.

- **Phone cleaning does not take effect**
  - `patients/forms.py:526-557`
  - Trigger: a request with "071 234 5678" that gets past the browser pattern.
  - Outcome: `clean_tp_mobile` accepts it, then the model validator rejects the unstripped value.
  - Evidence: the digits are computed into `phone_digits`, but the method returns `tp_mobile`; same for `tp_lan`.
  - Fix: return `phone_digits`, and relax the HTML `pattern` so spaces can be typed.

- **Admission, discharge and problem fields can never be filled in from the app**
  - `patients/models.py:334, 376-389`; `patients/forms.py:138-172`
  - Trigger: any referral.
  - Outcome: `referral/utils.py:74-75` always sends empty admission and discharge dates to the receiving institution. `do_admission` and `do_discharge` are in neither the form nor the admin; `problems` is only in the admin.
  - Fix: add them to `PatientForm` and its templates, or remove them from the model and snapshot.

## Admin

- **Attachment admin add and change pages fail**
  - `patients/admin.py:178-185`
  - Trigger: open `/admin/patients/attachment/add/` or any attachment.
  - Outcome: `FieldError: Unknown field(s) (file) specified for Attachment`, HTTP 500. The admin is mounted at `ndas/urls.py:12`.
  - Evidence: `"file"` in `fields`; the model field is `attachment`.
  - Fix: replace it with `"attachment"`.

- **GMA created in admin is silently recorded as NORMAL**
  - `patients/admin.py:106-115`
  - Trigger: add a GMA with abnormal diagnoses through `/admin/`.
  - Outcome: `diagnosis_conclusion` is not on the page, so it takes the default `NORMAL`; an admin user can neither see nor correct it there. The page also accepts a video that belongs to a different patient, which `assessment_add` blocks but `GMAssessment.clean()` does not.
  - Fix: add the field, and check `video_file.patient_id == patient_id` in `clean()`.

- **Patients added in admin have no institution**
  - `patients/admin.py:35-67`
  - Trigger: add a patient in `/admin/` with multi-institution mode on (the default).
  - Outcome: `institution` is null, so institution users never see the patient, and its identifiers are checked only against other patients with no institution.
  - Evidence: `institution` is missing from `fields`. `intranatal_hx`, `moh_area`, `phm_area` and `indecation_for_gma_other` are missing too.
  - Fix: add the fields and require an institution in multi-institution mode.

- **Admin saves record no author**
  - `patients/admin.py:105, 210, 304`, and `81`
  - Trigger: add a GMA, CDIC or GPA record in admin.
  - Outcome: `added_by` is read-only and never set, so it stays null: history shows "Unknown", and a staff creator fails the ownership rule for deletes. No class sets `last_edit_by` on change.
  - Evidence: no `save_model` override exists in any admin module.
  - Fix: one base `ModelAdmin` with `save_model()` that sets both fields.

## Display and leftovers

- **An empty "Recommendations" warning box shows for every patient not discharged**
  - `patients/models.py:791-800`; `templates/patients/partials/patient_view.html:102`
  - Trigger: open a patient with nothing due.
  - Outcome: a yellow alert with no content, which trains users to ignore it.
  - Evidence: `getRC` returns a six-item list whose first item is `rc_state`; the template tests `{% if patient.getRC %}`, which is always true for a list.
  - Fix: return `False` or an empty list when `rc_state` is False, and evaluate it once with `{% with %}`.

- **Developmental result is displayed as "True" or "False"**
  - `patients/models.py:641`
  - Outcome: the patient page shows "DA: True", and the list tooltip reads "Abnormal: ..., Score - 78, True" (`templates/patients/manager.html:352`).
  - Fix: return "Normal" or "Abnormal".

- **Attachment access level and sensitivity are shown but not enforced**
  - `patients/models.py:1907-1931`
  - Trigger: an attachment has the default level "Restricted Access".
  - Outcome: any user in the institution can open it, while the page shows the "Restricted Access" badge.
  - Evidence: searches found no caller of `can_be_accessed_by`; the attachment views filter only by institution. The method itself returns True for "department" and "team" (both TODO).
  - Fix: enforce it in the attachment views and `/media/`, or remove the badge and fields.

- **`file_size_display` is defined twice**
  - `patients/models.py:1712-1729` and `1875-1887`
  - Outcome: the second definition replaces the first, so the fallback that fills in a missing size never runs and such files show "Unknown".
  - Fix: delete the first. If the fallback is wanted, do it in a backfill, not by saving inside a property.

- **Architecture doc is wrong about who decides the DA result**
  - `_bmad-output/arch-spine-ndas/backend.md:83` against `patients/models.py:2818-2821`
  - Evidence: the doc says "DA uses the clinician's `is_dx_normal` flag"; the code overwrites the flag from the age ranges on every save, and the form has no such field.
  - Fix: decide which is intended. If the clinician should decide, this is a missing feature, not only a doc error.

## Test gaps

- `getRC` with abnormal HINE and normal or no GMA; empty or half-filled DA; DA after a DOB change; corrected age before term; backdated assessments; discharge followed by an active CDIC record. No matching test turned up in a keyword search of `patients/tests/`.

## Migrations

No defect found by reading 0001-0012. Cannot be settled statically:
- Whether models and migrations match exactly: run `makemigrations --check --dry-run`.
- PostgreSQL: run `migrate` on an empty PostgreSQL database, especially 0003/0004 (state-only field removal, then `DeleteModel`) and 0011 (dropping `unique`, then adding partial constraints). No PostgreSQL driver is pinned in `requirements.txt`, so this path is probably untested.
- 0004 drops the old `patients.Video` table and no video migration copies its rows. This matters only if a database from before 0004 is ever upgraded.

Checked: patients/__init__.py (empty), patients/admin.py, patients/apps.py, patients/forms.py, patients/models.py, patients/migrations/0001_initial.py, patients/migrations/0002_initial.py, patients/migrations/0003_remove_video_added_by_remove_video_last_edit_by_and_more.py, patients/migrations/0004_alter_gmassessment_video_file_delete_video.py, patients/migrations/0005_patient_indecation_for_gma_other.py, patients/migrations/0006_alter_bookmark_bookmark_type_and_more.py, patients/migrations/0007_alter_diagnosislist_abr_alter_diagnosislist_title_and_more.py, patients/migrations/0008_alter_diagnosislist_options_and_more.py, patients/migrations/0009_alter_attachment_attachment.py, patients/migrations/0010_alter_patient_institution.py, patients/migrations/0011_per_institution_identifier_uniqueness.py, patients/migrations/0012_reset_false_scan_results.py, patients/migrations/__init__.py (empty). The generated migrations 0001 and 0002 were read in filtered form (field names, options, indexes), not every line. Dependencies inspected in part: patients/views.py, patients/timeline_utils.py, patients/tests/test_models.py, ndas/custom_codes (choice, validators, sanitization, custom_methods), institution/managers.py, video/models.py, referral/utils.py, related templates, arch-spine backend.md and data-model.md.
