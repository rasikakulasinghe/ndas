"""
Refuses clinical writes while a full restore replaces the data they would go to.

A full restore snapshots the current rows, then deletes them and loads the
archive's. A record saved in between would be in neither. `restore_apply` also
stops when the data changed after the snapshot; this keeps that from happening,
and tells the user that the record was not saved.

A date-scoped restore only adds patients, so it blocks nothing.
"""
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from backup import restore_liveness
from backup.job_lock import ACTIVE_STATUSES, resolved_institution_ids
from backup.models import BackupJob
from backup.restore_apply import is_date_scoped
from ndas.custom_codes.choice import BackupJobScopeType, BackupJobType, UserType

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS', 'TRACE')

# Requests that change none of the restored records: login and accounts, the
# restore's own pages, report exports, and a super admin's switch of institution.
EXEMPT_PREFIXES = ('/users/', '/backup/', '/reports/', '/static/', '/media/', '/institution/switch/')

MESSAGE = (
    "Nothing was saved: a restore of this institution's data is running. "
    "Please save again when it has finished."
)


def full_restore_running(institution):
    """Whether a live full restore covers `institution` (None: any institution,
    for pages that can change every institution's data). A restore whose process
    died stops counting after the sweep's own limit, so it cannot keep a
    hospital from saving when the sweep does not run."""
    cutoff = timezone.now() - restore_liveness.STALE_JOB_AFTER
    jobs = (
        BackupJob.objects.filter(job_type=BackupJobType.RESTORE, status__in=ACTIVE_STATUSES)
        .select_related('restore_upload').prefetch_related('scopes')
    )
    for job in jobs:
        upload = job.restore_upload
        if upload is not None and is_date_scoped(upload.confirmed_snapshot):
            continue
        alive = job.updated_at >= cutoff or (
            upload is not None and restore_liveness.heartbeat_is_fresh(upload, cutoff)
        )
        if alive and (
            institution is None
            or job.scope_type == BackupJobScopeType.SYSTEM
            or institution.pk in resolved_institution_ids(job)
        ):
            return True
    return False


class RestoreWriteGuardMiddleware:
    """Must come after `InstitutionContextMiddleware`, which sets `request.institution`."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.method in SAFE_METHODS
            or not request.user.is_authenticated
            or request.path.startswith(EXEMPT_PREFIXES)
            or not full_restore_running(self._institution(request))
        ):
            return self.get_response(request)
        return self._refuse(request)

    @staticmethod
    def _institution(request):
        """The institution this request can change; None for a super admin who has
        selected none, and for a super admin on an `/institution/` page: those
        change any institution, whichever one is active."""
        user = request.user
        if request.path.startswith('/institution/') and (
            user.is_superuser or user.user_type == UserType.SUPERADMIN
        ):
            return None
        institution = getattr(request, 'institution', None)
        if institution is None and not request.user.is_superuser:
            institution = request.user.institution
        return institution

    @staticmethod
    def _refuse(request):
        wants_json = (
            request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or request.content_type == 'application/json'
            or request.headers.get('Accept', '').startswith('application/json')
        )
        if wants_json:
            response = JsonResponse(
                {'success': False, 'error': 'Restore in progress', 'message': MESSAGE}, status=503,
            )
        else:
            response = render(request, 'backup/restore_blocked.html', {'message': MESSAGE}, status=503)
        response['Retry-After'] = '60'
        return response
