"""Video metadata extraction outside the request (ADV-23).

`Video.save()` no longer runs ffmpeg/ffprobe (up to 30 s). After an upload the
view starts `manage.py extract_video_metadata <id>` detached; until it finishes
the video simply has no duration. `processing_status` shows how far it got.
`fix_video_durations` backfills any that were missed.

A duration is stored only when it was read from the file, never guessed.
"""
import logging

from django.db import transaction
from django.utils import timezone

from ndas.custom_codes.detached import launch_manage_command
from reports.utils.storage import get_reports_dir
from video.models import Video

logger = logging.getLogger(__name__)


def _update(video, any_file=False, **values):
    """
    Write `values`, unless the row now has another file than `video` has.

    Not save(): that would write back what a user changed in the meantime.
    """
    rows = Video.objects.filter(pk=video.pk)
    if not any_file:
        rows = rows.filter(video_file=video.video_file.name)
    return bool(rows.update(updated_at=timezone.now(), **values))


def set_status(video, status, any_file=False):
    return _update(video, any_file=any_file, processing_status=status)


def _duration_is_guessed(video):
    """
    Until December 2026 a guess from the file size was stored if the file could
    not be read. Reading always gives a resolution too; the guess never did.
    """
    return bool(video.duration_seconds) and not video.resolution


def clear_guessed_duration(video):
    if _duration_is_guessed(video):
        _update(video, duration_seconds=None)


def store_metadata(video, metadata, force=False):
    """
    Store what was read from the file. Values already there are kept, unless
    `force` is set or the duration was guessed.
    """
    values = {'processing_status': 'completed'}
    if _duration_is_guessed(video):
        values['duration_seconds'] = None  # unless the file gives one, below
    if metadata.get('duration_seconds') and (
        force or _duration_is_guessed(video) or not video.duration_seconds
    ):
        values['duration_seconds'] = metadata['duration_seconds']
    if metadata.get('resolution') and (force or not video.resolution):
        values['resolution'] = metadata['resolution']
    return _update(video, **values)


def launch(video_id):
    """Best-effort: a failure is logged and never breaks the upload."""
    try:
        launch_manage_command(
            ['extract_video_metadata', video_id],
            get_reports_dir('jobs') + '/video-metadata.log',
        )
    except OSError:
        logger.exception('Could not start metadata extraction for video %s.', video_id)
        Video.objects.filter(pk=video_id).update(processing_status='failed')


def schedule(video_id):
    """Start extraction once the surrounding transaction (if any) has committed."""
    transaction.on_commit(lambda: launch(video_id))
