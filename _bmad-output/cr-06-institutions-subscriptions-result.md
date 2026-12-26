---
title: "CR-06 Institutions and subscriptions"
ticket: ""
source: "CODE_REVIEW_REPORT.md"
status: built
interactive: true
review: "low"
baseline_revision: "8ce36bd33d7fd4499712517ab5a2d1691eceb70b"
---

# CR-06 Institutions and subscriptions: result

All 12 findings are fixed. Migration `institution.0009` is new: run `manage.py migrate`, then take a new in-app backup, because archives made before a migration cannot be restored after it.

## Decision by the user

F-013: enforce the grace date. The date is the last day of read-only access. Without a date, a grace period does not end.

## Verification & AC Proof

"Context" is `institution/tests/test_subscription_and_context.py`; "Records" is `institution/tests/test_institution_records.py`. The new tests failed on the baseline, except those that guard behaviour that was already right.

| ID | Implementation | Executed test | Observed result |
|---|---|---|---|
| F-013 | `institution/models.py` `current_subscription_status`; `edit.html`; badges and Excel export | Context `GracePeriodEndTest`; Chrome | pass |
| F-053 | `institution/middleware.py` `process_request` | Context `SubscriptionOnInstitutionPagesTest`; Chrome: a GRACE admin's save was refused | pass |
| F-126 | `institution/views.py` `superadmin_patient_move` | Records `test_move_ends_on_a_page_that_opens_and_shows_the_result` | pass |
| F-127 | `institution/forms.py` `LogoUploadMixin` | Records `InstitutionEditTest` | pass |
| F-128 | `institution/middleware.py` `_resolve_institution_context`; `backup/middleware.py` `_institution` | Context `ActiveInstitutionOnInstitutionPagesTest` | pass |
| F-129 | `admin_dashboard.html` | Context `test_admin_dashboard_names_the_hospital_and_links_its_pages`; Chrome | pass |
| F-130 | `institution/forms.py` `is_active` widget | Records `test_active_checkbox_uses_the_class_its_markup_needs`; Chrome: blue with a tick when on, grey when off | pass |
| F-131 | `institution/forms.py` `InstitutionOnboardingForm`; `add.html` | Records `OnboardingFormTest`; Chrome: the suggested slug stops at 50 characters | pass |
| F-132 | `repair_moved_patient_media.py` | Records `RepairMovedMediaTest` | pass |
| F-133 | `institution/models.py` `_keep_institution`; `institution/views.py`; migration 0009 | Records `MoveAndSwitchLogTest`, `test_edits_record_who_made_them` | pass |
| F-199 | six templates in `templates/institution/` | Records `test_messages_appear_once`, `test_move_page_says_the_move_is_immediate`, `test_logo_help_does_not_offer_gif` | pass |
| F-200 | migrations 0002 and 0007 | Records `DefaultInstitutionFilesTest`; real upgrade of a scratch SQLite database with old rows and files | pass; switch time kept, files follow their records |

Full suites: 1,740 Django tests and 15 script tests pass (2 script tests skipped).

## Review

Level `low`, inline by the builder. No separate reviewer.

Fixed during the work:

- With the active institution known on `/institution/` pages, the restore write guard would have checked only that one. A super admin could then have edited another institution during its restore. The guard still checks all of them there.
- The network analytics page showed totals for all institutions under one hospital's name. It now always says "NDAS Network".

## Rulings

- F-200 is fixed although the local database is already migrated, because other databases could not be checked. Migrated databases are not affected.
- Existing slugs longer than 50 characters stay as they are; slugs cannot be changed.

## Known limits

- NOT VERIFIED on PostgreSQL: migrations 0002, 0007 and 0009 ran only on SQLite.
- Log rows whose institution was already deleted cannot get its id or name back.
