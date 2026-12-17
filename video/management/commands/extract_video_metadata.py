"""
Fill one video's duration and resolution (ADV-23). Launched detached after an
upload by `video.metadata_jobs`; safe to run by hand or twice.
"""
import logging
import os

from django.core.management.base import BaseCommand, CommandError

from ndas.custom_codes.custom_methods import extract_video_metadata, simple_video_duration_estimate
from video.models import Video

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Extract duration and resolution for one video."

    def add_arguments(self, parser):
        parser.add_argument('video_id', type=int)

    def handle(self, *args, **options):
        video = Video.objects.filter(pk=options['video_id']).first()
        if video is None:
            raise CommandError(f"Video {options['video_id']} does not exist.")
        if not video.video_file:
            return
        try:
            path = video.video_file.path
        except (ValueError, NotImplementedError):
            return
        if not os.path.exists(path):
            logger.warning("Video %s: file missing, no metadata extracted.", video.pk)
            return

        metadata = extract_video_metadata(path) or simple_video_duration_estimate(path)
        if not metadata:
            logger.warning("Video %s: no metadata could be extracted.", video.pk)
            return

        fields = []
        if metadata.get('duration_seconds') and not video.duration_seconds:
            video.duration_seconds = metadata['duration_seconds']
            fields.append('duration_seconds')
        if metadata.get('resolution') and not video.resolution:
            video.resolution = metadata['resolution']
            fields.append('resolution')
        if fields:
            video.save(update_fields=fields + ['updated_at'])
            self.stdout.write(self.style.SUCCESS(f"Video {video.pk}: updated {', '.join(fields)}"))
