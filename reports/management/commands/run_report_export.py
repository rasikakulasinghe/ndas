"""
Run one queued Excel export (ADV-33). Launched detached by
`reports.utils.export_jobs.launch`; writes its own terminal state to the job's
status file. The job's request comes from the spec file, never from arguments.
"""
import logging
import os
from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from institution.models import Institution
from reports.utils import export_jobs as jobs
from reports.utils.excel_generator import ExcelReportGenerator

logger = logging.getLogger(__name__)


def _parse_date(value):
    return date.fromisoformat(value) if value else None


class Command(BaseCommand):
    help = "Run a queued Excel export job."

    def add_arguments(self, parser):
        parser.add_argument('job_id')

    def handle(self, *args, **options):
        job_id = options['job_id']
        spec = jobs.read_spec(job_id)
        status = jobs.read_status(job_id)
        if spec is None or status is None:
            raise CommandError(f'Export job {job_id} does not exist.')
        if status.get('state') != jobs.PENDING:
            self.stdout.write(f"Export job {job_id} is '{status.get('state')}', not pending - nothing to do.")
            return

        jobs.write_status(job_id, jobs.RUNNING)
        try:
            path, metadata, name = self._generate(spec)
            root = os.path.realpath(str(settings.PRIVATE_REPORTS_ROOT))
            rel = os.path.relpath(os.path.realpath(path), root)
            sheets = metadata.get('sheets', {}) if isinstance(metadata, dict) else {}
            jobs.write_status(
                job_id, jobs.DONE, file=rel, download_name=name,
                total_records=(metadata or {}).get('total_records', 0), sheet_count=len(sheets),
            )
        except Exception:
            logger.exception('Export job %s failed.', job_id)
            jobs.write_status(
                job_id, jobs.FAILED,
                message='The export failed. Please try again or contact support.',
            )
            return
        self.stdout.write(self.style.SUCCESS(f'Export job {job_id}: done'))

    def _generate(self, spec):
        from django.utils import timezone
        kind, params = spec['kind'], spec['params']
        generator = ExcelReportGenerator()
        stamp = timezone.now().strftime('%Y%m%d_%H%M%S')
        if kind == jobs.KIND_BUILDER:
            institution = None
            if params.get('institution_id') is not None:
                institution = Institution.objects.get(pk=params['institution_id'])
            path, metadata = generator.generate(
                start_date=_parse_date(params.get('start_date')),
                end_date=_parse_date(params.get('end_date')),
                parameters=params['parameters'],
                institution=institution,
            )
            return path, metadata, f"report_{stamp[:8]}.xlsx"
        if kind == jobs.KIND_PER_INSTITUTION:
            target = Institution.objects.get(pk=params['institution_id'])
            path, metadata = generator.per_institution_aggregate(institution=target)
            return path, metadata, f"ndas_{target.slug}_report_{stamp}.xlsx"
        path, metadata = generator.cross_institution_aggregate()
        return path, metadata, f"ndas_network_report_{stamp}.xlsx"
