---
title: "NDAS Routes"
status: final
created: "2026-12-24"
updated: "2026-12-26"
code_baseline: "main @ 0219ea7"
---

# NDAS Routes

Companion to the [system architecture](arch-spine-ndas.md). Generated from the live URL configuration and the decorators on each view.

How to read it:

- **Auth** shows only the decorator. `login` means any signed-in user; many views then check role, institution or ownership inside.
- `none` means no auth decorator. `backup_status`, `restore_status_fragment` check sign-in themselves so that HTMX can redirect the whole page. The rest are mostly login, verification and subscription pages.
- **Methods** `any` means the view has no method guard.
- `see note` marks class-based or redirect views without NDAS decorators.
- Routes match in order. `/manager/patient/normal/` must stay above `/manager/patient/<filter_type>/`: `normal` is not a filter name, so the generic route would list every patient. `new/` and `discharged/` must stay below it, where they never run; above it they would redirect to themselves forever.
- The Django admin is at `/admin/` and is not listed. `/admin/login/` (`admin_login` in `users/views.py`) redirects to `user-login`.

## Patients, assessments, attachments, bookmarks, help

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/test-js-fixes/` | `test-js-fixes` | `TemplateView` | see note | any | - |
| `/` | `home` | `dashboard` | login | any | - |
| `/manager/patient/` | `manage-patients` | `patient_manager` | login | GET | - |
| `/manager/patient/normal/` | `manage-patients-diagnosis-normal` | `RedirectView` | see note | any | - |
| `/manager/patient/<str:filter_type>/` | `manage-patients-filtered` | `patient_manager` | login | GET | - |
| `/manager/patient/new/` | `manage-patients-new` | `RedirectView` | see note | any | - |
| `/manager/patient/diagnosed/any/` | `manage-patients-diagnosed-any` | `RedirectView` | see note | any | - |
| `/manager/patient/diagnosed/gma/normal/` | `manage-patients-diagnosed-gma-normal` | `RedirectView` | see note | any | - |
| `/manager/patient/diagnosed/gma/abnormal/` | `manage-patients-diagnosed-gma-abnormal` | `RedirectView` | see note | any | - |
| `/manager/patient/diagnosed/hine/` | `manage-patients-diagnosed-hine` | `RedirectView` | see note | any | - |
| `/manager/patient/diagnosed/da/normal/` | `manage-patients-diagnosed-da-normal` | `RedirectView` | see note | any | - |
| `/manager/patient/diagnosed/da/abnormal/` | `manage-patients-diagnosed-da-abnormal` | `RedirectView` | see note | any | - |
| `/manager/patient/discharged/` | `manage-patients-discharged` | `RedirectView` | see note | any | - |
| `/patient/add/` | `add-patient` | `patient_add` | login | GET/POST | user 10/m; ip 20/m |
| `/patient/view/<int:pk>/` | `view-patient` | `patient_view` | login | GET | - |
| `/patient/edit/<int:pk>/` | `edit-patient` | `patient_edit` | login | GET/POST | user 10/m; ip 20/m |
| `/patient/delete/<int:pk>/` | `delete-patient` | `patient_delete` | login | DELETE | user 5/m; ip 10/m |
| `/search/` | `search-start` | `search_start` | login | any | - |
| `/search/results/` | `search-results` | `search_results` | login | POST | user/ip 10/m |
| `/help/article/` | `help-home` | `help_home` | login | any | - |
| `/help/article/<int:pk>/` | `help-article` | `help_article` | login | any | - |
| `/manager/bookmarks/` | `bookmark-manager` | `bookmark_manager` | login | any | user/ip 10/m |
| `/manager/bookmarks/user/<str:username>/` | `bookmark-manager-user` | `bookmark_manager_user` | login | any | user/ip 10/m |
| `/bookmarks/view/<int:pk>/` | `bookmark-view` | `bookmark_view` | login | any | - |
| `/bookmarks/edit/<int:pk>/` | `bookmark-edit` | `bookmark_edit` | login | GET/POST | user 10/m; ip 20/m |
| `/bookmarks/add/<int:item_id>/<str:bookmark_type>/` | `bookmark-add` | `bookmark_add` | login | GET/POST | user 20/m |
| `/bookmarks/delete/<int:pk>/` | `bookmark-delete` | `bookmark_delete` | login | DELETE | user 5/m; ip 10/m |
| `/attachment/manager/` | `attachment-manager` | `attachment_manager` | login | any | - |
| `/attachment/manager/patient/<int:pid>/` | `attachment-manager-patient` | `attachment_manager_patient` | login | any | - |
| `/attachment/add/<int:pid>/` | `attachment-add` | `attachment_add` | login | any | user 10/m; ip 20/m |
| `/attachment/view/<int:pk>/` | `attachment-view` | `attachment_view` | login | any | - |
| `/attachment/edit/<int:pk>/` | `attachment-edit` | `attachment_edit` | login | any | user 10/m; ip 20/m |
| `/attachment/delete/<int:pk>/` | `attachment-delete` | `attachment_delete` | login | DELETE | user 5/m; ip 10/m |
| `/assessment/add/<int:ptid>/<int:fid>/` | `assessment-add` | `assessment_add` | login | any | user/ip 10/m |
| `/assessment/edit/<int:pk>/` | `assessment-edit` | `assessment_edit` | login | any | user/ip 10/m |
| `/assessment/edit/file/id/<int:pk>/` | `assessment-edit-by-file-id` | `assessment_edit_by_fileid` | login | GET/POST | user/ip 10/m |
| `/assessment/view/<int:pk>/` | `assessment-view` | `assessment_view` | login | any | - |
| `/assessment/view/file/id/<int:file_id>/` | `assessment-view-by-file-id` | `assessment_view_by_fileid` | login | any | - |
| `/manager/assessment/` | `assessment-manager` | `assessment_manager` | login | GET | - |
| `/manager/assessment/recent/` | `assessment-manager-recent` | `assessment_manager` | login | GET | - |
| `/manager/assessment/normal/` | `assessment-manager-normal` | `assessment_manager` | login | GET | - |
| `/manager/assessment/abnormal/` | `assessment-manager-abnormal` | `assessment_manager` | login | GET | - |
| `/manager/assessment/informed/` | `assessment-manager-informed` | `assessment_manager` | login | GET | - |
| `/manager/assessment/not-informed/` | `assessment-manager-not-informed` | `assessment_manager` | login | GET | - |
| `/manager/assessment/patient/<int:pk>/` | `assessment-manager-patient` | `assessment_manager_by_patients` | login | any | - |
| `/assessment/delete/<int:pk>/` | `assessment-delete` | `assessment_delete` | login | DELETE | user 5/m; ip 10/m |
| `/cdic/add/<int:pid>/` | `cdic-assessment-add` | `cdic_assessment_add` | login | any | user 10/m; ip 20/m |
| `/cdic/edit/<int:aid>/` | `cdic-assessment-edit` | `cdic_assessment_edit` | login | any | user 10/m; ip 20/m |
| `/cdic/view/<int:cdic_id>/` | `cdic-assessment-view` | `cdic_assessment_view` | login | any | - |
| `/cdic/manager/` | `cdic-assessment-manager` | `cdic_assessment_manager` | login | any | - |
| `/cdic/manager/patient/<int:pid>/` | `cdic-assessment-manager-patient` | `cdic_assessment_manager_by_patients` | login | any | - |
| `/cdic/delete/<int:aid>/` | `cdic-assessment-delete` | `cdic_assessment_delete` | login | DELETE | user 5/m; ip 10/m |
| `/hine/add/<int:pid>/` | `hine-assessment-add` | `hine_assessment_add` | login | any | user 10/m; ip 20/m |
| `/hine/edit/<int:hine_id>/` | `hine-assessment-edit` | `hine_assessment_edit` | login | any | user 10/m; ip 20/m |
| `/hine/view/<int:hine_id>/` | `hine-assessment-view` | `hine_assessment_view` | login | any | - |
| `/hine/manager/` | `hine-assessment-manager` | `hine_assessment_manager` | login | any | - |
| `/hine/manager/patient/<int:pid>/` | `hine-assessment-manager-patient` | `hine_assessment_manager_by_patients` | login | any | - |
| `/hine/delete/<int:hine_id>/` | `hine-assessment-delete` | `hine_assessment_delete` | login | DELETE | user 5/m; ip 10/m |
| `/da/add/<int:pid>/` | `da-assessment-add` | `da_assessment_add` | login | any | user 10/m; ip 20/m |
| `/da/edit/<int:da_id>/` | `da-assessment-edit` | `da_assessment_edit` | login | any | user 10/m; ip 20/m |
| `/da/view/<int:da_id>/` | `da-assessment-view` | `da_assessment_view` | login | any | - |
| `/da/manager/` | `da-assessment-manager` | `da_assessment_manager` | login | any | - |
| `/da/manager/patient/<int:pid>/` | `da-assessment-manager-patient` | `da_assessment_manager_by_patients` | login | any | - |
| `/da/delete/<int:da_id>/` | `da-assessment-delete` | `da_assessment_delete` | login | DELETE | user 5/m; ip 10/m |
| `/gpa/add/<int:pid>/` | `gpa-add` | `gpa_add` | login | any | user 10/m; ip 20/m |
| `/gpa/edit/<int:gpa_id>/` | `gpa-edit` | `gpa_edit` | login | any | user 10/m; ip 20/m |
| `/gpa/view/<int:gpa_id>/` | `gpa-view` | `gpa_view` | login | any | - |
| `/gpa/manager/` | `gpa-manager` | `gpa_manager` | login | any | - |
| `/gpa/manager/patient/<int:pid>/` | `gpa-manager-patient` | `gpa_manager_by_patient` | login | any | - |
| `/gpa/delete/<int:gpa_id>/` | `gpa-delete` | `gpa_delete` | login | DELETE | user 5/m; ip 10/m |

## Video

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/video/manager/` | `video:manager` | `video_manager` | login | any | - |
| `/video/manager/patient/<int:patient_id>/` | `video:manager-by-patient` | `video_manager_by_patient` | login | any | - |
| `/video/manager/new/` | `video:manager-new-only` | `video_manager_new_only` | login | any | - |
| `/video/add/<int:patient_id>/` | `video:add` | `video_add` | login | any | user 10/m; ip 20/m |
| `/video/view/<int:video_id>/` | `video:view` | `video_view` | login | any | - |
| `/video/edit/<int:video_id>/` | `video:edit` | `video_edit` | login | any | user 10/m; ip 20/m |
| `/video/delete/<int:video_id>/` | `video:delete` | `video_delete` | login | DELETE | user 5/m; ip 10/m |

## Problem list

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/problems/manager/<str:pid>/` | `problem-manager` | `problem_manager` | login | GET | - |
| `/problems/add/<str:pid>/` | `problem-add` | `problem_add` | login | GET/POST | user 10/m; ip 20/m |
| `/problems/view/<str:pk>/` | `problem-view` | `problem_view` | login | GET | - |
| `/problems/edit/<str:pk>/` | `problem-edit` | `problem_edit` | login | GET/POST | user 10/m; ip 20/m |
| `/problems/delete/<str:pk>/` | `problem-delete` | `problem_delete` | login | GET/POST/DELETE | user 5/m; ip 10/m |
| `/problems/status/<str:pk>/` | `problem-status-change` | `problem_status_change` | login | POST | user 10/m; ip 20/m |
| `/problems/timeline/<str:pk>/` | `problem-timeline` | `problem_timeline` | login | GET | - |
| `/problems/action/add/<str:pk>/` | `problem-action-add` | `problem_action_add` | login | GET/POST | user 10/m; ip 20/m |
| `/problems/analysis/` | `problem-analysis` | `problem_analysis` | login | GET | user 30/m |
| `/problems/analysis/patients/` | `problem-analysis-patients` | `problem_analysis_patients` | login | GET | user 120/m |
| `/problems/analysis/export/` | `problem-analysis-export` | `problem_analysis_export` | login | GET | user 5/m |

## Referral and notifications

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/referral/initiate/<int:patient_id>/` | `referral:referral-initiate` | `referral_initiate` | login | GET/POST | user/ip 10/m |
| `/referral/clinicians/` | `referral:get-institution-clinicians` | `get_institution_clinicians` | login | GET | user 30/m |
| `/referral/inbox/` | `referral:referral-inbox` | `referral_inbox` | login | GET | - |
| `/referral/thread/<uuid:referral_uuid>/` | `referral:referral-thread-panel` | `referral_thread_panel` | login | GET | - |
| `/referral/thread/<uuid:referral_uuid>/reply/` | `referral:referral-reply` | `referral_reply` | login | POST | user/ip 10/m |
| `/referral/thread/<uuid:referral_uuid>/close/` | `referral:referral-close` | `referral_close` | login | POST | user/ip 5/m |
| `/referral/patient/<int:patient_id>/referrals/` | `referral:patient-referrals-tab` | `patient_referrals_tab` | login | GET | - |
| `/referral/notifications/count/` | `referral:notification-count` | `notification_count` | login | GET | user/ip 60/m |
| `/referral/notifications/panel/` | `referral:notification-panel` | `notification_panel` | login | GET | - |
| `/referral/notifications/<int:pk>/read/` | `referral:notification-mark-read` | `notification_mark_read` | login | POST | user/ip 10/m |
| `/referral/notifications/mark-all-read/` | `referral:notification-mark-all-read` | `notification_mark_all_read` | login | POST | user/ip 10/m |

## Reports

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/institution/superadmin/reports/export/<str:job_id>/` | `institution:superadmin-export-status` | `export_status` | login | any | user 1200/h |
| `/institution/superadmin/reports/export/<str:job_id>/download/` | `institution:superadmin-export-download` | `export_download` | login | any | user 100/h |
| `/reports/` | `reports:builder` | `report_builder` | login | any | user 10/h |
| `/reports/generate/` | `reports:generate` | `report_builder` | login | any | user 10/h |
| `/reports/history/` | `reports:history` | `report_history` | login | any | - |
| `/reports/export/<str:job_id>/` | `reports:export-status` | `export_status` | login | any | user 1200/h |
| `/reports/export/<str:job_id>/download/` | `reports:export-download` | `export_download` | login | any | user 100/h |
| `/reports/export/<str:job_id>/delete/` | `reports:export-delete` | `export_delete` | login | any | user 50/h |
| `/reports/pdf/patient/<int:patient_id>/` | `reports:pdf-patient` | `download_patient_pdf` | login | any | user 100/h |
| `/reports/pdf/gm/<int:assessment_id>/` | `reports:pdf-gm` | `download_gm_assessment_pdf` | login | any | user 100/h |
| `/reports/pdf/hine/<int:assessment_id>/` | `reports:pdf-hine` | `download_hine_assessment_pdf` | login | any | user 100/h |
| `/reports/pdf/da/<int:assessment_id>/` | `reports:pdf-da` | `download_da_assessment_pdf` | login | any | user 100/h |
| `/reports/pdf/cdic/<int:assessment_id>/` | `reports:pdf-cdic` | `download_cdic_assessment_pdf` | login | any | user 100/h |
| `/reports/pdf/gpa/<int:assessment_id>/` | `reports:pdf-gpa` | `download_gpa_assessment_pdf` | login | any | user 100/h |

## Backup and restore

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/backup/` | `backup:backup-create` | `backup_create` | login | GET/POST | user/ip 10/m |
| `/backup/status/` | `backup:backup-status` | `backup_status` | none | GET | user/ip 30/m |
| `/backup/history/` | `backup:backup-history` | `backup_history` | login | GET | user/ip 30/m |
| `/backup/history/<int:pk>/download/` | `backup:backup-download` | `backup_download` | login | GET | user/ip 30/m |
| `/backup/history/<int:pk>/delete/` | `backup:backup-delete` | `backup_delete` | login | DELETE | user 5/m; ip 10/m |
| `/backup/restore/` | `backup:restore-upload` | `restore_upload` | login | GET/POST | user/ip 10/m |
| `/backup/restore/<int:pk>/` | `backup:restore-status` | `restore_status` | login | GET | user/ip 30/m |
| `/backup/restore/<int:pk>/status/` | `backup:restore-status-fragment` | `restore_status_fragment` | none | GET | user/ip 30/m |
| `/backup/restore/<int:pk>/preview/` | `backup:restore-preview` | `restore_preview` | login | GET | user/ip 30/m |
| `/backup/restore/<int:pk>/confirm/` | `backup:restore-confirm` | `restore_confirm` | login | POST | user/ip 10/m |
| `/backup/restore/<int:pk>/cancel/` | `backup:restore-cancel` | `restore_cancel` | login | POST | user/ip 10/m |
| `/backup/restore/<int:pk>/start/` | `backup:restore-start` | `restore_start` | login | POST | user/ip 5/m |

## Institution and media

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/institution/` | `institution:institution-selector` | `institution_selector` | login | GET | user/ip 10/m |
| `/institution/switch/<int:institution_id>/` | `institution:institution-switch` | `institution_switch` | login | POST | user/ip 10/m |
| `/institution/add/` | `institution:institution-add` | `institution_add` | login | GET/POST | user/ip 10/m |
| `/institution/edit/<int:institution_id>/` | `institution:superadmin-institution-edit` | `superadmin_institution_edit` | login | GET/POST | user/ip 10/m |
| `/institution/superadmin/` | `institution:superadmin-dashboard` | `superadmin_dashboard` | login | GET | user/ip 10/m |
| `/institution/superadmin/reports/` | `institution:superadmin-reports` | `superadmin_reports` | login | GET/POST | user/ip 10/m |
| `/institution/patient-move/<int:patient_id>/` | `institution:superadmin-patient-move` | `superadmin_patient_move` | login | GET/POST | user/ip 10/m |
| `/institution/admin/` | `institution:institution-admin-dashboard` | `institution_admin_dashboard` | login | GET | - |
| `/institution/clinicians/` | `institution:institution-clinician-list` | `institution_clinician_list` | login | GET | - |
| `/institution/clinicians/add/` | `institution:institution-clinician-add` | `institution_clinician_add` | login | GET/POST | user/ip 10/m |
| `/institution/clinicians/<int:user_id>/toggle-status/` | `institution:institution-clinician-toggle-status` | `institution_clinician_toggle_status` | login | POST | user/ip 5/m |
| `/institution/settings/` | `institution:institution-settings` | `institution_settings` | login | GET/POST | user/ip 10/m |
| `/media/<path:path>` | `protected-media` | `protected_media_view` | login | any | - |

## Users, sessions, subscription

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/users/` | `user-login` | `loginPage` | none | any | post:username 5/m; ip 3/m |
| `/users/login/` | `user-login` | `loginPage` | none | any | post:username 5/m; ip 3/m |
| `/users/logout/` | `user-logout` | `logoutPage` | none | POST (GET redirects home) | - |
| `/users/view/<int:pk>/` | `user-view` | `userView` | login | any | - |
| `/users/view-by-username/<str:username>/` | `user-view-by-username` | `userViewByUsername` | login | any | - |
| `/users/edit/<int:pk>/` | `user-edit` | `userEdit` | login | GET/POST | user/ip 10/m |
| `/users/change-password/` | `user-change-password` | `userChangePassword` | login | GET/POST | user/ip 10/m |
| `/users/reset_password/` | `reset-password` | `RateLimitedPasswordResetView` | see note | any | - |
| `/users/reset_password_sent/` | `password_reset_done` | `PasswordResetDoneView` | see note | any | - |
| `/users/reset/<uidb64>/<token>/` | `password_reset_confirm` | `PasswordResetConfirmView` | see note | any | - |
| `/users/reset_password_complete/` | `password_reset_complete` | `PasswordResetCompleteView` | see note | any | - |
| `/users/verify-email/<str:token>/` | `verify-email` | `verify_email` | none | GET | ip 10/m |
| `/users/resend-verification/` | `resend-verification` | `resend_verification_email` | none | POST | ip 3/h; post:email 3/h |
| `/users/send-verification/` | `send-verification` | `send_verification_email_view` | none | any | - |
| `/users/activity/` | `user-activity` | `user_activity` | login | any | - |
| `/users/terminate-session/<int:session_id>/` | `terminate-session` | `terminate_session` | login | POST | - |
| `/users/terminate-all-sessions/` | `terminate-all-sessions` | `terminate_all_sessions` | login | POST | - |
| `/users/api/activity/` | `user-activity-api` | `get_user_activity_api` | none | POST | - |
| `/users/admin/dashboard/` | `admin-dashboard` | `admin_dashboard` | admin_required | any | - |
| `/users/admin/users/` | `admin-user-list` | `admin_user_list` | admin_required | any | - |
| `/users/admin/users/add/` | `admin-user-add` | `admin_user_add` | admin_required | any | user 10/m; ip 20/m |
| `/users/admin/users/<int:pk>/edit/` | `admin-user-edit` | `admin_user_edit` | admin_required | any | user 10/m; ip 20/m |
| `/users/admin/users/<int:pk>/delete/` | `admin-user-delete` | `admin_user_delete` | admin_required | DELETE | user 5/m; ip 10/m |
| `/users/admin/users/<int:pk>/toggle-status/` | `admin-user-toggle-status` | `admin_user_toggle_status` | admin_required | POST | - |
| `/users/admin/users/<int:pk>/activity/` | `admin-user-activity` | `admin_user_activity` | admin_required | any | - |
| `/users/admin/activity-logs/` | `admin-activity-logs` | `admin_activity_logs` | admin_required | any | - |
| `/users/contact-developer/` | `developer-contact` | `developerContacts` | none | any | - |
| `/users/subscription/` | `subscription-detail` | `subscription_detail` | login | any | - |
| `/users/subscription/info/` | `subscription-info` | `subscription_info` | none | any | - |
| `/users/subscription/update/` | `subscription-update` | `subscription_update` | login | any | - |

## Third-party

| URL | Name | View | Auth | Methods | Rate limits |
|---|---|---|---|---|---|
| `/djrichtextfield/init.js` | `djrichtextfield_init` | `InitView` | see note | any | - |
