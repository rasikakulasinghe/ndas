"""
Fill one video's duration and resolution (ADV-23). Launched detached after an
upload by `video.metadata_jobs`; safe to run by hand or twice.
"""
import logging
import os

from django.core.management.base import BaseCommand, CommandError

from ndas.custom_codes.custom_methods import extract_video_metadata
from video.metadata_jobs import set_status, store_metadata
from video.models import Video

logger = logging.getLogger(__name__)

# A patient move or a replacement can change the file while it is being read
ATTEMPTS = 3


class Command(BaseCommand):
    help = "Extract duration and resolution for one video."

    def add_arguments(self, parser):
        parser.add_argument('video_id', type=int)

    def handle(self, *args, **options):
        for _attempt in range(ATTEMPTS):
            video = Video.objects.filter(pk=options['video_id']).first()
            if video is None:
                raise CommandError(f"Video {options['video_id']} does not exist.")
            if not video.video_file:
                return
            if self.process(video):
                return
        logger.warning("Video %s: the file kept changing, no metadata stored.", options['video_id'])
        set_status(video, 'failed', any_file=True)

    def process(self, video):
        """Return False if the video got another file in the meantime."""
        try:
            path = video.video_file.path
        except (ValueError, NotImplementedError):
            return True
        if not os.path.exists(path):
            logger.warning("Video %s: file missing, no metadata extracted.", video.pk)
            return set_status(video, 'failed')

        if not set_status(video, 'processing'):
            return False
        metadata = extract_video_metadata(path)
        if not metadata:
            logger.warning("Video %s: no metadata could be extracted.", video.pk)
            return set_status(video, 'failed')

        if not store_metadata(video, metadata):
            return False
        self.stdout.write(self.style.SUCCESS(f"Video {video.pk}: metadata stored"))
        return True
