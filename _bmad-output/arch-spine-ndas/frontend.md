---
title: "NDAS Frontend Architecture"
status: final
created: "2026-12-24"
updated: "2026-12-26"
code_baseline: "main @ 0219ea7"
---

# NDAS Frontend Architecture

Companion to the [system architecture](arch-spine-ndas.md). `AD-n` numbers refer to its decisions.

## Approach

Django templates render every page. jQuery and Bootstrap provide components, small project scripts add behaviour, and HTMX refreshes a few fragments. There is no Node project, bundler, transpiler or client-side router. A script in `static/js/` runs as written.

## Template hierarchy

```mermaid
flowchart TD
    BP["src/basic_plane.html<br/>head, CSS, scripts, dependency check"]
    BASE["src/base.html<br/>signed-in shell"]
    PUB["Login, password reset,<br/>verification, error pages"]
    PP["src/public_page.html<br/>pages open to visitors"]
    NAV["src/navbar.html"]
    SIDE["src/main_sidebar_menu.html"]
    MSG["src/messages.html"]
    OUT["src/logout_modal.html"]
    OV["superadmin_overlay tag"]
    PAGE["Feature pages<br/>manager, add, edit, view"]
    BP --> BASE
    BP --> PUB
    BP --> PP
    BASE --> PAGE
    BASE -. includes .-> NAV
    BASE -. includes .-> SIDE
    BASE -. includes .-> OV
    BASE -. includes .-> MSG
    BASE -. includes .-> OUT
```

*Solid arrows are `extends`; dotted arrows are includes.*

| Block | Defined in | Use |
|---|---|---|
| `title` | `basic_plane.html` | Page title after "NDAS : " |
| `extra_css`, `extra_js` | `basic_plane.html` | Page-only styles and scripts |
| `body_class`, `mainbody` | `basic_plane.html` | Public pages replace the whole body |
| `content_header` | `base.html` | Page heading, normally with `{% page_header %}` |
| `main_content` | `base.html`, `public_page.html` | Page body |

### Template folders

| Folder | Pages |
|---|---|
| `templates/src/` | Shell, navigation, messages, shared partials |
| `templates/patients/` | Dashboard (`index.html`), list, add, edit, view, search, partials |
| `templates/assessment/`, `hine/`, `develop_assemnt/`, `cdic_record/`, `gpa_record/` | One folder per assessment type, four pages each |
| `templates/video/`, `attachment/`, `bookmark/`, `problemlist/`, `referral/`, `help/`, `print/` | Feature pages |
| `templates/users/`, `institution/` | Accounts, administration, tenancy, emails |
| `backup/templates/backup/`, `reports/templates/reports/` | Kept inside their own apps |

### Shared template tools

| Tool | Purpose |
|---|---|
| `{% page_header accent= title= %}` | Heading card with a right-hand slot |
| `{% delete_modal entity %}`, `{% delete_modal_id %}` | Password-confirmed delete dialog |
| `{% superadmin_overlay %}` | Banner and switcher showing the active institution |
| `{{ value\|rich_text }}` (`rich_text_tags`) | Shows a stored rich-text field as safe HTML |
| `src/form_error.html` | Form error list; needs `with form=...` when the form has another name |
| `src/partials/list_search.html` | Search box of a list; needs `placeholder` and the context of `_list_controls` (`patients/views.py`) |
| `{% querystring page=n %}` (Django) | Page link that keeps the other URL parameters and encodes them; never write `&search={{ ... }}` by hand |
| `src/partials/list_pagination.html` | Page links of a list; needs `page_obj`, `label` and `filter_query` |

The context processor `institution_context` gives every page `active_institution`, `user_type` and `is_superadmin`. Use these, not `request.user.institution`, so pages stay correct when a super admin switches institution.

## Navigation by role

| Menu | Clinician | Institution admin | Super admin |
|---|---|---|---|
| Dashboard, help | yes | yes | yes |
| Patients, assessments, files, analysis | yes | yes | after selecting an institution |
| Backup and history | | yes | after selecting an institution |
| Restore | | | after selecting an institution |
| Reports | | yes | yes |
| Users, activity log | | yes | yes |
| Institution dashboard, settings, clinicians | | yes | |
| Selector, onboarding, network dashboard and reports | | | yes |

Hiding a menu item is not access control; the view must check too.

`main_sidebar_menu.html` marks the current item and opens its group from `request.resolver_match`; no script does this. When you add a page or an item, extend those conditions (`ndas/tests/test_page_shell.py` opens every item).

## JavaScript

`basic_plane.html` loads these on every page, in this order.

| Order | Script | Role |
|---|---|---|
| 1 | jQuery, Bootstrap, AdminLTE, HTMX, Select2, Chart.js, Video.js | Vendored libraries |
| 2 | `videojs-failsafe.js` | Wraps `videojs()` with safety checks |
| 3 | `zoomrotate.js`, `rotate.js` (deferred) | Zoom and rotate controls for video review |
| 4 | `delete-confirmation.js` | `window.DeleteConfirmation`: sends the `DELETE` request |
| 5 | `event-handlers.js` | `window.NDASEventHandlers`: behaviour from `data-*` attributes |
| 6 | `logout-modal.js` | Logout confirmation; the dialog holds the form that posts to `user-logout` |
| 7 | `app-utils.js` (deferred) | `window.NDASUtils`: charts, notifications, form validation, URL helpers |
| 8 | `video-manager.js` (deferred) | `window.NDASVideoManager`: player setup and disposal |
| 9 | `main.js` (deferred) | `window.NDASApp`: starts tooltips, popovers and Select2, also in new HTMX content |

Loaded only where needed: `manager.js` (list pages), `patient-timeline.js` (patient page) and `login.js`.

Buttons declare behaviour with attributes instead of inline handlers:

| Attribute | Behaviour |
|---|---|
| `data-action="back"`, `reload`, `navigate` | Navigation |
| `data-action="jump-page"` | Pagination |
| `data-action="toggle-password"` | Show or hide a password |
| `data-action="logout"` | Logout dialog |
| `data-confirm="message"` | Confirmation on a link, button or form |
| `data-fallback-icon="fa-name"` | Icon in place of an image that does not load |

## Server communication

| Pattern | Used for | Reply |
|---|---|---|
| Full page load or form POST | Almost everything | HTML or redirect |
| HTMX | Fragments listed below | HTML fragment |
| `XMLHttpRequest` | Video, attachment and GMA uploads with progress | JSON |
| `fetch` with `DELETE` | Password-confirmed deletion | JSON |

| HTMX fragment | Trigger |
|---|---|
| Notification count | Page load, every 60 s, and the `notifications-changed` event |
| Notification panel | Click on the bell |
| Patient's referral tab | When scrolled into view |
| Referral thread, reply, close | Click or submit |
| Clinician list for a referral | Institution change, or typing in the name search |
| Problem status | Click |
| Backup and restore status | Every 5 s while a job is active |

Rules for fragments:

- The CSRF cookie is HttpOnly, so scripts cannot read it. Every HTMX POST must sit inside a form that contains `{% csrf_token %}`.
- `NDASApp` starts tooltips, popovers and Select2 in new content only (`htmx:load`), because the notification poll swaps every minute. Other widgets must do so themselves. Select Select2 boxes with `select.select2`: the element that Select2 adds has the class `select2` too.
- HTMX would swap the target of a redirect into the fragment. `UserActivityMiddleware` therefore turns every redirect of an HTMX request into `HX-Redirect`, which moves the whole page.
- Add a polled view to `BACKGROUND_VIEWS` in `users/middleware.py`, or its polls keep an unattended session open. The notification poll reports real use of the page (`X-User-Active`, set in `event-handlers.js`); a script that works for the user for a long time, such as an upload, must dispatch `ndas:activity` on `document`.
- HTMX cannot hear Bootstrap 4 events such as `show.bs.dropdown`, because jQuery raises them. Use a native event.
- Polling must stop when the job ends: render the fragment without its trigger.

## Styling

Vendored CSS loads first, then project CSS.

| File | Scope |
|---|---|
| `custom_css.css`, `social.css` | Global adjustments |
| `ndas-sidebar.css` | Sidebar |
| `delete-confirmation.css` | Delete dialog |
| `patient-timeline.css` | Patient page |
| `login.css`, `auth-pages.css` | Sign-in pages |

Fonts are Source Sans Pro and, on sign-in pages, Poppins. Icons are Font Awesome 6.4 Free. An institution's own logo and name replace the NDAS brand in the sidebar.

## Security rules for pages

- Inline scripts need `nonce="{{ request.csp_nonce }}"` in development as well as production. Without it the script silently does not run.
- Inline event attributes such as `onclick` are blocked. None remain in the templates.
- Inline styles are allowed.
- Scripts, styles and fonts must come from this site. Images may also come from any HTTPS source.
- Frames are not allowed, neither embedding other sites nor being embedded. The one exception is the attachment page, which previews its own PDF: `attachment_view` relaxes `frame-src` to `'self'`, and `protected_media_view` sends PDFs with `X-Frame-Options: SAMEORIGIN`.

## Static delivery

In production, `collectstatic` builds hashed and compressed files and WhiteNoise or the web server delivers them. A missing file then breaks page rendering, so run `collectstatic` on every deploy. In development Django serves `static/` directly.

## Unused files

No template or view refers to these: `src/control_sidebar.html`, `src/error_404.html`, `src/logout_modal_simple.html`, `users/password_reset_done_new.html` and `users/password_reset_sent_new.html`. `src/content_headder.html` is included only inside a comment.
