"""
Delete Helper Utilities
File: ndas/custom_codes/delete_helpers.py
Part of refactor-delete-confirmation change

Centralized helper functions for entity deletion operations across NDAS.
Provides consistent permission checks, business rule validation, and redirect logic.
"""

import os
from typing import Dict, Any, Optional
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import transaction
from django.template.defaultfilters import filesizeformat
from django.utils import timezone

from ndas.custom_codes.choice import BackupJobStatus

User = get_user_model()

# Reverse relations of Patient that hold its assessments.
PATIENT_ASSESSMENT_RELATIONS = (
    'gm_assessments',
    'hine_assessments',
    'developmental_assessments',
    'cdic_records',
    'gpa_assessments',
)


def has_delete_permission(user: User, entity: Any) -> bool:
    """
    Check if user has permission to delete the specified entity.

    Args:
        user: The user attempting the deletion
        entity: The entity to be deleted

    Returns:
        bool: True if user has delete permission, False otherwise

    Business Rules:
        - Superusers can delete any entity
        - Everyone else can delete the records they added (added_by field).
          `is_staff` does not count: it only opens Django admin. The caller
          looks the record up within the requester's institution.
        - Bookmarks are the exception: ownership is the 'owner' field, not
          'added_by' — checked before the generic added_by branch so a user
          who merely added_by a bookmark they don't own is not granted
          delete rights by falling through to the generic check.
    """
    if not user or not user.is_authenticated:
        return False

    # Superusers can delete everything
    if user.is_superuser:
        return True

    # Bookmarks use an 'owner' field (not 'added_by') as their documented
    # ownership field — any user may delete only bookmarks they own. Checked
    # first so this entity type never falls through to the generic
    # added_by branch below, which would use the wrong field for it.
    if entity.__class__.__name__ == 'Bookmark':
        return getattr(entity, 'owner', None) == user

    return getattr(entity, 'added_by', None) == user


def validate_can_delete(entity: Any) -> Dict[str, Any]:
    """
    Check business rules to determine if entity can be deleted.

    Args:
        entity: The entity to be deleted

    Returns:
        dict: {
            'can_delete': bool,
            'reason': str  # Empty if can_delete is True, otherwise explanation
        }

    Business Rules:
        - Videos cannot be deleted if referenced in assessments
        - Patients with related records show warning but can be deleted (cascade)
        - Add more entity-specific rules as needed
    """
    entity_type = entity.__class__.__name__

    # Check video-specific rules
    if entity_type == 'Video':
        # Import here to avoid circular imports
        from patients.models import GMAssessment

        assessment_count = GMAssessment.objects.filter(video_file=entity).count()
        if assessment_count > 0:
            return {
                'can_delete': False,
                'reason': f"Cannot delete video that is used in {assessment_count} assessment(s). "
                         f"Please remove the video from assessments first."
            }

    # Check user-specific rules (prevent deleting own account)
    if entity_type == 'CustomUser' or entity_type == 'User':
        # This check is handled in the view itself
        # Just ensure it's documented here
        pass

    # All checks passed
    return {
        'can_delete': True,
        'reason': ''
    }


def delete_patient(patient: Any) -> None:
    """
    Delete a patient together with every bookmark of the patient and its records.

    Bookmarks point to a type and an id, not to a foreign key, so the database
    does not remove them with the patient.
    """
    from patients.models import Bookmark

    with transaction.atomic():
        for bookmark_type, (app_label, model_name) in Bookmark.MODEL_MAPPING.items():
            if bookmark_type == 'Patient':
                ids = [patient.pk]
            else:
                model = apps.get_model(app_label, model_name)
                ids = model._base_manager.filter(patient=patient).values('pk')
            Bookmark.objects.filter(bookmark_type=bookmark_type, object_id__in=ids).delete()
        patient.delete()


def get_entity_display_name(entity: Any) -> str:
    """
    Get human-readable display name for an entity.

    Args:
        entity: The entity to get name for

    Returns:
        str: Display name suitable for showing to users

    Name Priority:
        1. baby_name (for patients)
        2. title (for general records)
        3. username (for users)
        4. name field
        5. Primary key as fallback
    """
    # Try common name fields in priority order
    name_fields = ['baby_name', 'title', 'username', 'name', 'file_name', 'filename']

    for field in name_fields:
        if hasattr(entity, field):
            value = getattr(entity, field)
            if value:
                return str(value)

    # Fallback to string representation or PK
    try:
        str_repr = str(entity)
        if str_repr and str_repr != f"{entity.__class__.__name__} object":
            return str_repr
    except Exception:
        pass

    # Last resort: primary key
    return f"ID: {entity.pk}"


def get_redirect_url(entity_type: str, patient_id: int = None) -> str:
    """
    Get appropriate redirect URL after successful deletion.

    Args:
        entity_type: The class name of the deleted entity
        patient_id: Optional patient ID for patient-specific entities (like Problem)

    Returns:
        str: URL path to redirect to (usually the manager/list page)

    Redirect Mapping:
        - Patient → patient manager
        - Video → video manager
        - Assessments → patient view (since they're patient-specific)
        - Attachments → patient view
        - Bookmarks → patient manager
        - Problem → patient's problem manager (requires patient_id)
        - Users → user admin list
    """
    # Define redirect URL mapping
    redirect_map = {
        'Patient': '/manager/patient/',
        'Video': '/video/manager/',
        'GMAssessment': '/manager/patient/',  # Redirect to patient manager
        'HINEAssessment': '/manager/patient/',
        'CDICRecord': '/manager/patient/',
        'DevelopmentalAssessment': '/manager/patient/',
        'GeneralPaediatricAssessment': '/manager/patient/',
        'Attachment': '/manager/patient/',
        'Bookmark': '/manager/patient/',
        'CustomUser': '/users/admin/users/',
        'User': '/users/admin/users/',
        # Story 3.3 (backup app): back to the backup-history page -- reused
        # institution scoping (`_deletable_jobs_for`), not `added_by`/staff
        # ownership, governs whether a given BackupJob was even reachable
        # here, so this endpoint deliberately has no `has_delete_permission`/
        # `validate_can_delete` branch either (see backup/views.py).
        'BackupJob': '/backup/history/',
    }

    # Handle Problem type with patient_id
    if entity_type == 'Problem' and patient_id:
        return f'/problems/manager/{patient_id}/'

    return redirect_map.get(entity_type, '/')


def get_entity_warning_items(entity: Any) -> list:
    """
    Get warning items specific to entity type for deletion modal.

    Args:
        entity: The entity being deleted

    Returns:
        list: List of warning strings to display

    Warnings Include:
        - Related records that will be cascade deleted
        - Data loss implications
        - Entity-specific cautions
    """
    entity_type = entity.__class__.__name__
    warnings = []

    if entity_type == 'Patient':
        # Count related records
        video_count = entity.videos.count() if hasattr(entity, 'videos') else 0
        assessment_count = sum(getattr(entity, name).count() for name in PATIENT_ASSESSMENT_RELATIONS)
        attachment_count = entity.attachments.count() if hasattr(entity, 'attachments') else 0
        problem_count = entity.problem_list.count() if hasattr(entity, 'problem_list') else 0

        warnings.append("All patient data will be permanently deleted")
        if video_count > 0:
            warnings.append(f"{video_count} associated video(s) will be deleted")
        if assessment_count > 0:
            warnings.append(f"{assessment_count} assessment record(s) will be deleted")
        if attachment_count > 0:
            warnings.append(f"{attachment_count} attachment(s) will be deleted")
        if problem_count > 0:
            warnings.append(f"{problem_count} problem record(s) will be deleted")
        warnings.append("All bookmarks of this patient and its records will be deleted")

    elif entity_type == 'Video':
        warnings.append("Video file will be permanently deleted from storage")
        warnings.append("This action cannot be undone")

    elif 'Assessment' in entity_type or entity_type == 'CDICRecord':
        warnings.append("Assessment data will be permanently lost")
        warnings.append("This will not delete the associated patient or video")

    elif entity_type == 'Attachment':
        warnings.append("File will be permanently deleted from storage")
        warnings.append("This will not delete the associated patient")

    elif entity_type == 'Bookmark':
        warnings.append("Bookmark will be removed from your list")

    elif entity_type == 'Problem':
        # Count related problem actions
        action_count = entity.actions.count() if hasattr(entity, 'actions') else 0
        warnings.append("Problem record will be permanently deleted")
        if action_count > 0:
            warnings.append(f"{action_count} associated action log(s) will be deleted")
        warnings.append("This will not delete the associated patient")

    elif entity_type == 'CustomUser' or entity_type == 'User':
        warnings.append("User account will be deactivated (soft delete)")
        warnings.append("User will not be able to log in")
        warnings.append("Historical records will be preserved for audit trail")

    elif entity_type == 'BackupJob':
        warnings.append("The backup archive (.zip) will be permanently deleted from disk")
        warnings.append("This history record will be permanently removed")
        if entity.job_type == 'pre_restore_snapshot':
            warnings.append(
                "This is a pre-restore snapshot -- it cannot be deleted while it is still "
                "backing an active restore"
            )
            # Only a completed snapshot has a usable archive to roll back to.
            if entity.status == BackupJobStatus.COMPLETED:
                warnings.append(
                    "Deleting this snapshot permanently removes the ability to roll back to the "
                    "pre-restore state"
                )

    # Default warning if no specific warnings
    if not warnings:
        warnings.append("This record will be permanently deleted")

    return warnings


def get_entity_detail_items(entity: Any) -> Dict[str, str]:
    """
    Get detail items to display for entity in deletion modal.

    Args:
        entity: The entity being deleted

    Returns:
        dict: Key-value pairs of entity details to display
    """
    entity_type = entity.__class__.__name__
    details = {}

    if entity_type == 'Patient':
        details['Name'] = entity.baby_name or 'Unknown'
        details['BHT Number'] = entity.bht or 'N/A'
        details['Gender'] = entity.get_gender_display() if hasattr(entity, 'get_gender_display') else entity.gender

    elif entity_type == 'Video':
        details['File Name'] = entity.video_file.name if hasattr(entity, 'video_file') else 'Unknown'
        if hasattr(entity, 'patient'):
            details['Patient'] = str(entity.patient)

    elif 'Assessment' in entity_type or entity_type == 'CDICRecord':
        if hasattr(entity, 'patient'):
            details['Patient'] = str(entity.patient)
        if hasattr(entity, 'created_at'):
            details['Date'] = timezone.localtime(entity.created_at).strftime('%Y-%m-%d')

    elif entity_type == 'Attachment':
        if hasattr(entity, 'title'):
            details['Title'] = entity.title
        if entity.attachment:
            details['File'] = os.path.basename(entity.attachment.name)

    elif entity_type == 'Bookmark':
        if hasattr(entity, 'patient'):
            details['Patient'] = str(entity.patient)

    elif entity_type == 'Problem':
        details['Problem'] = entity.name
        if hasattr(entity, 'patient'):
            details['Patient'] = str(entity.patient)
        if hasattr(entity, 'status'):
            details['Status'] = entity.get_status_display() if hasattr(entity, 'get_status_display') else entity.status
        if hasattr(entity, 'date_identified'):
            details['Date Identified'] = entity.date_identified.strftime('%Y-%m-%d')

    elif entity_type == 'CustomUser' or entity_type == 'User':
        details['Username'] = entity.username
        details['Email'] = entity.email or 'N/A'
        details['Full Name'] = entity.get_full_name() if hasattr(entity, 'get_full_name') else 'N/A'

    elif entity_type == 'BackupJob':
        details['Type'] = entity.get_job_type_display() if hasattr(entity, 'get_job_type_display') else entity.job_type
        details['Status'] = entity.get_status_display() if hasattr(entity, 'get_status_display') else entity.status
        # Mirrors backup/templates/backup/manager.html's own Scope column
        # rendering exactly (system/multi/single/none), including the
        # `scope_type == 'multi'` case (missed on the first implementation
        # pass -- a multi-institution backup's delete modal silently showed
        # no Scope line).
        if entity.scope_type == 'system':
            details['Scope'] = 'System-wide'
        elif entity.scope_type == 'multi':
            details['Scope'] = ', '.join(inst.name for inst in entity.scopes.all())
        elif entity.scope:
            details['Scope'] = entity.scope.name
        else:
            # scope_type == 'single' but entity.scope is None -- the
            # institution was deleted (FK is SET_NULL). Mirrors
            # backup/templates/backup/manager.html's own Scope column
            # fallback for this exact state instead of silently omitting
            # the line.
            details['Scope'] = '—'
        # `archive_size_bytes` is a plain attribute `backup_history` sets on
        # each row from the archive on disk (no model field) -- mirrors the
        # history page's own Size column. Absent attribute (caller never
        # measured it) means no Size line, not "unavailable".
        if hasattr(entity, 'archive_size_bytes'):
            if entity.archive_size_bytes is not None:
                details['Size'] = filesizeformat(entity.archive_size_bytes)
            elif entity.status == BackupJobStatus.COMPLETED:
                details['Size'] = 'unavailable'
        if entity.created_at:
            details['Created'] = timezone.localtime(entity.created_at).strftime('%Y-%m-%d %H:%M')

    return details
