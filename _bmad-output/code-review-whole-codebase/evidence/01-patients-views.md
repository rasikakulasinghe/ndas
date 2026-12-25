# 01 patients-views findings

Static review only; nothing was executed. Items that need prior history: Cannot verify from diff (NO_VCS).

- **Name search with two or more matches always fails with a 500**
  - Location: `patients/views.py:802-816`, `patients/views.py:843-857`; `templates/patients/results.html:51`
  - Trigger: Search > Patient > "Name of the baby" (or mother) with a term that matches at least 2 patients.
  - Path/outcome: `search_results` renders `patients/results.html`. For each row the template reverses a URL name that no urls.py defines, so it raises `NoReverseMatch`. The view has no error decorator, so the user gets the 500 page. Name search works only for 0 or 1 match.
  - Evidence: `<a class="dropdown-item" href="{% url 'delete-confirm-patient' Patient.id %}">`. A repo-wide grep for `delete-confirm-patient` finds only templates. `patients/urls.py:34` defines only `delete-patient`. The view `patient_delete_confirm` (`patients/views.py:582`) is unrouted, and its template `patients/delete-confirm.html` does not exist. No test covers a multi-match search.
  - Fix: remove the dead link from `results.html` (and from `partials/patients_list.html:49`), delete the unrouted view, and add a two-match search test. The same row uses `Patient.clinic_no`, which does not exist; use `nnc_no`.

- **A single-match patient search shows a patient page that says there are no assessments, videos or timeline**
  - Location: `patients/views.py:724-728, 746-750, 768-772, 792-801, 833-842`
  - Trigger: search by BHT, PHN, clinic number, or a name with exactly one match, for a patient who has assessments or videos.
  - Path/outcome: the full `patients/view.html` is rendered with only `patient`, `pgn` and `bookmark`. `partials/patient_view.html` reads `gm_assessments`, `hine_assessments`, `da_assessments`, `cdic_record`, `gpa_assessments`, `file_videos`, `file_attachment`, the `*_count` values and `timeline_events`. All are missing, so every tab shows its empty state and blank counts. A clinician can conclude that no assessment was done.
  - Evidence: `return render(request, "patients/view.html", {"patient": patient, "pgn": pagn, "bookmark": ...})` against `{% if gm_assessments %} ... {% else %}` (partial lines 336-387). `test_single_match_patient_search_shows_own_bookmark` checks only the bookmark.
  - Fix: `return redirect("view-patient", pk=patient.pk)` in all five branches.

- **Any validation error while editing a CDIC record gives a 500 and loses the input**
  - Location: `patients/views.py:2480-2484`; `templates/cdic_record/edit.html:13`
  - Trigger: edit a CDIC record and submit invalid data, for example tick "Is Discharged" without a discharge date.
  - Path/outcome: the invalid branch leaves `cdic_record` out of the context, but the form action reverses `cdic_record.id`. An empty argument raises `NoReverseMatch`, and the view has no error decorator.
  - Evidence: view: `{"cdic_assemnt_form": cdicr_form_data, "patient": spt}`; template: `<form action="{% url 'cdic-assessment-edit' cdic_record.id %}" method="POST">`. The GET branch (line 2488) does pass `"cdic_record": srecord`.
  - Fix: add `"cdic_record": srecord` to the invalid branch, plus a test that posts invalid data.

- **The GPA form lists every user of every institution and accepts one from another institution**
  - Location: `patients/views.py:3701, 3716, 3739, 3753`; `patients/forms.py:1057-1069, 1147`
  - Trigger: any clinician opens `/gpa/add/<pid>/` or `/gpa/edit/<id>/` with `MULTI_INSTITUTION_ENABLED=True`.
  - Path/outcome: `discharged_authorized_by` is a plain ModelForm FK to `users.CustomUser`, so its `<select>` holds all accounts across institutions, inactive ones included. This leaks the staff list across tenants. A foreign user's id also validates and is saved as the discharge authorizer.
  - Evidence: `form = GeneralPaediatricAssessmentForm()`. The form has no `__init__` or queryset restriction, and `templates/gpa_record/add.html:181` renders `{{ form.discharged_authorized_by }}`.
  - Fix: pass the patient's institution into the form and set `self.fields["discharged_authorized_by"].queryset` to its active users, keeping the currently saved user on edit.

- **HINE scores 60-73 fall into no category, and the bands disagree with the model**
  - Location: `patients/views.py:2970-2975, 2996-3001, 3054-3060, 3080-3085`
  - Trigger: a HINE record scored 60-73, using `?score_range=...` or the computed stats.
  - Path/outcome: normal is `>73`, moderate `40-59`, significant `<40`. A score of 60-73 is abnormal everywhere else (`score__lte=73`) but no filter returns it and no category counts it. A score of exactly 40 is "moderate" here and "Severe Abnormality" in the model; 60 is uncategorised here and "Moderate" in the model.
  - Evidence: `filter(score__gte=40, score__lt=60)` against `HINEAssessment.severity_category` (`patients/models.py:2539-2548`): `> 73` Normal, `> 60` Mild, `> 40` Moderate, else Severe.
  - Note: the filter menu in `templates/hine/manager.html:53-67` uses `href="#"`, so today the filter is reachable only by URL.
  - Fix: define the bands once (constants on the model), add "mild", and use them in the views, menu and badges.

- **The developmental-assessment age filter compares a number built by joining months and days**
  - Location: `patients/views.py:3384-3394, 3497-3506`
  - Trigger: `/da/manager/?age_range=24-36`, with an assessment done at 3 months and 2 days.
  - Path/outcome: `getAssessmentAgeInMonths` returns `"3 months and 2 days"`. Joining all digits gives `32`, so a 3-month-old is listed under 24-36 months. `"12 months and 5 days"` becomes 125 and matches nothing. The loop also loads every row of the institution into memory, and shared inclusive bounds put 12 months in two ranges.
  - Evidence: `age_months = int(''.join(filter(str.isdigit, age_months)))`; `patients/models.py:2766`: `return f"{months} months and {days} days"`.
  - Note: no template link sends `age_range` yet. `templates/develop_assemnt/manager.html:202` makes the same wrong assumption (`{% if months < 12 %}` on a string).
  - Fix: expose a numeric month property and use half-open ranges, or filter in SQL on `date_of_assessment - patient.dob_tob`.

- **Correcting a date of birth leaves stored developmental results and assessment dates wrong**
  - Location: `patients/views.py:612-629`
  - Trigger: edit a patient who already has records and change `dob_tob`.
  - Path/outcome: `DevelopmentalAssessment.is_dx_normal` is stored and computed from the DOB only in that model's `save()`. `patient_edit` never recomputes it. The dashboard, the DA filters and `getPatientList` use the stale value, while the patient page and timeline call `isNormal` live, so the same assessment can be normal on one page and abnormal on another. A DOB later than existing assessments or videos is also accepted without warning.
  - Evidence: `patients/models.py:2820`: `self.is_dx_normal = self.is_normal`; `patients/views.py:130`: `is_dx_normal=False`; `patients/timeline_utils.py:261`: `if dev.isNormal`. A grep finds no other recompute.
  - Fix: when `dob_tob` changes, re-save the patient's developmental assessments in the same transaction, and reject a DOB later than the earliest dated record.

- **GMA, CDIC and GPA records can be dated before the child was born**
  - Location: `patients/views.py:910-929, 2412-2419, 3701-3707`, and the matching edit views
  - Trigger: enter an assessment date earlier than the DOB, such as a mistyped year.
  - Path/outcome: the record saves. The timeline then shows it as "Before birth", and CDIC/GPA show negative ages. HINE, DA and Video all reject this.
  - Evidence: `HINEAssessmentForm(request.POST, patient=sp)` checks the DOB, but `GMAssessmentForm(request.POST)`, `CDICRecordForm(request.POST)` and `GeneralPaediatricAssessmentForm(request.POST)` receive no patient. The `clean()` methods at `patients/models.py:928, 1176, 1420` check only future and next-visit dates.
  - Fix: add the DOB check to those three `clean()` methods, guarded by `patient_id`, comparing local dates for CDIC.

- **Any user in the institution can replace, and so destroy, a colleague's attachment**
  - Location: `patients/views.py:2182-2227`
  - Trigger: a non-staff user, or staff who did not upload the file, posts a new file to `/attachment/edit/<pk>/`.
  - Path/outcome: the only check is institution scope. The original file is deleted from disk with no password, ownership check or audit log. This bypasses the protection in `attachment_delete` (AD-108: staff delete only what they added, password required). `video_edit` does have the ownership check.
  - Evidence: `old_file_storage.delete(old_file_name)` with no permission test before it; compare `video/views.py:168`: `if not request.user.is_superuser and video.added_by != request.user`.
  - Fix: require uploader or superuser at least for file replacement, and log it. The maintainer should confirm whether title/description edits stay open to colleagues.

- **Attachment "Access Level" is displayed but never enforced**
  - Location: `patients/views.py:2165-2176, 1826-1943`; `patients/models.py:1907-1930`
  - Trigger: a colleague opens an attachment whose level is the default, "restricted".
  - Path/outcome: the page shows the access-level badge, but any user in the institution can open the file. `can_be_accessed_by()` would refuse a non-uploader, yet nothing calls it, so the label gives false assurance. The spine's deferred row covers only team/department levels, not "restricted".
  - Evidence: a repo-wide grep finds `can_be_accessed_by` only at its definition.
  - Fix: decide the policy, then either enforce it in the attachment views and `protected_media_view`, or remove the badge and method.

- **An attachment cannot be replaced by a file of a different type**
  - Location: `patients/views.py:2198-2211`
  - Trigger: edit a PDF attachment and upload a `.jpg` scan.
  - Path/outcome: `is_valid()` runs `Attachment.clean()` while `attachment_type` is still `pdf`, so the form always fails with "File extension '.jpg' is not allowed for ...". Line 2210, which updates the type, is reached only after validation. The old type's size limit applies too.
  - Evidence: `updated_attachment.attachment_type = getAttachmentType(attachment)` comes after `if bm_form_data.is_valid()`; `patients/models.py:1736-1737, 1818-1819`.
  - Fix: set `sa.attachment_type = getAttachmentType(request.FILES['attachment'])` before validating when a file is uploaded.

- **An invalid attachment title is reported as a server error after the whole upload**
  - Location: `patients/views.py:2082-2153`
  - Trigger: upload with the title `Baby's MRI` or `CT 12/3`.
  - Path/outcome: the view checks only that the title is not empty. The model's title regex then raises `ValidationError` inside `save()`, which the broad `except` turns into HTTP 500 "Error saving file. Please try again or contact support." The user is not told the cause, possibly after a 2 GB upload. This view also skips `AttachmentkForm`, so the sanitising in `clean_title`/`clean_description` runs on edit but not on add. The attachment page autoescapes the description, so no XSS was found there.
  - Evidence: `title = request.POST.get("title", "").strip()` ... `except Exception as e:` ... `status=500`; regex at `patients/models.py:1550`.
  - Fix: validate with `AttachmentkForm(request.POST, request.FILES)` and return its errors with a 400.

- **Rate-limited patient requests are redirected to the dashboard instead of getting the 429 page**
  - Location: `patients/views.py:282-287, 460-465, 601-606, 1106-1110`
  - Trigger: exceed 10 POSTs a minute on patient add/edit, or 5 DELETEs a minute on patient delete.
  - Path/outcome: `Ratelimited` subclasses `PermissionDenied`. `handle_view_errors` is the outermost decorator here, so it catches the exception and redirects to `home`, and `RatelimitMiddleware` never sees it. Typed form data is lost behind a generic "Error adding patient". For delete, `fetch` follows the redirect and gets HTML where `delete-confirmation.js` expects JSON.
  - Evidence: `class Ratelimited(PermissionDenied)` (django_ratelimit/exceptions.py:4); `except PermissionDenied as e: ... return redirect('home')` (`ndas/custom_codes/error_handlers.py`).
  - Fix: re-raise `Ratelimited` in `handle_view_errors`. `patient_delete` already handles its own errors, so drop the decorator there.

- **Broad `except Exception` blocks swallow the missing-institution `PermissionDenied`**
  - Location: `patients/views.py:1033, 1068, 2604, 2704, 3024, 3108, 3447, 3559` and `568` (`patient_delete`)
  - Trigger: `get_scoped_institution` raises because the user has an institution but `request.institution` is unset (middleware misconfiguration).
  - Path/outcome: the HINE, DA and CDIC managers return 200 with an empty list and a generic error; the assessment views redirect; patient delete returns 500. No data leaks, but the misconfiguration signal is hidden, which AGENTS.md forbids ("never swallow it"). The bookmark manager and other delete views re-raise it.
  - Evidence: `except Exception as e: logger.exception("Error loading HINE assessment records")` with no preceding `except PermissionDenied: raise`. The existing test covers bookmarks only.
  - Fix: add `except PermissionDenied: raise` before each, or resolve the scope before the `try`.

- **"Discharged" means different things on the dashboard/list and on the patient page**
  - Location: `patients/views.py:115-117` (with `getPatientList` and `PatientQuerySet._is_discharged`)
  - Trigger: a patient discharged from CDIC who later returns and gets a new, non-discharged CDIC record.
  - Path/outcome: the dashboard count, the Discharged filter and the list badge test for any discharged record ever, so the patient stays "DISCHARGED". `isDischarged` without the annotation and `getRC` use the latest record, so the patient page treats the child as active and shows care recommendations.
  - Evidence: `_patients_qs.filter(cdic_records__is_discharged=True).distinct()` and `patients/models.py:83-85`, against `patients/models.py:496-497, 784-787`.
  - Fix: use the latest CDIC record (Subquery) in the annotation, and reuse it for the filter and the dashboard count.

- **The patient list shows a green NORMAL badge for abnormal developmental assessments and for patients never assessed**
  - Location: `patients/views.py:252-277`; `templates/patients/manager.html:309, 348-364`; `ndas/custom_codes/custom_methods.py:703-706`
  - Trigger: a patient whose only abnormal result is a DA, or a patient with no assessments.
  - Path/outcome: the badge checks only the GMA and HINE annotations. A DA-abnormal patient appears under the "Diagnosed" and "DA Abnormal" filters while labelled NORMAL ("Normal Diagnosis"). An unassessed newborn gets the same label.
  - Evidence: `{% if Patient.is_gma_abnormal_ann or Patient.is_hine_abnormal_ann %} ... {% else %} ... NORMAL`; the DIAGNOSED filter also includes `Q(developmental_assessments__is_dx_normal=False)`.
  - Fix: add DA-abnormal and has-any-assessment annotations, and show "Not assessed" where appropriate.

- **The patient manager never shows which filter is active**
  - Location: `patients/views.py:270-275`
  - Trigger: open any filtered list, such as GMA Abnormal.
  - Path/outcome: the template's filter badge, "Clear filter" link and active menu item all depend on `type`, which the view does not pass. The `filter_type` and `filter_label` it does pass are not used by any patients template. A filtered list therefore looks like the full list.
  - Evidence: `"filter_type": filter_type, "filter_label": ...` against `{% if type %}` / `{% if type == 'NEW' %}` in `templates/patients/manager.html:27-53, 95-153`. `test_patient_manager_filter_type_context` checks only the context, not the page.
  - Fix: use `filter_type`/`filter_label` in the template and assert on rendered HTML.

- **Clinic-number search rejects numbers in the format the patient form recommends**
  - Location: `patients/views.py:756`; `ndas/custom_codes/validators.py:351-361`
  - Trigger: save a patient with NNC number `NNC/123/2023`, then search for it by clinic number.
  - Path/outcome: `NNC_validation` requires `value.isnumeric()`, so the search stops with "it cant contain any letter" and the patient cannot be found this way. PHN search has the same limit, while the form accepts any text for `pin`.
  - Evidence: `patients/forms.py:187`: `"placeholder": "Example : NNC/123/2023"`; `elif not value.isnumeric():`. `BHT_validation` was already aligned with its form rule.
  - Fix: use the BHT pattern `^[A-Za-z0-9\-/]+$` for NNC, and align PIN with what the form accepts.

- **"Today" filters start at UTC midnight, 05:30 in Sri Lanka**
  - Location: `patients/views.py:1403-1406, 2534-2537, 2635-2638, 2979-2982, 3063-3066, 3398-3401, 3510-3513`
  - Trigger: at 10:00 local time, choose Bookmarks > Today for a bookmark created at 02:00 local.
  - Path/outcome: `timezone.now()` is in UTC, so `.replace(hour=0)` gives 05:30 Asia/Colombo and the item is missing. Between 00:00 and 05:30 local, "today" also includes most of yesterday.
  - Evidence: `now = timezone.now()` then `start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)`. The spine's Time convention says to convert with `localtime()` before taking a date.
  - Fix: use `timezone.localtime().replace(...)` in one shared date-range helper, since the block is copied seven times. The bookmark filter is linked in the UI; the others are URL-only today.

- **Timeline ages use 365/30-day arithmetic and time of day, giving wrong ages**
  - Location: `patients/timeline_utils.py:92-114, 285-289`
  - Trigger: (a) an event 360-364 days after birth; (b) a birth at 14:00 with a CDIC record dated the next day.
  - Path/outcome: (a) shows "12 months" instead of 11 months. (b) shows "0 days" instead of 1 day, because the CDIC date becomes midnight and the difference is 10 hours. The timeline can disagree with the ages on the assessment pages, which use `relativedelta`. CDIC events also show a made-up "00:00" time.
  - Evidence: `years = total_days // 365`, `months = remaining_days // 30`, `total_days = age_delta.days`. `calculate_age_string` (`ndas/custom_codes/custom_methods.py:590-655`) already fixes this and says the approximation "printed '12 months' for 360-364 days".
  - Fix: compare local dates and reuse `calculate_age_string` or `relativedelta`; leave out the time for date-only events. No test covers `get_event_age_at_time`.

- **The dashboard "More info" link leads to a 500**
  - Location: `patients/views.py:3684-3686`; `patients/urls.py:20`; `templates/patients/index.html:50`
  - Trigger: click "More info" on the dashboard's Patients box.
  - Path/outcome: the view returns `None`, and Django raises `ValueError` ("didn't return an HttpResponse object").
  - Evidence: `def print(request): pass`; `<a href="{% url 'print' %}" class="small-box-footer">More info`.
  - Fix: point the link at `manage-patients`, then remove the route and the view, which also shadows the built-in `print`.

- **Unpublished help articles can be opened by id**
  - Location: `patients/views.py:1357-1359`
  - Trigger: any logged-in user opens `/help/article/<id>/` for an article with `is_active=False`.
  - Path/outcome: the lists hide inactive articles, but the detail view shows them, so withdrawn guidance stays readable from old links.
  - Evidence: `article = get_object_or_404(Help, id=pk)` against `Help.objects.filter(is_active=True)` on the next line.
  - Fix: `get_object_or_404(Help, id=pk, is_active=True)`, with a superuser exception if previews are wanted.

- **List pages run queries whose results are never used**
  - Location: `patients/views.py:252-268` (via `getPatientList`, `custom_methods.py:690-695`); stats at `1418-1430, 2576-2588, 2676-2688, 2996-3008, 3080-3092, 3419-3431, 3531-3543`
  - Trigger: open the patient, bookmark, CDIC, HINE or DA manager.
  - Path/outcome: the patient list prefetches six relations per page, including every video and assessment of the ten patients, but the template uses annotations. For each abnormal row it then calls `getDiagnosisList`, which queries again with `.filter()` (up to 4 queries a row) and cannot use the prefetch. The CDIC/HINE/DA/bookmark `*_stats` aggregates run on every load and no template reads them.
  - Evidence: `.prefetch_related('indecation_for_gma', 'videos', 'gm_assessments', ...)`; `GMAssessment.objects.filter(patient=self).order_by("-id").first()` (`patients/models.py:610`); a grep of `templates/` for `hine_stats|da_stats|cdic_stats|bookmark_stats` returns nothing.
  - Fix: drop the unused prefetches, annotate the latest diagnosis text, and either display or delete the stats.

- **Patient and mother names are written to the application log**
  - Location: `patients/views.py:549-553, 1024, 1059`, and the delete views' `patient=` log fields (`1228, 2369, 2796, 3200, 3651, 3970`)
  - Trigger: view any GMA assessment, or delete a patient or record.
  - Path/outcome: `logs/django.log` collects baby names for each view, and baby name, mother name and BHT for each patient deletion. Rotated logs therefore hold identifiable health data outside the database's access control and tenant isolation, and it outlives the deleted record. Whether INFO reaches the file in production was not checked.
  - Evidence: `logger.info(f"User {request.user.username} viewed assessment {assessment.id} for patient {assessment.patient.baby_name}")`; `patient_info = {... "mother_name": patient.mother_name, "bht": patient.bht ...}`.
  - Fix: log ids only. If deletions need a named audit trail, keep it in an access-controlled table.

**Incidental (outside findings)**
- `/test-js-fixes/` (`patients/urls.py:8`) is public and its template does not exist, so it always fails. Already tracked as OQ-3 in the architecture spine.
- `video/views.py:132` lets any staff user view any video in the institution while other views use ownership or superuser; left to the video reviewer.

Checked: `patients/timeline_utils.py`, `patients/urls.py`, `patients/views.py` (all read in full). Dependencies inspected: `patients/models.py` and `patients/forms.py` (full), `ndas/custom_codes/{delete_helpers,error_handlers,ndas_enums}.py`, relevant parts of `ndas/custom_codes/{custom_methods,validators,choice}.py`, `institution/managers.py`, `institution/media_move.py` (first 150 lines), `institution/views.py::protected_media_view`, `users/views.py::userViewByUsername`, `video/views.py` (view/edit), `ndas/urls.py`, `ndas/views.py`, the related templates (targeted reads), `static/js/delete-confirmation.js` (targeted), and `patients/tests/` (test names and targeted reads). Rules read: AGENTS.md, CLAUDE.md, architecture spine lines 160-409. DEPLOYMENT.md, requirements.txt and .bmad-loop/policy.toml were only skimmed in part.
