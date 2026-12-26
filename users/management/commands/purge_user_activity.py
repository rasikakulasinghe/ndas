"""
Delete login and activity logs older than 90 days, mark timed-out sessions
inactive, and delete session rows unused for 30 days.

The logs hold IP addresses and device details. `clearsessions` does not touch
these tables.

Run daily from cron (see DEPLOYMENT.md "Configure Cron Jobs"):

    30 4 * * * cd <app root> && <venv>/bin/python manage.py purge_user_activity
"""
from django.core.management.base import BaseCommand

from users.utils import cleanup_user_data


class Command(BaseCommand):
    help = "Delete old activity logs and mark timed-out sessions inactive."

    def handle(self, *args, **options):
        result = cleanup_user_data()
        self.stdout.write(
            f"Deleted {result['deleted_logs']} activity log(s) and "
            f"{result['deleted_sessions']} session row(s); "
            f"marked {result['ended_sessions']} session(s) inactive."
        )
