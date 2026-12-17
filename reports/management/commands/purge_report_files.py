"""
Delete generated report and export files under PRIVATE_REPORTS_ROOT once they
are older than the retention period (ADV-32).

The files hold patient data and nothing else removes them. A download of a
purged file already answers 404 ("expired"), so deleting is safe.

Run periodically from cron (see DEPLOYMENT.md "Configure Cron Jobs"):

    0 * * * * cd <app root> && <venv>/bin/python manage.py purge_report_files

Never invoked from a request.
"""
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Delete generated report files older than the retention period."

    def add_arguments(self, parser):
        parser.add_argument(
            '--hours', type=float, default=None,
            help="Retention in hours (default: settings.REPORT_FILE_RETENTION_HOURS).",
        )
        parser.add_argument(
            '--dry-run', action='store_true',
            help="List what would be deleted without deleting.",
        )

    def handle(self, *args, **options):
        hours = options['hours']
        if hours is None:
            hours = getattr(settings, 'REPORT_FILE_RETENTION_HOURS', 24)
        if hours <= 0:
            raise CommandError("Retention must be greater than zero hours.")

        root = os.path.realpath(str(settings.PRIVATE_REPORTS_ROOT))
        if not os.path.isdir(root):
            self.stdout.write("No reports folder; nothing to purge.")
            return

        cutoff = time.time() - hours * 3600
        deleted = failed = 0
        # Symlinks are never followed or removed through: only regular files
        # that really live under the root are touched.
        for dirpath, _dirs, files in os.walk(root, followlinks=False):
            for name in files:
                path = os.path.join(dirpath, name)
                try:
                    if os.path.islink(path):
                        continue
                    if os.path.getmtime(path) >= cutoff:
                        continue
                    if options['dry_run']:
                        self.stdout.write(f"Would delete {path}")
                    else:
                        os.remove(path)
                    deleted += 1
                except OSError as exc:
                    failed += 1
                    self.stderr.write(f"Could not delete {name}: {exc}")

        verb = "Would delete" if options['dry_run'] else "Deleted"
        self.stdout.write(f"{verb} {deleted} file(s); {failed} failed.")
