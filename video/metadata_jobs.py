"""Video metadata extraction outside the request (ADV-23).

`Video.save()` no longer runs ffprobe/moviepy (up to 30 s). After an upload the
view starts `manage.py extract_video_metadata <id>` detached; until it finishes
the video simply has no duration. `fix_video_durations` backfills any that
were missed.
"""
import logging

from django.db import transaction

from ndas.custom_codes.detached import launch_manage_command
from reports.utils.storage import get_reports_dir

logger = logging.getLogger(__name__)


def launch(video_id):
    """Best-effort: a failure is logged and never breaks the upload."""
    try:
        launch_manage_command(
            ['extract_video_metadata', video_id],
            get_reports_dir('jobs') + '/video-metadata.log',
        )
    except OSError:
        logger.exception('Could not start metadata extraction for video %s.', video_id)


def schedule(video_id):
    """Start extraction once the surrounding transaction (if any) has committed."""
    transaction.on_commit(lambda: launch(video_id))
