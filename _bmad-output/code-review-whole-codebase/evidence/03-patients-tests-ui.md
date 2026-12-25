# Findings: patients tests and patient/attachment/bookmark templates

Static review only; nothing was run. Line numbers refer to the working tree at review time.

- **Name search with two or more matches always returns a 500 (missing URL name)**
  - `templates/patients/results.html:51` (same dead link in `templates/patients/partials/patients_list.html:49`)
  - Trigger: Advanced Search, "Name of the baby" or "Name of the mother", with text that matches at least 2 patients.
  - Path and outcome: `search_results` (`patients/views.py:784-808`, `826-848`) renders `patients/results.html`; `{% url %}` raises `NoReverseMatch` on the first row. `search_results` has no error decorator, so the clinician gets a 500 and name search works only for unique matches.
  - Evidence: `<a class="dropdown-item" href="{% url 'delete-confirm-patient' Patient.id %}">`. A repository-wide grep finds that name only in these two templates; `patients/urls.py` defines `delete-patient` only.
  - Fix: remove the Delete item from `results.html` (or use the delete modal). Delete `patients_list.html`: nothing includes it. Also in both files, `Patient.clinic_no` is not a model field (use `nnc_no`), and `</tbody>` is inside the `{% for %}` loop. Add a test for a two-match search; the current search test (`test_bookmark_security.py:586-617`) covers single matches only.

- **Patient opened from search shows "no assessments", "no videos" and an empty timeline even when records exist**
  - `patients/views.py:723-727, 745-749, 767-771, 794-803, 835-844`, rendered by `templates/patients/partials/patient_view.html:385` and its sibling sections
  - Trigger: search by BHT, PHN or clinic number, or by a name with one match, for a patient who has assessments, videos or attachments.
  - Path and outcome: these branches render `patients/view.html` with only `patient`, `pgn` and `bookmark`. The partial needs `gm_assessments`, `hine_assessments`, `da_assessments`, `cdic_record`, `gpa_assessments`, `file_videos`, `file_attachment`, the counts, `timeline_events` and `warning_list`. Undefined values are falsy, so every section shows its empty state with blank counts: a false clinical statement. The delete dialog also loses its cascade warning.
  - Evidence: context is `{"patient": patient, "pgn": pagn, "bookmark": ...}`; template is `{% if gm_assessments %} ... {% else %} ... No GM assessments recorded yet.` `patient_view` (`views.py:340-455`) is the only code that supplies these keys.
  - Fix: `return redirect("view-patient", pk=patient.pk)` in all five branches. Test that a searched patient with a GMA shows it.

- **Empty birth-history fields are displayed as normal findings**
  - `templates/patients/partials/patient_view.html:179, 183, 187`
  - Trigger: open any patient whose antenatal, intranatal or postnatal history was left blank (all three are optional).
  - Outcome: missing data reads as a recorded clinical negative.
  - Evidence: `{{patient.antenatal_hx|default:"No antenatal complications noted"}}`, `{{patient.intranatal_hx|default:"Normal delivery process"}}`, `{{patient.postnatal_hx|default:"Normal postnatal period"}}`.
  - Fix: use `default:"Not recorded"`. Also drop the sample names used as fallbacks in `patient_identification_details.html:26, 37` (`default_if_none:"BO Sunethra"` / `"Sunethra"`).

- **Patient list shows a green "NORMAL" diagnosis for unassessed patients and for abnormal developmental assessments**
  - `templates/patients/manager.html:309, 348`
  - Trigger: list a patient with no assessment at all, or one whose only abnormal result is a DA (`is_dx_normal=False`).
  - Path and outcome: the badge tests only the GMA and HINE annotations from `getPatientList` (`ndas/custom_codes/custom_methods.py:703-706`); everything else falls to `NORMAL`, tooltip "Normal Diagnosis". A DA-abnormal patient is listed under the "Diagnosed" filter (which does include DA, `custom_methods.py:716`) with a NORMAL badge.
  - Evidence: `{% if Patient.is_gma_abnormal_ann or Patient.is_hine_abnormal_ann %} ... ABNORMAL ... {% else %} ... NORMAL`.
  - Fix: annotate DA-abnormal and has-any-assessment, and add a neutral "NOT ASSESSED" state. `PatientListStatusBadgeTest` checks only the NEW/ACTIVE/DISCHARGED badge; add cases for the diagnosis badge.

- **"Other" GMA indication depends on database id 27, so the required details box may never appear**
  - `templates/patients/add.html:534`, `templates/patients/edit.html:539`
  - Trigger: a database where the "Other" indication does not have primary key 27. No migration seeds these rows; they are created through admin.
  - Path and outcome: the script finds no matching checkbox, so `#gma-other-note` stays `display: none`. `PatientForm.clean` identifies "Other" by title and rejects the form ("Please provide details when 'Other' ..."), but the user cannot see the field to fill in. If id 27 is a different indication, that one wrongly demands details.
  - Evidence: `document.querySelector('input[name="indecation_for_gma"][value="27"]')` against the comment in `patients/forms.py`: `"Other" is identified by its title, not a database id (ids differ per database)`.
  - Fix: have the view or form pass the "Other" ids to the template (for example a `data-other-ids` attribute) using the same title rule. Until then, show the box whenever the field has errors.

- **Details entered for the "Other" GMA indication are never shown**
  - `templates/patients/partials/patient_view.html:246-258`
  - Trigger: save a patient with the "Other" indication and the mandatory free text, then open the patient page.
  - Outcome: only the indication titles are listed. A grep for `indecation_for_gma_other` finds it only in the model, the form and the add/edit templates, so the reason can be read only by opening the edit form.
  - Fix: render `{{ patient.indecation_for_gma_other }}` in this tab when set.

- **Dashboard "More info" link on the Patients box returns a 500**
  - `templates/patients/index.html:50`, target `patients/views.py:3684-3686`
  - Trigger: click "More info" on the first dashboard box.
  - Evidence: `<a href="{% url 'print' %}" class="small-box-footer">` and `def print(request): pass`. A view that returns `None` makes Django raise `ValueError`.
  - Fix: link to `manage-patients`, and remove the stub view and route (it also shadows the builtin `print` in the module).

- **Patient list never shows which filter is active**
  - `templates/patients/manager.html:27-54` and the dropdown `active` checks in the same file
  - Trigger: open any filtered list, such as `/manager/patient/gma_abnormal/`.
  - Outcome: no filter label and no "clear filter" link, and "All Patients" is highlighted over a restricted list, so a partial list looks complete.
  - Evidence: the template reads `{% if type %}` / `{% if type == 'DX_GMA_ABNORMAL' %}`; `patient_manager` supplies only `"filter_type"` and `"filter_label"` (`patients/views.py:270-275`). The tests (`test_views.py`, `filter_type`/`filter_label` assertions) check context keys the template does not use, so they pass.
  - Fix: use `filter_type`/`filter_label` in the template with the lower-case URL names, and assert on the rendered HTML.

- **Scripts on three pages fail because they use `$` before jQuery loads**
  - `templates/attachment/edit.html:210`, `templates/attachment/view.html:406`, `templates/bookmark/view.html:197`
  - Trigger: open any of these pages.
  - Path and outcome: the inline scripts are in `main_content`, but `src/basic_plane.html` loads jQuery at the end of `<body>`. They stop with `ReferenceError: $ is not defined`. Attachment edit loses its size/type checks and character counter; attachment view loses click-to-zoom.
  - Evidence: `$(document).ready(function() {` inside `{% block main_content %}`; `jquery.min.js` comes after `{% block mainbody %}`.
  - Fix: move the scripts to `{% block extra_js %}`, and at the same time fix what is currently hidden:
    - `edit.html:212` calls `bsCustomFileInput.init()`, but that library is not loaded anywhere.
    - The `edit.html` extension list omits `.doc/.docx/.txt/.rtf/.odt/.bmp/.webp`, which the server accepts, and blocks submission without a message. The guidelines at line 104 have the same omission.
    - `view.html:418, 424` inserts `${imgAlt}` (the attachment title) into HTML unescaped. The title regex currently prevents abuse; build the modal with `.text()`/`.attr()` instead.

- **Attachment upload hides the server's reason for rejecting a file**
  - `templates/attachment/add.html:433, 473-476`
  - Trigger: upload a file the server rejects, such as a `.pdf` whose content is not a PDF.
  - Path and outcome: `attachment_add` returns its explanations with status 400 (`patients/views.py`, `{"success": False, "msg": "Invalid file type. ..."}, status=400`). The page parses JSON only when `xhr.status === 200`; otherwise it shows "Server error (400). Please try again." and clears the chosen file, so the user retries the same file.
  - Fix: for non-200 responses, try to parse the JSON and show `msg` (as text), falling back to the generic message.

- **Clinical text is shown with visible HTML entities after saving**
  - `templates/patients/partials/patient_view.html:164`, `templates/attachment/view.html:167`
  - Trigger: save resuscitation notes (add or edit), or edit an attachment description, containing `<` or `&`, such as "HR <100, PPV & intubation".
  - Path and outcome: `clean_resustn_note` (`patients/forms.py:564`) and `clean_description` (`forms.py:776`) run `sanitize_html`, so bleach stores `&lt;` and `&amp;`; the templates auto-escape again and the page shows `HR &lt;100, PPV &amp; intubation`. URLs and email addresses are stored as literal `<a href=...>` markup and shown as tags.
  - Fix: these are plain-text fields; use a plain-text sanitizer that keeps medical notation (`sanitize_text_input`) and keep auto-escaping. Do not switch the templates to `|safe`. Existing rows need a one-time unescape.

- **"Recommendations" warning box appears empty when there is nothing to recommend**
  - `templates/patients/partials/patient_view.html:102-111`
  - Trigger: open a non-discharged patient with no outstanding action, such as two GMAs, latest normal, older than 6 months.
  - Evidence: `{% if patient.getRC %}`; `Patient.getRC` returns `False` only for discharged or unsaved patients, otherwise a six-item list, which is always truthy. The overall flag is item 0 (`rc_state`). The property is also evaluated twice, repeating its queries.
  - Fix: `{% with rc=patient.getRC %}{% if rc and rc.0 %}`.

- **Latest developmental diagnosis is shown as "DA: True" or "DA: False"**
  - `templates/patients/partials/patient_view.html:270`, also the tooltip at `templates/patients/manager.html:352`
  - Trigger: open the "Latest Diagnosis" tab for a patient with a DA.
  - Evidence: `DA: {{patient.getDiagnosisList.2}}`; the model sets `dx_da = var_dx_da.is_dx_normal if var_dx_da is not None else "No DA records"`, a boolean. "DA: False" is ambiguous, and its badge is green (`badge-success`) even when abnormal.
  - Fix: return "Normal"/"Abnormal" and choose the badge colour from the result.

- **Patient attachment list leaves date of birth and BHT blank**
  - `templates/attachment/manager.html:151, 160` (same code in `templates/video/manager.html:145, 154`)
  - Trigger: open a patient's attachment list.
  - Outcome: the identity banner shows "DOB:" with no value and never shows the BHT, weakening the check that the right patient is open.
  - Evidence: `{{ patient.dob|date:'M d, Y' }}` and `{% if patient.bht_no %}`; the model fields are `dob_tob` and `bht`.
  - Fix: use `patient.dob_tob` and `patient.bht`.

- **Filters and search on a user's own bookmark page do nothing but appear applied**
  - `templates/bookmark/manager.html` (search form and `?bookmark_type=` / `?date_range=` links), view `patients/views.py:1737-1758`
  - Trigger: on `/manager/bookmarks/user/<name>/` (where the orphaned-bookmark redirects land), search or pick a type.
  - Path and outcome: the links are relative, so they return to `bookmark_manager_user`, which reads only `page`. The header, driven by `request.GET`, then says for example "Video Bookmarks" above the unfiltered list.
  - Fix: share the filtering code of `bookmark_manager` with `bookmark_manager_user`.

- **Bookmark title error stays on screen after the title is corrected**
  - `templates/bookmark/add.html:137, 164`, `templates/bookmark/edit.html:134, 161`
  - Trigger: type a title on the add page. The first character shows "Title must be at least 2 characters long", and the message never goes away.
  - Evidence: `if (feedback && !feedback.innerHTML.includes('{{ form.title.errors|first }}')) { feedback.remove(); }`. With no server error the tag renders as an empty string, and `includes('')` is always true.
  - Fix: mark script-created messages with their own class and remove only those.

- **Bookmark page never shows the creation date**
  - `templates/bookmark/view.html:146`
  - Trigger: open any bookmark. `{{bookmark.created_on|date:...}}` is blank; the field is `created_at` (as used in `bookmark/manager.html`).
  - Fix: use `bookmark.created_at`.

- **Type lists omit supported types**
  - `templates/bookmark/manager.html:163` (filter list) and `:416` onward (row actions); `templates/attachment/manager.html:100-106`
  - Trigger: have a GPA bookmark, or a Word/text attachment.
  - Outcome: GPA bookmarks have no filter entry and no "View" link to the record, although `BOOKMARK_TYPE` and `bookmark/view.html` support GPA. Attachments of type `document` and `other` cannot be selected in the filter, although `ATTACHMENT_TYPE_CHOICES` includes them.
  - Fix: add the missing entries, preferably generated from the choices.

- **Paging loses or changes a search that contains `&`, `#`, `+` or `%`**
  - `templates/patients/manager.html:410, 428, 432, 444`; `templates/attachment/manager.html:376` onward; `templates/bookmark/manager.html:498, 507, 527, 540`
  - Trigger: search for `A&B` with more than one page of results, then click page 2. The link becomes `search=A&B`, which the server reads as `search=A`, so page 2 belongs to a different result set.
  - Evidence: `&search={{ search_query }}` with no `urlencode`; HTML escaping does not URL-encode.
  - Fix: `{{ search_query|urlencode }}`, and `{{ key|urlencode }}={{ value|urlencode }}` in the bookmark loop.

- **Dashboard "View All" link for new patients can never appear**
  - `templates/patients/index.html:237`
  - Trigger: more than 5 new patients.
  - Evidence: `{% if Patients_new_list_10 > 10 %}` compares a queryset with an integer; the template engine treats the resulting `TypeError` as false. The list is also cut to 5 in `dashboard`.
  - Fix: `{% if patients_new_count > 5 %}`, as the videos card does. Remove the undefined `{{getCorrectedAge}}` at line 19.

- **`manager.js` and the page script load twice on two list pages**
  - `templates/patients/manager.html:495-511`, `templates/bookmark/manager.html:571` onward
  - Trigger: open either page.
  - Outcome: `{% block extra_js %}` is nested inside `main_content`, so it renders there and again where `src/basic_plane.html` defines the block. Handlers without `.off()`, such as the Enter-key search handler and the dropdown positioning, are registered twice.
  - Fix: close `main_content` before opening `extra_js`, as `attachment/manager.html` does.

- **A test will start failing on 2 January 2027**
  - `patients/tests/test_models.py:47, 63` (`test_getrc_uses_most_recent_hine_score_not_oldest`)
  - Trigger: run the suite on or after 2027-01-02.
  - Path and outcome: birth is `timezone.now() - timedelta(days=365)`, but the video is recorded on the fixed date 2026-01-01. Once birth falls after that date, `Video.save()` calls `clean()` (`video/models.py:195`), which raises "Recording date cannot be before patient birth date."
  - Fix: derive `older` and `newer` from `self.patient.dob_tob`.

- **The `getPatientList` query test cannot fail**
  - `patients/tests/test_views.py:538-546` (`test_get_patient_list_optimization`)
  - Evidence: it asserts `len(connection.queries) < 5`, but Django records `connection.queries` only when `DEBUG` is true or a capture context is active, and the test runner sets `DEBUG=False`. The list is always empty, so removing `select_related` would still pass.
  - Fix: wrap the loop in `CaptureQueriesContext` or `assertNumQueries`.

- **The dashboard query limit does not detect the N+1 growth it claims to guard against**
  - `patients/tests/test_views.py:476-479`
  - Trigger: add one extra query per listed patient. The fixture has 5 patients, so the count rises from the documented 44 to 49, still within `assertLessEqual(len(ctx), 50)`.
  - Fix: measure the query count with a small and a larger data set and assert they are equal.

- **Dead `suite()` helper names tests that do not exist**
  - `patients/tests/test_views.py:778-808`
  - Evidence: `from django.test import TestSuite` is not a Django export, and it adds `test_patient_manager_dx_abnormal_filter`, `..._dx_pending_filter` and `..._high_risk_filter`, which are not defined. The Django runner never calls it, so it only suggests coverage that is not there (the `hine`, `da_normal` and `da_abnormal` filters also have no membership test).
  - Fix: delete the function and add the missing filter tests.

Cannot verify from diff: history-based checks (removed guards, regressions), because the base revision is `NO_VCS`. Whether "Other" has id 27 in the live database needs a database check.

Incidental (outside the assigned files):
- `templates/src/messages.html` compares `message.tags` with `'error'`, `'warning'` and `'success'`, but `MESSAGE_TAGS` (`ndas/settings.py:241`) sets values such as `'alert-danger'`. Every message, including errors, therefore falls through to the blue `alert-info` style.
- `/test-js-fixes/` points to a template that does not exist. This is already recorded as OQ-3 in the architecture spine.

Checked and found sound: inline scripts in the assigned templates have nonces, no inline event handlers were seen, POST forms include CSRF tokens, and no exploitable XSS was found (the only `|safe` uses, in `index.html`, hold server-generated month labels and counts).

Checked:
- Tests: patients/tests/__init__.py, test_attachment_scan.py, test_bookmark_security.py, test_csp_templates.py, test_delete_gates.py, test_models.py, test_patient_crud.py, test_patient_identifiers.py, test_timeline_utils.py, test_tracking_fields.py, test_views.py
- templates/patients: add.html, edit.html, index.html, manager.html, partials/patient_identification_details.html, partials/patient_timeline.html, partials/patient_view.html, partials/patients_list.html, results.html, search.html, search_notfound.html, view.html
- templates/attachment: add.html, edit.html, manager.html, view.html
- templates/bookmark: add.html, edit.html, manager.html, view.html
- Dependencies, relevant parts: patients/urls.py, views.py, models.py, forms.py, timeline_utils.py; video/models.py; ndas/custom_codes (custom_methods, validators, sanitization, choice, error_handlers); ndas/templatetags/delete_modal_tags.py; ndas/settings.py; templates/src (base, basic_plane, messages, form_error, navbar, delete modal); static/js (manager, main, event-handlers, patient-timeline)
