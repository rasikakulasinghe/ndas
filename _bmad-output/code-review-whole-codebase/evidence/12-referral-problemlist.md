# Wave 12: referral + problemlist (two-pass, audit)

All findings are from static reading; nothing was run. `NO_VCS` checks (removed guards, blame): Cannot verify from diff.

## Referral

- **R1. Choosing an institution deletes the clinician `<select>`, so the referral form cannot be submitted first time**
  - Where: `templates/referral/initiate.html:33-61`, `referral/views.py:191-216`
  - Trigger: open New Referral, choose a receiving institution.
  - Outcome: htmx puts bare `<option>` tags in the wrapper `<div>`, replacing the `<select name="to_clinician">`. No `to_clinician` is posted, so the server answers "This field is required". Only the re-rendered error page has a working list; changing institution there breaks it again.
  - Evidence: `hx-target="#clinician-select-wrapper" hx-swap="innerHTML"`; the wrapper is `<div id="clinician-select-wrapper"><select name="to_clinician" ...>`; the view returns `HttpResponse('\n'.join(options))`. No JS in `static/js` or `templates` rebuilds it.
  - Test gap: `test_enumeration.py` asserts only the fragment text; `test_initiation.py` posts directly.
  - Fix: `hx-target="#clinician-select"`. Add a browser-level check or a test that the target is the select.

- **R2. The referral message is never shown in the thread**
  - Where: `templates/referral/thread_panel.html:85-109`, `referral/views.py:337-348`
  - Trigger: the receiving clinician opens a new referral.
  - Outcome: the panel says "No messages yet." The clinical question is stored on both records but no template renders it. The only trace is the notification body, cut to 200 characters and shown at 80.
  - Evidence: `initial_message` appears in templates only in `initiate.html` (the input form).
  - Fix: render `sent.initial_message` / `received.initial_message` as the first message, with sender, institution and date.

- **R3. Notification links open an unstyled fragment where Send Reply loses the reply and puts it in the URL**
  - Where: `referral/signals.py:40,93,127`, `referral/views.py:686-687`, `templates/referral/thread_panel.html:114`
  - Trigger: click a referral notification, type a reply, press Send Reply.
  - Outcome: mark-read does a full-page redirect to `referral-thread-panel`, which renders `thread_panel.html` with no `base.html`, so no CSS or htmx. The reply form has only `hx-post`, no `method`/`action`, so the browser submits GET to the same URL. The reply is not saved and the clinical text lands in the query string, browser history and access logs.
  - Evidence: `<form hx-post="{% url 'referral:referral-reply' referral_uuid %}" hx-target=... data-swap-errors>`; `return redirect(target)`.
  - Fix: link notifications to the inbox with the thread preselected (or render a full page when `HX-Request` is absent), and add `method="post" action=...` to the reply form as the close form already has. Existing `Notification.link` rows need the view-side fix.

- **R4. The bell dropdown never loads its notifications**
  - Where: `templates/src/navbar.html:121-124` (sole consumer of `notification_panel`)
  - Trigger: click the bell.
  - Outcome: it stays on "Loading notifications…", so the panel, mark-read and mark-all-read are unreachable from the UI.
  - Evidence: `hx-trigger="show.bs.dropdown from:closest .nav-item once"`. Vendored Bootstrap is 4.6.2, which raises this event with jQuery `.trigger()`; htmx 1.9.12 listens with `addEventListener`, which jQuery custom events do not reach. No bridge exists in `static/js` or `templates`.
  - Fix: trigger on the native `click` of the toggle, or bridge with `$(...).on('show.bs.dropdown', () => htmx.trigger(...))`. Confirm in a browser.

- **R5. The 60-second bell poll keeps idle sessions alive, so the one-hour timeout never fires** `[Claim]`
  - Where: `referral/views.py:611-631`, `templates/src/navbar.html:113-114`, `ndas/settings.py:434,438`
  - Trigger: leave any page open on a shared ward computer.
  - Outcome: every poll re-saves the session with a fresh hour. An unattended patient record stays logged in until the browser closes. `CLAUDE.md` ("1 hour timeout") and `backend.md:130` ("one-hour sliding timeout") promise otherwise. No other idle timer was found in `users/middleware.py` or `static/js`.
  - Evidence: `SESSION_SAVE_EVERY_REQUEST = True`; `hx-trigger="load, every 60s"`.
  - Fix: track last real activity in the session, excluding polling endpoints, and expire on that.

- **R6. A poll after logout puts the login page inside the navbar**
  - Where: `referral/views.py:611-614`
  - Trigger: the session is ended elsewhere (terminated, or logged out in another tab) while a page is open.
  - Outcome: `@login_required` returns 302, htmx follows it and swaps the whole login page into `#notification-bell-count`.
  - Rule broken: `frontend.md:138` says a polled view must return `HX-Redirect`, as `backup/views.py:475-479` does.
  - Fix: use the same `is_authenticated` check and 204 + `HX-Redirect`.

- **R7. Institution admins are authorised for threads they cannot reach**
  - Where: `referral/views.py:232-246`, `templates/referral/patient_referrals_tab.html:58`
  - Trigger: the assigned clinician leaves, is deactivated or changes institution; an admin or colleague tries to pick the referral up.
  - Outcome: the inbox lists only `from_clinician=request.user` / `to_clinician=request.user`, and the patient tab's "View in Inbox" goes to that same personal inbox. `_is_thread_participant` lets an ADMIN view, reply and close, but nothing gives them the link, so an incoming referral can be stranded.
  - Fix: include institution threads in the inbox for `UserType.ADMIN`, and link the tab to the specific thread when the user may open it.

- **R8. An invalid reply is dropped with no message**
  - Where: `referral/views.py:409-448`, `referral/forms.py:86-89`
  - Trigger: a reply of ten spaces passes the browser `minlength` check but is stripped by Django.
  - Outcome: the view falls through to `_thread_panel_response`, which builds a new empty `ReferralReplyForm()`. The error block at `thread_panel.html:122` can never show, and the text is lost. Separately, `min_length` is checked before `sanitize_text_input`, so `<b></b><i></i>` is saved as an empty opinion and flips the status to REPLIED.
  - Test gap: `test_empty_body_reply_does_not_create_message` checks only the row count.
  - Fix: pass the bound form to the panel; recheck length after sanitising.

- **R9. A deleted sender makes the whole thread unopenable**
  - Where: `templates/referral/thread_panel.html:92`
  - Trigger: a user who sent a message is deleted in Django admin (`sender` is `SET_NULL`).
  - Outcome: resolving the filter argument `msg.sender.username` on `None` raises `VariableDoesNotExist`; `handle_view_errors` redirects to the inbox, which htmx swaps into the panel. Both institutions lose the thread.
  - Evidence: `{{ msg.sender.get_full_name|default:msg.sender.username }}`. Sibling templates guard with `{% if ... %}` (`patient_referrals_tab.html:48`).
  - Fix: wrap in `{% if msg.sender %}...{% else %}Unknown{% endif %}`.

- **R10. The snapshot omits problem names and most assessment content, and the panel hides most of the rest**
  - Where: `referral/utils.py:98-135`, `templates/referral/thread_panel.html:39-83`
  - Trigger: refer a patient whose problem is "Seizure disorder" with a blank description.
  - Outcome: the frozen problem is `description: ''`; `Problem.name` (required) is never copied, because `getattr(prob, 'description', str(prob))` always finds the field. DA, CDIC and GPA entries hold only id, date and author. The panel shows assessment counts only, and never the problem list, antenatal/perinatal history or GMA/HINE results that were captured. The form tells the sender "A complete frozen snapshot of this patient's current record will be attached".
  - The receiver has no other source (AD-109), and past snapshots cannot be repaired.
  - Also: the `except Exception: pass` blocks at 136 and 149 silently send a snapshot without problems or attachments.
  - Fix: add `name`, severity and dates for problems and the clinical fields for DA/CDIC/GPA, bump `SNAPSHOT_SCHEMA_VERSION`, render the captured sections, log instead of `pass`.

- **R11. A POST bypasses the clinician-enumeration limits**
  - Where: `referral/forms.py:41-49`, `templates/referral/initiate.html:57-59`
  - Trigger: POST the initiate form for an accessible patient with `to_institution` set to a deactivated institution or the user's own.
  - Outcome: `to_institution` is rejected, but the queryset was already filled from the raw id, so the error page lists every active clinician there with no cap. `get_institution_clinicians` was deliberately restricted to active, non-own institutions and 100 rows. Exposure is names and ids, to a logged-in user.
  - Fix: fill the queryset only if the id is in `self.fields['to_institution'].queryset`.

- **R12. Institutions with over 100 clinicians: the rest cannot be chosen**
  - Where: `referral/views.py:199-210`
  - Trigger: the intended clinician sorts after the 100th by last name.
  - Outcome: the list ends with "Showing first 100" and there is no search or paging.
  - Fix: add a search term, as `problem_analysis_patients` does for Select2.

- **R13. A read-only (GRACE) institution can still send new referrals**
  - Where: `institution/middleware.py:177-181`, `referral/views.py:57-61`
  - Trigger: a user at a GRACE institution POSTs `referral-initiate`.
  - Outcome: accepted. The exemption covers all of `/referral/`, while its stated purpose is "active referrals continue to completion", and the banner says only read access is permitted.
  - Test gap: only closing is tested under GRACE.
  - Fix: reject POST in `referral_initiate` when the sender is in GRACE, or record that new referrals are allowed.

- **R14. Closing by an admin tells the clinician "You closed a referral"**
  - Where: `referral/signals.py:141-151`
  - Trigger: the sending institution's ADMIN closes the referral.
  - Outcome: `from_clinician` gets `You closed a referral to ...`, which is false. Also, both inserts share one `try`: if `to_clinician` is null the first insert fails and the sender's notice is never created.
  - Fix: word it from `changed_by`; create each notification independently and skip missing recipients.

- **R15. The "Referral Inbox" badge counts backup and restore notifications**
  - Where: `referral/views.py:626-631`, `templates/referral/notification_count_badge.html:5-10`
  - Trigger: a recipient has an unread `BACKUP_COMPLETED` notification.
  - Outcome: the sidebar's Referral Inbox item shows a count while the inbox has nothing unread. Opening a thread does not clear it either, since only `ReferralReceived.is_read` changes.
  - Fix: count `REFERRAL_*` types (or unread `ReferralReceived`) for the sidebar; mark a thread's notifications read when it is opened.

- **R16. The closure outcome can never be entered**
  - Where: `referral/models.py:97-100`, `referral/views.py:455-509`
  - Outcome: the field is documented as "added at closure" and the patient tab renders it, but no form or view writes it. Every referral closes without an outcome.
  - Fix: add an outcome field to the close form and write it to both rows, or drop the field.

- **R17. Django admin can edit the "immutable" snapshot and one side's status**
  - Where: `referral/admin.py:5-22`
  - Trigger: an admin-site user saves a `ReferralSent`.
  - Outcome: only `referral_uuid` is read-only, so `snapshot_data`, `status` and messages can be changed on one record, leaving the pair inconsistent.
  - Fix: make snapshot, status, institution and message fields read-only.

- **R18. Inbox threads cannot be opened by keyboard**
  - Where: `templates/referral/inbox.html:29-33`
  - Outcome: each thread is a clickable `<li hx-get>` with no link, button, `tabindex` or role.
  - Fix: wrap the content in a `<button>` or `<a>` carrying the `hx-get`.

- **R19. Two timestamp tests pass even if the code under test is broken**
  - Where: `referral/tests/test_lifecycle.py:172-187`, `referral/tests/test_thread.py:217-231`
  - Evidence: `before = timezone.now() - timedelta(seconds=5)`, but `setUp` created the rows moments earlier, so `updated_at` already exceeds `before` without any update.
  - Fix: first set `updated_at` to a day ago with `.update()`, or compare with the pre-request value.

- **R20. Stale comment about rate limiting**
  - Where: `referral/views.py:167-168`
  - Evidence: "RatelimitMiddleware isn't registered" contradicts `ndas/settings.py:59`.
  - Fix: correct the comment.

## Problem list

- **P1. Active problems are treated as inactive in five templates**
  - Where: `templates/problemlist/view.html:288`, `manager.html:68`, `analysis.html:179`, `_problem_list_section.html:18`, `_problem_row.html:4`
  - Trigger: view any active problem.
  - Outcome: `in` on a string is a substring test and "in**active**" contains "active". Active problems are greyed out like resolved ones, reversing the design in `problem_manager`, and the detail page offers "Reactivate Problem" on an active problem.
  - Evidence: `{% if problem.status in 'resolved,inactive' %}`.
  - Fix: `{% if problem.status == 'resolved' or problem.status == 'inactive' %}`, with a rendering test.

- **P2. Quick status buttons appear to do nothing, and repeat clicks add false audit rows**
  - Where: `templates/problemlist/view.html:260-307`, `problemlist/views.py:405-435`
  - Trigger: click "Mark as Resolved".
  - Outcome: the response goes into a `d-none` table, so the badge, resolved date and buttons stay as they were. The success message appears only on the next page. A second click logs "Status changed from resolved to resolved", because the view never compares old and new status.
  - Fix: return `HX-Refresh: true` (or redirect for non-htmx), and return early when the status is unchanged.

- **P3. Status changes made on the edit form are not in the audit timeline**
  - Where: `problemlist/views.py:192-202`
  - Trigger: change status from active to resolved in Edit Problem.
  - Outcome: no `ProblemAction` is created, though `problem_status_change` creates one and `problem_timeline` says it shows all "status changes".
  - Fix: share one helper that saves and logs in one transaction.

- **P4. Applied date filters vanish from the analysis form**
  - Where: `templates/problemlist/analysis.html:77,84`
  - Trigger: filter by date, then add a status and press Apply again.
  - Outcome: the `date` object renders in display format ("Dec. 25, 2026", or "None"), which `<input type="date">` rejects and shows blank. The second submit drops the range without notice, widening the results and the export that follows.
  - Fix: `value="{{ filters.date_from|date:'Y-m-d' }}"`, same for `date_to`.

- **P5. "Today" is computed in UTC, so early-morning entries are rejected or misdated**
  - Where: `problemlist/forms.py:116,123,129,135`, `problemlist/views.py:411`, `templates/problemlist/add.html:269`, `edit.html:288`
  - Trigger: between 00:00 and 05:30 in the default `Asia/Colombo` zone, enter today's date.
  - Outcome: "Date identified cannot be in the future"; automatic resolved dates and the prefilled date are yesterday's.
  - Evidence: `timezone.now().date()`; `patients/models.py:688` uses `timezone.localdate()`.
  - Fix: `timezone.localdate()` in Python and a local-date string in the two scripts.

- **P6. A hidden resolved date blocks reopening a problem**
  - Where: `problemlist/forms.py:110,119-120,135-159`
  - Trigger: edit a resolved problem, set it to active and give a later identified or onset date.
  - Outcome: `cleaned_data['date_resolved']` is cleared, but later checks use the old local variable. The save fails with "Date resolved should not be earlier than date identified", about a field that is now hidden.
  - Fix: set `date_resolved = None` together with the cleaned value.

- **P7. One control character breaks the Excel export**
  - Where: `problemlist/views.py:705-720`
  - Trigger: a text field contains a vertical tab (`\x0b`, common in text pasted from Word).
  - Outcome: openpyxl raises `IllegalCharacterError` and every export that includes the row returns 500. `sanitize_text_input` collapses only spaces, tabs and newlines, and `escape_excel_formula` checks only the first character.
  - Fix: strip `openpyxl.cell.cell.ILLEGAL_CHARACTERS_RE` in `escape_excel_row`, which covers the other exports that call it.

- **P8. "Recent Actions" on the Add Action page is always empty**
  - Where: `templates/problemlist/action_add.html:130-157`, `problemlist/views.py:504-508`
  - Outcome: the template reads `recent_actions`, which the view never passes, so it says "No previous actions recorded" even when there are some. That can prompt duplicate entries.
  - Fix: pass `problem.actions.select_related('performed_by')[:5]`.

- **P9. Deleting through the confirmation page leaves no audit log**
  - Where: `problemlist/views.py:344-368`
  - Trigger: submit the GET confirmation page (POST).
  - Outcome: the problem and its actions are deleted with no log line and no warning on a wrong password. The DELETE branch logs both.
  - Fix: share the DELETE branch's logging, or remove the legacy path.

- **P10. A non-numeric id returns 500 instead of 404**
  - Where: `problemlist/urls.py:6-19`
  - Trigger: `/problems/view/abc/`.
  - Outcome: `<str:pk>` reaches `get_object_or_404`, which does not catch the ORM's `ValueError`.
  - Fix: use `<int:pk>` / `<int:pid>`.

- **P11. Cross-institution tests miss the endpoints that change data**
  - Where: `institution/tests/test_cross_institution_404.py:61-70`, `problemlist/tests.py`
  - Outcome: only GET of view and edit is tested. Manager, add, delete, status change, timeline, action add and the export have no other-institution test. The code is scoped correctly today, but dropping `institution_scope` from a write endpoint would go unnoticed. Referral thread, reply and close likewise lack a third-institution test.
  - Fix: extend `_urls()` and add POST/DELETE cases that assert nothing changed.

- **P12. The model docstring says user tracking is automatic** `[Claim]`
  - Where: `problemlist/models.py:12-13`
  - Evidence: "User tracking is automatically handled by UserActivityMiddleware" is false (`AGENTS.md`, Known pitfalls).
  - Fix: say that views must set both fields.

## Checked and found sound

- Reply/close race: both paths update Sent then Received inside `atomic()`, excluding CLOSED.
- Tenant scoping of every referral and problem view with `MULTI_INSTITUTION_ENABLED=True`.
- Migrations match the models for the fields reviewed. `makemigrations --check` was not run.
- Backup restore does not replay referral signals: referral models are never restored.

Checked: referral/__init__.py, referral/admin.py, referral/apps.py, referral/forms.py, referral/models.py, referral/signals.py, referral/urls.py, referral/utils.py, referral/views.py, referral/tests/__init__.py, referral/tests/test_enumeration.py, referral/tests/test_inbox.py, referral/tests/test_initiation.py, referral/tests/test_integrity.py, referral/tests/test_lifecycle.py, referral/tests/test_models.py, referral/tests/test_notification_bell.py, referral/tests/test_notification_panel.py, referral/tests/test_notifications.py, referral/tests/test_patient_tab.py, referral/tests/test_resolve_institution.py, referral/tests/test_thread.py, templates/referral/inbox.html, templates/referral/initiate.html, templates/referral/notification_count_badge.html, templates/referral/notification_panel.html, templates/referral/patient_referrals_tab.html, templates/referral/thread_panel.html, referral/migrations/0001_initial.py, referral/migrations/0002_notification_and_more.py, referral/migrations/0003_alter_notification_notification_type.py, referral/migrations/0004_alter_notification_notification_type.py, referral/migrations/__init__.py, problemlist/__init__.py, problemlist/admin.py, problemlist/apps.py, problemlist/forms.py, problemlist/models.py, problemlist/tests.py, problemlist/urls.py, problemlist/views.py, templates/problemlist/_problem_list_section.html, templates/problemlist/_problem_row.html, templates/problemlist/action_add.html, templates/problemlist/add.html, templates/problemlist/analysis.html, templates/problemlist/delete_confirm.html, templates/problemlist/edit.html, templates/problemlist/manager.html, templates/problemlist/timeline.html, templates/problemlist/view.html, problemlist/migrations/0001_initial.py, problemlist/migrations/0002_add_mixin_tracking_fields.py, problemlist/migrations/0003_alter_problemaction_added_by_and_more.py, problemlist/migrations/__init__.py

Key dependencies inspected (relevant parts): institution/middleware.py, institution/managers.py, ndas/custom_codes (custom_methods, error_handlers, delete_helpers, validators), ndas/settings.py, templates/src/navbar.html, templates/patients/partials/patient_view.html, static/js/event-handlers.js, vendored Bootstrap and htmx, backup/restore_apply.py, backup/restore_import.py, backup/views.py, institution/tests/test_cross_institution_404.py, arch-spine-ndas docs.
