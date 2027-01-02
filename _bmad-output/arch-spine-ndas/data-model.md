---
title: "NDAS Data Model"
status: final
created: "2026-12-24"
updated: "2026-12-26"
code_baseline: "main @ 0219ea7"
---

# NDAS Data Model

Companion to the [system architecture](arch-spine-ndas.md). The field tables were generated from the live Django models.

Every model below, except `CustomUser`, also has `id`, `created_at`, `updated_at`, `added_by` and `last_edit_by`. `CustomUser` has the timestamps but not the two authorship fields, and also has Django's standard groups, permissions and login dates. These shared fields are left out of the tables.

## Clinical entities

```mermaid
erDiagram
    Institution |o--o{ Patient : owns
    Patient }o--o{ IndicationsForGMA : "indicated by"
    Patient ||--o{ Video : has
    Patient ||--o{ GMAssessment : has
    Video ||--o| GMAssessment : "one to one"
    GMAssessment }o--o{ DiagnosisList : concludes
    Patient ||--o{ HINEAssessment : has
    Patient ||--o{ DevelopmentalAssessment : has
    Patient ||--o{ CDICRecord : has
    Patient ||--o{ GeneralPaediatricAssessment : has
    Patient ||--o{ Attachment : has
    Patient ||--o{ Problem : has
    Problem ||--o{ ProblemAction : logs
```

## Tenancy, referral and operations

```mermaid
erDiagram
    Institution |o--o{ CustomUser : employs
    CustomUser ||--o{ UserSession : opens
    CustomUser |o--o{ UserActivityLog : generates
    CustomUser ||--o{ Notification : receives
    CustomUser |o--o{ Bookmark : owns
    Institution |o--o{ ReferralSent : sends
    Institution |o--o{ ReferralReceived : receives
    Patient |o--o{ ReferralSent : "referred in"
    Patient ||--o{ PatientMoveLog : "moved in"
    CustomUser |o--o{ InstitutionSwitchLog : switches
    Institution |o--o{ BackupJob : "single scope"
    Institution }o--o{ BackupJob : "multi scope"
    RestoreUpload |o--o{ BackupJob : "applied by"
    BackupJob |o--o| BackupJob : "safety snapshot"
```

`ReferralSent`, `ReferralReceived` and `ReferralMessage` are joined by the value of `referral_uuid`, not by a foreign key. `Bookmark` points to its target by `bookmark_type` and `object_id`, also without a foreign key.

## What deletion does

| Deleting | Effect |
|---|---|
| Patient | Deletes videos, assessments, attachments, problems and move logs. `ReferralSent.patient` becomes null; its snapshot stays |
| Institution | Refused while it has patients (`PROTECT`). Its users lose their institution and can no longer log in |
| Video | Would delete its GMA, so the delete rule blocks it while one exists |
| User | Records stay; authorship becomes null. Sessions, activity log, notifications and bookmarks are deleted |
| Any record with a file | `django-cleanup` removes the file |

## State machines

| Entity | States |
|---|---|
| Referral | `PENDING` → `REPLIED` → `CLOSED`; may close from either earlier state |
| Institution subscription | `ACTIVE`, `GRACE` (read-only), `EXPIRED` (locked out). `GRACE` counts as `EXPIRED` after `grace_period_end` |
| BackupJob | `pending` → `running` → `completed` or `failed` |
| RestoreUpload | `validating` → `validated` → `confirmed` → `applying` → `applied`; or `rejected` or `failed`. A restore that failed without changing data returns to `confirmed` |
| Problem | `active`, `chronic`, `inactive`, `resolved`, in any order |
| Report export (JSON file, not a model) | `pending` → `running` → `done` or `failed` |

## Rules the tables do not show

- `bht`, `nnc_no`, `ptc_no`, `pc_no` and `pin` are each unique within an institution. A second constraint covers patients with no institution.
- Gestation is 20 to 44 weeks, in the validator and in the choice list.
- A birth date cannot move past the patient's earliest dated record. `Patient.save()` recalculates the stored developmental results when it changes.
- Admission, discharge and problems are optional. Neither date can be in the future or before the day of birth, and discharge cannot be before admission.
- Birth weight is 200 to 8000 g; APGAR 0 to 10; HINE 0 to 78.
- `User.save()` sets `user_type` to `SUPERADMIN` for superusers. Removing superuser status sets `SUPERADMIN` back to `USER`. `QuerySet.update()` skips both.
- `Subscription` is one global record (`GLOBAL_PK`), used only when multi-institution mode is off. Old databases can hold more rows from the former per-user subscriptions: Django admin hides them and `save()` refuses them.

## Field reference

### App `patients`

#### Patient

| Field | Type | Null | Rules |
|---|---|---|---|
| `bht` | Char(20) | yes | indexed |
| `nnc_no` | Char(20) | yes | indexed |
| `ptc_no` | Char(20) | yes | indexed |
| `pc_no` | Char(20) | yes | indexed |
| `pin` | Char(20) | yes | indexed |
| `disk_no` | Char(20) | yes |  |
| `baby_name` | Char(100) |  | indexed |
| `mother_name` | Char(100) |  | indexed |
| `pog_wks` | PositiveSmallInteger |  | 23 choices |
| `pog_days` | PositiveSmallInteger |  | one of 0, 1, 2, 3, 4, 5, 6 |
| `gender` | Char(8) |  | indexed; one of Male, Female, Undefine |
| `dob_tob` | DateTime |  | indexed |
| `mo_delivery` | Char(35) |  | 9 choices |
| `apgar_1` | PositiveSmallInteger | yes | 11 choices; null means not recorded |
| `apgar_5` | PositiveSmallInteger | yes | 11 choices; null means not recorded |
| `apgar_10` | PositiveSmallInteger | yes | 11 choices; null means not recorded |
| `apgar_unconfirmed` | Boolean |  | 10/10/10 that may be the old form default |
| `resuscitated` | Boolean |  | indexed |
| `resustn_note` | Text | yes |  |
| `birth_weight` | PositiveSmallInteger |  |  |
| `length` | PositiveSmallInteger | yes |  |
| `ofc` | PositiveSmallInteger |  |  |
| `address` | Text | yes |  |
| `tp_mobile` | Char(15) |  |  |
| `tp_lan` | Char(15) | yes |  |
| `moh_area` | Char(255) | yes | indexed |
| `phm_area` | Char(255) | yes | indexed |
| `problems` | Text | yes |  |
| `indecation_for_gma_other` | Text | yes |  |
| `antenatal_hx` | Text | yes |  |
| `intranatal_hx` | Text | yes |  |
| `postnatal_hx` | Text | yes |  |
| `do_admission` | DateTime | yes | indexed |
| `do_discharge` | DateTime | yes | indexed |
| `other_relavent_details` | Text | yes |  |
| `institution` | FK → Institution | yes | PROTECT |
| `indecation_for_gma` | M2M → IndicationsForGMA |  |  |

Composite and named indexes: `(baby_name, mother_name)`, `(dob_tob, gender)`, `(created_at, moh_area)`, `(resuscitated, birth_weight)`.

Constraints: `patient_bht_unique_per_inst`, `patient_bht_unique_no_inst`, `patient_nnc_no_unique_per_inst`, `patient_nnc_no_unique_no_inst`, `patient_ptc_no_unique_per_inst`, `patient_ptc_no_unique_no_inst`, `patient_pc_no_unique_per_inst`, `patient_pc_no_unique_no_inst`, `patient_pin_unique_per_inst`, `patient_pin_unique_no_inst`.

#### GMAssessment

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `video_file` | O2O → Video |  | CASCADE; unique |
| `date_of_assessment` | DateTime |  | indexed |
| `diagnosis_other` | Text | yes |  |
| `diagnosis_conclusion` | Char(8) |  | indexed; one of NORMAL, ABNORMAL; no default |
| `management_plan` | Text | yes |  |
| `next_assessment_date` | Date | yes | indexed |
| `parent_informed` | Boolean |  |  |
| `diagnosis` | M2M → DiagnosisList |  |  |

Composite and named indexes: `(patient, date_of_assessment)`, `(diagnosis_conclusion, date_of_assessment)`, `(next_assessment_date, parent_informed)`.

#### CDICRecord

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `assessment_date` | Date |  | indexed |
| `assessment` | Text | yes |  |
| `assessment_done_by` | Char(200) | yes | indexed |
| `today_interventions` | Text | yes |  |
| `next_appointment_date` | DateTime | yes | indexed |
| `next_appointment_plan` | Text | yes |  |
| `is_discharged` | Boolean |  | indexed |
| `discharged_by` | Char(200) | yes | indexed |
| `discharge_date` | Date | yes | indexed |
| `discharge_plan` | Text | yes |  |

Composite and named indexes: `(patient, assessment_date)`, `(is_discharged, assessment_date)`, `(next_appointment_date, is_discharged)`, `(assessment_done_by, assessment_date)`.

#### GeneralPaediatricAssessment

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `assessment_date` | DateTime |  | indexed |
| `healthcare_provider` | Char(200) |  | indexed |
| `current_problems` | Text |  |  |
| `physical_examination` | Text |  |  |
| `investigation_summary` | Text |  |  |
| `prescribed_medications` | Text |  |  |
| `next_plan` | Text |  |  |
| `next_assessment_date` | DateTime | yes | indexed |
| `is_discharged` | Boolean |  | indexed |
| `discharged_authorized_by` | FK → CustomUser | yes | SET_NULL |
| `discharge_plan` | Text | yes |  |

Composite and named indexes: `(patient, assessment_date)`, `(is_discharged, assessment_date)`, `(next_assessment_date, is_discharged)`, `(healthcare_provider, assessment_date)`.

#### Attachment

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `title` | Char(200) |  | indexed |
| `attachment` | File(100) |  |  |
| `attachment_type` | Char(10) |  | indexed; one of image, pdf, video, document, other |
| `description` | Text |  |  |
| `file_size` | PositiveBigInteger | yes |  |
| `mime_type` | Char(100) |  |  |
| `original_filename` | Char(255) |  |  |
| `is_sensitive` | Boolean |  | indexed |
| `access_level` | Char(20) |  | indexed; one of restricted, team, department, general |
| `is_scanned` | Boolean |  |  |
| `scan_result` | Char(20) |  | one of pending ("Not Scanned"), clean, infected, error. No scanner sets it; migration `patients.0012` reset the old false `clean` values |

Composite and named indexes: `(patient, -created_at)`, `(attachment_type, -created_at)`, `(added_by, -created_at)`, `(is_sensitive, access_level)`, `(scan_result, is_scanned)`.

#### Bookmark

| Field | Type | Null | Rules |
|---|---|---|---|
| `title` | Char(200) |  | indexed |
| `bookmark_type` | Char(20) |  | indexed; one of Patient, Video, GMA, HINE, Attachment, DA, CDICR, GPA |
| `object_id` | PositiveInteger |  | indexed |
| `description` | Text | yes |  |
| `owner` | FK → CustomUser | yes | CASCADE |
| `is_public` | Boolean |  | indexed |
| `tags` | Char(500) |  |  |
| `priority` | Char(10) |  | indexed; one of low, normal, high, urgent |

Composite and named indexes: `(owner, -created_at)`, `(bookmark_type, object_id)`, `(is_public, priority)`, `(title, bookmark_type)`.

#### IndicationsForGMA

| Field | Type | Null | Rules |
|---|---|---|---|
| `title` | Char(75) |  | unique; indexed |
| `level` | Char(6) |  | indexed; one of High, Medium, Low |
| `description` | Text | yes |  |

Composite and named indexes: `(title)`, `(level)`.

#### DiagnosisList

| Field | Type | Null | Rules |
|---|---|---|---|
| `abr` | Char(6) |  | unique; indexed |
| `title` | Char(255) |  | indexed |
| `description` | Text |  |  |

Composite and named indexes: `(title)`, `(abr)`.

#### Help

| Field | Type | Null | Rules |
|---|---|---|---|
| `title` | Char(200) |  | unique; indexed |
| `description` | Text | yes |  |
| `video_1` | File(100) | yes |  |
| `video_2` | File(100) | yes |  |
| `is_active` | Boolean |  | indexed |
| `display_order` | PositiveInteger |  | indexed |

Composite and named indexes: `(is_active, display_order)`, `(title)`.

#### HINEAssessment

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `date_of_assessment` | DateTime |  | indexed |
| `score` | PositiveSmallInteger |  | indexed |
| `assessment_done_by` | Char(200) |  | indexed |
| `comment` | Text | yes |  |

Composite and named indexes: `(patient, -date_of_assessment)`, `(score, date_of_assessment)`, `(assessment_done_by)`.

#### DevelopmentalAssessment

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `date_of_assessment` | DateTime |  | indexed |
| `gm_age_from` | PositiveSmallInteger | yes |  |
| `gm_age_to` | PositiveSmallInteger | yes |  |
| `gm_details` | Text | yes |  |
| `fmv_age_from` | PositiveSmallInteger | yes |  |
| `fmv_age_to` | PositiveSmallInteger | yes |  |
| `fmv_details` | Text | yes |  |
| `hsl_age_from` | PositiveSmallInteger | yes |  |
| `hsl_age_to` | PositiveSmallInteger | yes |  |
| `hsl_details` | Text | yes |  |
| `seb_age_from` | PositiveSmallInteger | yes |  |
| `seb_age_to` | PositiveSmallInteger | yes |  |
| `seb_details` | Text | yes |  |
| `assessment_done_by` | Char(200) |  | indexed |
| `comment` | Text | yes |  |
| `is_dx_normal` | Boolean | yes | indexed; computed on save; null means incomplete |

Composite and named indexes: `(patient, -date_of_assessment)`, `(is_dx_normal, date_of_assessment)`, `(assessment_done_by)`.

### App `video`

#### Video

| Field | Type | Null | Rules |
|---|---|---|---|
| `video_file` | File(100) |  | indexed |
| `title` | Char(200) |  | indexed |
| `patient` | FK → Patient |  | CASCADE |
| `recorded_on` | DateTime |  | indexed |
| `description` | Text |  |  |
| `duration_seconds` | PositiveInteger | yes |  |
| `file_size_bytes` | PositiveBigInteger | yes |  |
| `processing_status` | Char(20) |  | indexed; one of pending, uploading, processing, completed, failed |
| `resolution` | Char(20) | yes |  |

Composite and named indexes: `(patient, -recorded_on)`, `(processing_status)`, `(patient, processing_status)`.

Constraints: `unique_video_per_patient_time_title`.

### App `problemlist`

#### Problem

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `name` | Char(255) |  | indexed |
| `description` | Text |  |  |
| `date_of_onset` | Date | yes |  |
| `date_identified` | Date |  | indexed |
| `status` | Char(20) |  | indexed; one of active, resolved, chronic, inactive |
| `severity` | Char(20) | yes | one of mild, moderate, severe, life_threatening |
| `date_resolved` | Date | yes |  |
| `action_taken` | Text |  |  |
| `outcome` | Text |  |  |
| `comments` | Text |  |  |

Composite and named indexes: `(patient, status)`.

#### ProblemAction

| Field | Type | Null | Rules |
|---|---|---|---|
| `problem` | FK → Problem |  | CASCADE |
| `action` | Text |  |  |
| `date` | DateTime |  |  |
| `performed_by` | FK → CustomUser | yes | SET_NULL |

### App `referral`

#### ReferralSent

| Field | Type | Null | Rules |
|---|---|---|---|
| `from_institution` | FK → Institution | yes | SET_NULL |
| `to_institution` | FK → Institution | yes | SET_NULL |
| `patient` | FK → Patient | yes | SET_NULL |
| `from_clinician` | FK → CustomUser | yes | SET_NULL |
| `to_clinician` | FK → CustomUser | yes | SET_NULL |
| `referral_uuid` | UUID |  | unique; indexed |
| `status` | Char(20) |  | indexed; one of PENDING, REPLIED, CLOSED |
| `initial_message` | Text |  |  |
| `snapshot_data` | JSON |  |  |
| `outcome` | Text |  |  |
| `institution` | FK → Institution | yes | SET_NULL |

Composite and named indexes: `(referral_uuid)`, `(from_institution, status)`, `(to_institution, status)`.

#### ReferralReceived

| Field | Type | Null | Rules |
|---|---|---|---|
| `to_institution` | FK → Institution | yes | SET_NULL |
| `from_institution` | FK → Institution | yes | SET_NULL |
| `patient_name` | Char(200) |  |  |
| `from_clinician_name` | Char(200) |  |  |
| `to_clinician` | FK → CustomUser | yes | SET_NULL |
| `referral_uuid` | UUID |  | indexed |
| `status` | Char(20) |  | indexed; one of PENDING, REPLIED, CLOSED |
| `initial_message` | Text |  |  |
| `snapshot_data` | JSON |  |  |
| `outcome` | Text |  |  |
| `is_read` | Boolean |  | indexed |
| `institution` | FK → Institution | yes | SET_NULL |

Composite and named indexes: `(referral_uuid)`, `(to_institution, status)`.

#### ReferralMessage

| Field | Type | Null | Rules |
|---|---|---|---|
| `referral_uuid` | UUID |  | indexed |
| `sender` | FK → CustomUser | yes | SET_NULL |
| `sender_institution` | FK → Institution | yes | SET_NULL |
| `body` | Text |  |  |
| `message_type` | Char(20) |  | one of OPINION |

#### Notification

| Field | Type | Null | Rules |
|---|---|---|---|
| `recipient` | FK → CustomUser |  | CASCADE |
| `notification_type` | Char(30) |  | indexed; one of REFERRAL_RECEIVED, REFERRAL_REPLIED, REFERRAL_CLOSED, BACKUP_COMPLETED, BACKUP_FAILED, RESTORE_COMPLETED, RESTORE_FAILED |
| `title` | Char(200) |  |  |
| `body` | Text |  |  |
| `link` | Char(500) |  |  |
| `is_read` | Boolean |  | indexed |
| `institution` | FK → Institution |  | CASCADE |

### App `reports`

#### ReportTemplate

| Field | Type | Null | Rules |
|---|---|---|---|
| `name` | Char(200) |  | unique; indexed |
| `description` | Text |  |  |
| `header_text` | Text |  |  |
| `footer_text` | Text |  |  |
| `logo` | Image(100) | yes |  |
| `is_active` | Boolean |  |  |
| `is_default` | Boolean |  |  |

#### ReportConfig

| Field | Type | Null | Rules |
|---|---|---|---|
| `key` | Char(100) |  | unique; indexed |
| `value` | Text |  |  |
| `value_type` | Char(20) |  | one of STRING, INTEGER, BOOLEAN, JSON |
| `description` | Text |  |  |

### App `backup`

#### BackupJob

| Field | Type | Null | Rules |
|---|---|---|---|
| `job_type` | Char(25) |  | indexed; one of backup, restore, pre_restore_snapshot |
| `status` | Char(10) |  | indexed; one of pending, running, completed, failed |
| `progress_pct` | PositiveSmallInteger |  |  |
| `error_message` | Text |  |  |
| `triggered_by` | FK → CustomUser | yes | SET_NULL |
| `scope` | FK → Institution | yes | SET_NULL |
| `trigger_institution` | FK → Institution | yes | SET_NULL |
| `scope_type` | Char(10) |  | indexed; one of single, multi, system |
| `archive_checksum` | Char(64) |  | indexed |
| `date_filter_start` | Date | yes | indexed |
| `date_filter_end` | Date | yes | indexed |
| `restore_upload` | FK → RestoreUpload | yes | SET_NULL |
| `pre_restore_snapshot` | FK → BackupJob | yes | SET_NULL |
| `restore_result` | JSON | yes | import summary of a date-scoped restore; on a snapshot job, the referral links and move history its restore cleared |
| `restore_audit` | JSON | yes |  |
| `scopes` | M2M → Institution |  |  |

Composite and named indexes: `(scope, status)`.

#### RestoreUpload

| Field | Type | Null | Rules |
|---|---|---|---|
| `uploaded_by` | FK → CustomUser | yes | SET_NULL |
| `original_filename` | Char(255) |  |  |
| `size_bytes` | PositiveBigInteger |  |  |
| `archive_sha256` | Char(64) |  | indexed |
| `allow_unverified` | Boolean |  |  |
| `status` | Char(10) |  | indexed; one of validating, validated, confirmed, applying, applied, rejected, failed |
| `progress_pct` | PositiveSmallInteger |  |  |
| `error_code` | Char(40) |  | 17 choices |
| `error_message` | Text |  |  |
| `authenticity` | Char(10) |  | one of verified, unverified |
| `source_job_id` | PositiveInteger | yes |  |
| `manifest_summary` | JSON | yes |  |
| `match_summary` | JSON | yes |  |
| `confirmed_by` | FK → CustomUser | yes | SET_NULL |
| `confirmed_at` | DateTime | yes |  |
| `confirmed_snapshot` | JSON | yes |  |

Constraints: `restore_one_validating_per_user`, `restore_confirmed_has_snapshot`.

### App `institution`

#### Institution

| Field | Type | Null | Rules |
|---|---|---|---|
| `name` | Char(255) |  | unique; indexed |
| `slug` | Slug(100) |  | unique; indexed; new ones at most 50 characters, not `pending` |
| `short_name` | Char(10) |  |  |
| `logo` | Image(100) | yes |  |
| `subscription_status` | Char(20) |  | one of ACTIVE, GRACE, EXPIRED |
| `subscription_start` | Date | yes |  |
| `grace_period_end` | Date | yes | last day of `GRACE`; empty means no end |
| `is_active` | Boolean |  | indexed |
| `created_by` | FK → CustomUser | yes | SET_NULL |

#### PatientMoveLog

| Field | Type | Null | Rules |
|---|---|---|---|
| `patient` | FK → Patient |  | CASCADE |
| `from_institution` | FK → Institution | yes | SET_NULL |
| `to_institution` | FK → Institution | yes | SET_NULL |
| `from_institution_ref`, `to_institution_ref` | Integer | yes | ids that outlive the institution; set by `save()` |
| `from_institution_name`, `to_institution_name` | Char(255) |  | names at the time; set by `save()` |
| `moved_by` | FK → CustomUser | yes | SET_NULL |
| `notes` | Text |  |  |

#### InstitutionSwitchLog

| Field | Type | Null | Rules |
|---|---|---|---|
| `user` | FK → CustomUser | yes | SET_NULL |
| `institution` | FK → Institution | yes | SET_NULL |
| `institution_ref`, `institution_name` | Integer, Char(255) | ref only | outlive the institution; set by `save()` |
| `previous_institution_id` | Integer | yes |  |
| `previous_institution_name` | Char(255) |  |  |
| `ip_address` | GenericIPAddress | yes |  |

Composite and named indexes: `(user, created_at)`.

### App `users`

#### CustomUser

| Field | Type | Null | Rules |
|---|---|---|---|
| `password` | Char(128) |  |  |
| `is_superuser` | Boolean |  |  |
| `username` | Char(150) |  | unique |
| `first_name` | Char(150) |  |  |
| `last_name` | Char(150) |  |  |
| `email` | Email(254) |  |  |
| `is_staff` | Boolean |  |  |
| `is_active` | Boolean |  |  |
| `position` | Char(30) |  | 9 choices |
| `mobile_primary` | Char(15) |  | indexed |
| `mobile_secondary` | Char(15) |  |  |
| `landline_primary` | Char(15) |  |  |
| `landline_secondary` | Char(15) |  |  |
| `home_address` | Text |  |  |
| `station_address` | Text |  |  |
| `last_login_device` | Char(255) |  |  |
| `is_email_verified` | Boolean |  |  |
| `email_verification_token` | Char(64) |  |  |
| `email_verification_sent_at` | DateTime | yes |  |
| `email_verified_at` | DateTime | yes |  |
| `profile_picture` | Image(100) |  |  |
| `additional_notes` | Text |  |  |
| `institution` | FK → Institution | yes | SET_NULL |
| `user_type` | Char(20) |  | indexed; one of USER, ADMIN, SUPERADMIN |

Composite and named indexes: `(position)`, `(created_at)`, `(email_verification_token)`, `(is_email_verified)`.

#### UserActivityLog

| Field | Type | Null | Rules |
|---|---|---|---|
| `user` | FK → CustomUser | yes | CASCADE |
| `login_status` | Char(20) |  | one of success, failed, logout, admin |
| `attempted_username` | Char(150) |  |  |
| `ip_address` | GenericIPAddress |  |  |
| `user_agent` | Text |  |  |
| `browser_name` | Char(100) |  |  |
| `browser_version` | Char(50) |  |  |
| `operating_system` | Char(100) |  |  |
| `device_type` | Char(50) |  |  |
| `device_brand` | Char(100) |  |  |
| `device_model` | Char(100) |  |  |
| `is_mobile` | Boolean |  |  |
| `is_tablet` | Boolean |  |  |
| `is_touch_capable` | Boolean |  |  |
| `is_pc` | Boolean |  |  |
| `is_bot` | Boolean |  |  |
| `country` | Char(100) |  |  |
| `city` | Char(100) |  |  |
| `latitude` | Float | yes |  |
| `longitude` | Float | yes |  |
| `session_key` | Char(40) |  |  |
| `login_timestamp` | DateTime |  |  |
| `logout_timestamp` | DateTime | yes |  |
| `session_duration` | Duration | yes |  |
| `failed_login_reason` | Char(200) |  |  |
| `data_retention_date` | DateTime | yes |  |

Composite and named indexes: `(user, -login_timestamp)`, `(ip_address, -login_timestamp)`, `(login_status, -login_timestamp)`, `(attempted_username, -login_timestamp)`, `(data_retention_date)`.

#### UserSession

| Field | Type | Null | Rules |
|---|---|---|---|
| `user` | FK → CustomUser |  | CASCADE |
| `session_key` | Char(40) |  | unique |
| `ip_address` | GenericIPAddress |  |  |
| `user_agent` | Text |  |  |
| `device_summary` | Char(200) |  |  |
| `last_activity` | DateTime |  |  |
| `is_active` | Boolean |  |  |

Composite and named indexes: `(user, -last_activity)`, `(session_key)`, `(is_active, -last_activity)`.

#### DeveloperContacts

| Field | Type | Null | Rules |
|---|---|---|---|
| `name` | Char(100) |  |  |
| `logo` | Image(100) |  |  |
| `qualifications` | Char(500) |  |  |
| `email` | Email(45) |  |  |
| `mobile_phone` | Char(15) |  |  |
| `landline_phone` | Char(15) |  |  |
| `facebook_url` | URL(200) |  |  |
| `twitter_url` | URL(200) |  |  |
| `linkedin_url` | URL(200) |  |  |
| `whatsapp_number` | Char(15) |  |  |
| `youtube_url` | URL(200) |  |  |
| `website_url` | URL(200) |  |  |

#### Subscription

| Field | Type | Null | Rules |
|---|---|---|---|
| `subscription_type` | Char(10) |  | one of free, commercial |
| `start_date` | Date |  | indexed |
| `duration_days` | PositiveInteger |  |  |
| `billing_amount` | Decimal |  |  |
| `status` | Char(15) |  | indexed; one of active, expired, grace_period |
| `grace_period_days` | PositiveInteger |  |  |
| `notes` | Text |  |  |

Composite and named indexes: `(start_date)`, `(status)`.
