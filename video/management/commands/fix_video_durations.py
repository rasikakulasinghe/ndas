"""
Django management command to extract and populate video duration metadata for existing videos.

It reads every video that is not marked as completed. A duration that was guessed
from the file size (stored until December 2026) is corrected, or removed if the
file cannot be read. Safe to run twice.

Usage:
    python manage.py fix_video_durations
    python manage.py fix_video_durations --dry-run
    python manage.py fix_video_durations --verbose
"""

import os

from django.core.management.base import BaseCommand
from django.db.models import Q

from ndas.custom_codes.custom_methods import extract_video_metadata
from video.metadata_jobs import clear_guessed_duration, set_status, store_metadata
from video.models import Video


class Command(BaseCommand):
    help = 'Extract and populate video duration metadata for existing videos'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be updated without making changes',
        )
        parser.add_argument(
            '--verbose',
            action='store_true',
            help='Show detailed output for each video processed',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='Read all videos again and replace their stored values',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        verbose = options['verbose']
        force = options['force']

        videos = Video.objects.exclude(video_file='')
        if force:
            self.stdout.write(f"Processing all {videos.count()} videos (force mode)")
        else:
            videos = videos.filter(
                Q(duration_seconds__isnull=True) | ~Q(processing_status='completed')
            )
            self.stdout.write(f"Processing {videos.count()} videos without confirmed metadata")

        if not videos.exists():
            self.stdout.write(self.style.SUCCESS("No videos need duration extraction!"))
            return

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN MODE - No changes will be made"))

        updated_count = 0
        error_count = 0
        skipped_count = 0

        for video in videos:
            try:
                video_path = video.video_file.path
                if not os.path.exists(video_path):
                    if verbose:
                        self.stdout.write(f"Skipping video {video.id}: File does not exist at {video_path}")
                    skipped_count += 1
                    continue

                metadata = extract_video_metadata(video_path)
                if not metadata:
                    self.stdout.write(
                        self.style.ERROR(f"Failed to extract metadata for video {video.id}: {video.title}")
                    )
                    error_count += 1
                    if not dry_run:
                        clear_guessed_duration(video)
                        set_status(video, 'failed')
                    continue

                if not dry_run and not store_metadata(video, metadata, force=force):
                    self.stdout.write(f"Skipping video {video.id}: its file changed meanwhile")
                    skipped_count += 1
                    continue

                updated_count += 1
                if verbose or dry_run:
                    status = "Would update" if dry_run else "Updated"
                    self.stdout.write(
                        f"{status} video {video.id} ({video.title}): "
                        f"file has duration {metadata.get('duration_seconds')}s, "
                        f"resolution {metadata.get('resolution')}"
                    )

            except Exception as e:
                self.stdout.write(self.style.ERROR(f"Error processing video {video.id}: {e}"))
                error_count += 1

        # Summary
        self.stdout.write("\n" + "=" * 50)
        self.stdout.write("SUMMARY:")

        if dry_run:
            self.stdout.write(f"Videos that would be updated: {updated_count}")
        else:
            self.stdout.write(self.style.SUCCESS(f"Successfully updated: {updated_count} videos"))

        if error_count > 0:
            self.stdout.write(self.style.ERROR(f"Errors encountered: {error_count} videos"))

        if skipped_count > 0:
            self.stdout.write(f"Skipped (file issues): {skipped_count} videos")

        if dry_run and updated_count > 0:
            self.stdout.write(
                self.style.WARNING(f"\nRun without --dry-run to apply these {updated_count} updates.")
            )
