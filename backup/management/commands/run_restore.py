"""
Story 2.3 -- run_restore management command.

Invoked exclusively by `backup/views.py` as a detached OS subprocess:

    manage.py run_restore <job_id>

Drives a `restore` `BackupJob` through running -> completed|failed by calling
`backup.restore_apply.execute_restore` (re-verify the staged archive, take the
pre-restore snapshot, preflight, apply in one transaction, restore media) or,
for a date-scoped archive (Story 2.5, chosen from the confirmed snapshot's
`date_filter.applied`), `backup.restore_import.execute_import` (the additive,
per-patient import). It
is the only writer of the job's status after launch and writes its terminal
state (status + progress) in a single save, then notifies. The job's upload
becomes `applied` on completion; on any failure it returns to `confirmed`
(the transaction made the data unchanged) so the restore can be retried or
cancelled.
"""
import logging

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from backup import restore_apply, restore_audit, restore_import, restore_liveness
from backup.models import BackupJob
from backup.notifications import notify_job_finished
from ndas.custom_codes.choice import BackupJobStatus, BackupJobType

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Run a queued restore job: snapshot the current data, then apply the confirmed archive."

    def add_arguments(self, parser):
        parser.add_argument('job_id', type=int, help='Primary key of the restore BackupJob to run.')

    def _save_terminal(self, job, update_fields, failure_message):
        """The terminal save. If it raises and it carried the audit record, retry
        once without it, so an unstorable audit cannot leave the job 'running'."""
        try:
            job.save(update_fields=update_fields)
            return
        except Exception:
            logger.exception(failure_message, job.id)
        if 'restore_audit' not in update_fields:
            return
        job.restore_audit = None
        try:
            job.save(update_fields=[name for name in update_fields if name != 'restore_audit'])
        except Exception:
            logger.exception("BackupJob %s: the terminal save failed again without the audit record.", job.id)

    def _fail(self, job, message, audit_message=None, date_scoped=False, started_at=None):
        """Terminal failure: one save, the upload back to `confirmed` (or closed,
        when its data was already committed), then notify.
        `audit_message` is the value-free variant of `message` for the audit
        record (Story 2.6), used when `message` quotes data."""
        upload = job.restore_upload
        if upload is not None and restore_liveness.has_committed(upload, job.id):
            snapshot_note = f". {restore_apply.committed_note(job, date_scoped)}"
        elif job.pre_restore_snapshot_id:
            snapshot_note = f" The pre-restore snapshot is job {job.pre_restore_snapshot_id}."
        else:
            snapshot_note = ""
        job.status = BackupJobStatus.FAILED
        job.progress_pct = 0
        job.error_message = f"Restore failed: {message}{snapshot_note}"
        update_fields = ['status', 'progress_pct', 'error_message', 'updated_at']
        audit = restore_audit.record_and_log(
            job, outcome=restore_audit.OUTCOME_FAILED,
            error=f"Restore failed: {audit_message or message}{snapshot_note}",
            date_scoped=date_scoped, started_at=started_at,
        )
        if audit is not None:
            update_fields.append('restore_audit')
        self._save_terminal(job, update_fields, "BackupJob %s: failed to record its failure.")
        if upload is not None:
            restore_apply.close_or_return_upload(upload, job)
        notify_job_finished(job)
        self.stdout.write(self.style.ERROR(f"BackupJob {job.id}: failed - {message}"))

    def handle(self, *args, **options):
        job_id = options['job_id']

        try:
            job = BackupJob.objects.select_related('restore_upload').get(pk=job_id, job_type=BackupJobType.RESTORE)
        except BackupJob.DoesNotExist:
            raise CommandError(f"Restore job {job_id} does not exist.")

        if job.status != BackupJobStatus.PENDING:
            self.stdout.write(self.style.WARNING(
                f"BackupJob {job.id}: status is '{job.status}', not 'pending' - nothing to do."
            ))
            return

        started_at = timezone.now()
        # The branch is chosen solely by the confirmed snapshot's date filter.
        date_scoped = job.restore_upload is not None and restore_apply.is_date_scoped(
            job.restore_upload.confirmed_snapshot
        )
        try:
            job.status = BackupJobStatus.RUNNING
            job.progress_pct = 0
            job.save(update_fields=['status', 'progress_pct', 'updated_at'])
        except Exception as e:
            # A failure here must not leave the job stuck at 'pending' (and the
            # upload stuck at 'applying') with no explanation.
            logger.exception("BackupJob %s: failed to transition to running.", job.id)
            self._fail(
                job, f"could not start the restore job ({type(e).__name__})",
                audit_message=f"could not start the restore job ({type(e).__name__})",
                date_scoped=date_scoped, started_at=started_at,
            )
            return

        self.stdout.write(f"BackupJob {job.id}: restoring upload {job.restore_upload_id} (scope={job.scope_type})")

        def _on_progress(pct):
            try:
                job.progress_pct = min(max(pct, 0), 99)
                job.save(update_fields=['progress_pct', 'updated_at'])
            except Exception:
                logger.exception("BackupJob %s: failed to persist progress update.", job.id)

        try:
            # EDGE-50: a file heartbeat keeps the stale-job sweep off a live
            # restore through a long stage that reports no progress.
            with restore_liveness.Heartbeat(job.restore_upload):
                if date_scoped:
                    result = restore_import.execute_import(job, progress_callback=_on_progress)
                else:
                    result = restore_apply.execute_restore(job, progress_callback=_on_progress)
        except (restore_apply.RestoreError, restore_apply.ExportFormatError) as e:
            logger.warning("BackupJob %s: restore refused or failed: %s", job.id, e.message)
            audit_message = e.audit_message
            if not audit_message and isinstance(e, restore_apply.ExportFormatError):
                # Its message can quote archive data: default to a fixed text.
                audit_message = restore_audit.EXPORT_FORMAT_GENERIC
            self._fail(
                job, e.message, audit_message=audit_message, date_scoped=date_scoped, started_at=started_at,
            )
            return
        except Exception as e:
            logger.exception("BackupJob %s failed during the restore.", job.id)
            # The job message never puts raw exception text (it can quote
            # patient values or filesystem/DB driver text) in front of an
            # admin; the log has it in full.
            self._fail(
                job, f"unexpected error ({type(e).__name__})",
                audit_message=f"unexpected error ({type(e).__name__})",
                date_scoped=date_scoped, started_at=started_at,
            )
            return

        # Terminal success state written as one save (status + progress_pct together).
        job.status = BackupJobStatus.COMPLETED
        job.progress_pct = 100
        update_fields = ['status', 'progress_pct', 'error_message', 'updated_at']
        if date_scoped:
            # Story 2.5: the per-run record the status page and audit trail read.
            job.error_message = result.message
            job.restore_result = result.summary
            update_fields.append('restore_result')
        else:
            job.error_message = restore_apply.format_media_warnings(result.warnings) if result.warnings else ""
        # Story 2.6: the audit record joins the same terminal save (best-effort).
        if restore_audit.record_and_log(
            job, outcome=restore_audit.success_outcome(result), result=result,
            date_scoped=date_scoped, started_at=started_at,
        ) is not None:
            update_fields.append('restore_audit')
        self._save_terminal(
            job, update_fields, "BackupJob %s: restore committed but its terminal state could not be saved.",
        )
        if job.restore_upload is not None:
            restore_apply.mark_applied(job.restore_upload)
        notify_job_finished(job)
        if result.warnings:
            self.stdout.write(self.style.WARNING(
                f"BackupJob {job.id}: restored with {len(result.warnings)} warning(s)"
            ))
        else:
            self.stdout.write(self.style.SUCCESS(f"BackupJob {job.id}: restore completed"))
