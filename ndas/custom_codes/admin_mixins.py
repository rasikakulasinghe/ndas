"""
Base classes for Django admin pages of clinical records.

/admin/ is exempt from InstitutionContextMiddleware and does not use the app's
views, so the app's rules on authorship, institution and files are applied here.
"""
import logging

from django.conf import settings
from django.contrib import admin
from django.db import transaction

from ndas.custom_codes.delete_helpers import has_delete_permission

logger = logging.getLogger(__name__)

# Path from a model to its institution, for the choices of a foreign key
_INSTITUTION_PATHS = {
    'institution.institution': 'pk',
    'patients.patient': 'institution',
    'users.customuser': 'institution',
    'video.video': 'patient__institution',
}


class UserTrackingAdmin(admin.ModelAdmin):
    """Records who added and who last changed the record; nobody can type it in."""

    def get_readonly_fields(self, request, obj=None):
        fields = tuple(super().get_readonly_fields(request, obj))
        return fields + tuple(f for f in ('added_by', 'last_edit_by') if f not in fields)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.added_by = request.user
        obj.last_edit_by = request.user
        super().save_model(request, obj, form, change)


class InstitutionRecordAdmin(UserTrackingAdmin):
    """Shows everyone except superusers only the records of their own institution."""

    institution_path = 'patient__institution'

    @staticmethod
    def _limited_to(request):
        """(limited, institution id). A user without an institution sees nothing."""
        limited = settings.MULTI_INSTITUTION_ENABLED and not request.user.is_superuser
        return limited, request.user.institution_id

    def _limit(self, request, queryset, path):
        limited, institution_id = self._limited_to(request)
        if not limited:
            return queryset
        if institution_id is None:
            return queryset.none()
        return queryset.filter(**{path: institution_id})

    def get_queryset(self, request):
        return self._limit(request, super().get_queryset(request), self.institution_path)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        model = db_field.remote_field.model
        path = _INSTITUTION_PATHS.get(model._meta.label_lower)
        if path:
            queryset = kwargs.get('queryset')
            if queryset is None:
                queryset = model._default_manager.all()
            kwargs['queryset'] = self._limit(request, queryset, path)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class PatientFileAdmin(InstitutionRecordAdmin):
    """
    For Video and Attachment. The patient cannot be changed: the file lies in
    the folder of the patient's institution, and an assessment may use it.
    """

    file_field = None

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is None:
            return fields
        fields += ('patient',)
        # As in the app: only the uploader or a superuser replaces the file
        if not has_delete_permission(request.user, obj):
            fields += (self.file_field,)
        return fields

    def has_delete_permission(self, request, obj=None):
        """
        Never here: this would leave the file on disk and, for a video, delete
        the assessment that uses it. The app's own delete page checks both. For
        the same reason a patient with files cannot be deleted in Django admin.
        """
        return False

    def file_stored(self, obj):
        """Called after a new file was saved."""

    def save_model(self, request, obj, form, change):
        from institution.media_move import rehome_if_moved

        new_file = self.file_field in form.changed_data
        old_name = None
        if change and new_file:
            # `obj` already holds the upload; the database still has the old name
            old_name = (
                type(obj)._base_manager.filter(pk=obj.pk)
                .values_list(self.file_field, flat=True).first()
            )
        super().save_model(request, obj, form, change)
        if not new_file:
            return

        stored = getattr(obj, self.file_field)
        rehome_if_moved(obj)
        self.file_stored(obj)
        if old_name and old_name != stored.name:
            storage = stored.storage
            logger.info(
                "File replaced in admin: user=%s, entity=%s, id=%s, old file=%s",
                request.user.username, type(obj).__name__, obj.pk, old_name,
            )
            transaction.on_commit(lambda: storage.delete(old_name), robust=True)
