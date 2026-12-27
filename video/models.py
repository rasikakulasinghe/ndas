import os
import logging
from datetime import timedelta
from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
from django.core.validators import RegexValidator, MinValueValidator, MaxValueValidator
from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.html import format_html
from ndas.custom_codes.Custom_abstract_class import TimeStampedModel, UserTrackingMixin
from ndas.custom_codes.validators import validate_video_file, validate_recording_date, get_institution_video_path
from ndas.custom_codes.custom_methods import calculate_age_string

from ndas.custom_codes.choice import PROCESSING_STATUS

logger = logging.getLogger(__name__)


def _local_date(value):
    """Date of a datetime in the current time zone (not the UTC date)."""
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.date()


class VideoQuerySet(models.QuerySet):
    """Custom queryset for Video model with performance optimizations"""

    def with_assessment_status(self):
        """Annotate videos with assessment status to avoid N+1 queries"""
        from patients.models import GMAssessment
        return self.annotate(
            is_assessed=models.Exists(
                GMAssessment.objects.filter(video_file=models.OuterRef('pk'))
            )
        )

    def new_videos_only(self):
        """Return only videos not used in assessments"""
        from patients.models import GMAssessment
        assessed_video_ids = GMAssessment.objects.values_list('video_file_id', flat=True)
        return self.exclude(id__in=assessed_video_ids)

    def assessed_videos_only(self):
        """Return only videos used in assessments"""
        from patients.models import GMAssessment
        assessed_video_ids = GMAssessment.objects.values_list('video_file_id', flat=True)
        return self.filter(id__in=assessed_video_ids)


class VideoManager(models.Manager):
    """Custom manager for Video model"""

    def get_queryset(self):
        return VideoQuerySet(self.model, using=self._db)

    def with_assessment_status(self):
        return self.get_queryset().with_assessment_status()

    def new_videos_only(self):
        return self.get_queryset().new_videos_only()

    def assessed_videos_only(self):
        return self.get_queryset().assessed_videos_only()


class Video(TimeStampedModel, UserTrackingMixin):

    objects = VideoManager()

    video_file = models.FileField(
        upload_to=get_institution_video_path,
        verbose_name=_("Video File"),
        help_text=_("Upload the video file here"),
        validators=[validate_video_file],
        db_index=True,
    )

    title = models.CharField(
        max_length=200,
        verbose_name=_("Video Title"),
        help_text=_("Descriptive title for the video (max 200 characters)"),
        validators=[
            RegexValidator(
                regex=r"^[a-zA-Z0-9\s\-_\.]+$",
                message=_(
                    "Title can only contain letters, numbers, spaces, hyphens, underscores, and dots."
                ),
            )
        ],
        db_index=True,  # Index for faster search
    )

    # Patient relationship
    patient = models.ForeignKey(
        "patients.Patient",
        on_delete=models.CASCADE,
        related_name="videos",  # Shorter, more intuitive name
        verbose_name=_("Patient"),
        help_text=_("Patient associated with this video"),
        db_index=True,
    )

    recorded_on = models.DateTimeField(
        verbose_name=_("Recorded On"),
        help_text=_("Date and time when the video was recorded"),
        validators=[validate_recording_date],
        db_index=True,  # Index for filtering/sorting
    )

    description = models.TextField(
        blank=True,
        verbose_name=_("Description"),
        help_text=_("Detailed description of the video content"),
    )
    
    # Video metadata fields
    duration_seconds = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Duration (seconds)"),
        help_text=_("Video duration in seconds"),
        validators=[MaxValueValidator(14400)],  # 4 hours max
    )
    
    file_size_bytes = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        verbose_name=_("File Size (bytes)"),
        help_text=_("File size in bytes"),
    )

    processing_status = models.CharField(
        max_length=20,
        choices=PROCESSING_STATUS,
        default='pending',
        verbose_name=_("Processing Status"),
        help_text=_("Current processing status of the video"),
        db_index=True,
    )

    resolution = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        verbose_name=_("Video Resolution"),
        help_text=_("Video resolution (e.g., 1920x1080)"),
    )
    
    class Meta:
        verbose_name = _("Video")
        verbose_name_plural = _("Videos")
        ordering = ["-recorded_on", "-created_at"]  # Secondary sort by creation time

        # FIX 3.2: Enhanced indexes for common queries
        indexes = [
            models.Index(fields=['patient', '-recorded_on']),
            models.Index(fields=['processing_status'], name='video_processing_status_idx'),
            models.Index(fields=['patient', 'processing_status'], name='video_patient_status_idx'),
        ]

        # Ensure no duplicate videos for same patient at same time
        constraints = [
            models.UniqueConstraint(
                fields=['patient', 'recorded_on', 'title'],
                name='unique_video_per_patient_time_title'
            ),
        ]

    def __str__(self):
        return f"{self.title} - {self.patient} ({self.recorded_on:%Y-%m-%d})"
    
    def get_absolute_url(self):
        return reverse('video:view', kwargs={'video_id': self.pk})
    
    def get_delete_url(self):
        """Get delete URL for this video"""
        return reverse('video:delete', kwargs={'video_id': self.pk})
    
    def clean(self):
        """Custom model validation."""
        super().clean()

        # Validate recording date is not in future - only if patient is already assigned
        # Use patient_id instead of patient to avoid RelatedObjectDoesNotExist error
        if self.recorded_on and self.patient_id:
            try:
                # Access patient only if we have a patient_id
                from patients.models import Patient
                patient = Patient.objects.get(pk=self.patient_id)

                if hasattr(patient, 'dob_tob') and patient.dob_tob:
                    if _local_date(self.recorded_on) < _local_date(patient.dob_tob):
                        raise ValidationError({
                            'recorded_on': _('Recording date cannot be before patient birth date.')
                        })
            except Patient.DoesNotExist:
                # Patient doesn't exist, skip validation
                pass
            except (AttributeError, ValueError):
                # Patient not fully loaded yet, skip this validation
                # It will be validated later when patient is assigned
                pass
    
    def save(self, *args, **kwargs):
        # FIX 1.3: Validate patient exists before any processing
        if self.patient_id and not getattr(self, '_patient_validated', False):
            try:
                from patients.models import Patient
                Patient.objects.get(pk=self.patient_id)
                self._patient_validated = True
            except Patient.DoesNotExist:
                raise ValidationError({'patient': _('Selected patient does not exist.')})

        # An uncommitted file is an upload that super().save() will store
        new_upload = bool(self.video_file) and not self.video_file._committed
        if new_upload and not self._state.adding:
            # These describe the file that is being replaced
            self.file_size_bytes = None
            self.duration_seconds = None
            self.resolution = None
            self.processing_status = 'pending'

        # FIX 1.4: Auto-populate file size if not set
        if self.video_file and not self.file_size_bytes:
            try:
                self.file_size_bytes = self.video_file.size
            except (ValueError, OSError) as e:
                logger.warning(
                    f"Failed to get file size for video {self.title}: {e}",
                    extra={'video_title': self.title}
                )

        # ADV-23: duration/resolution are filled after the upload by
        # `manage.py extract_video_metadata` (see video/metadata_jobs.py), never
        # in the request.

        try:
            self._save_validated(*args, **kwargs)
        except BaseException:
            if new_upload and self.video_file._committed:
                self._discard_stored_file()
            raise

    def _discard_stored_file(self):
        """Remove a file that was stored for a row that could not be saved."""
        name = self.video_file.name
        try:
            self.video_file.close()
            self.video_file.storage.delete(name)
        except Exception:
            logger.exception("Could not remove %s after a failed save", name)

    def _save_validated(self, *args, **kwargs):
        # === PHASE 2: Atomic DB write (validation + save are a single unit) ===
        with transaction.atomic():
            # On PostgreSQL: lock existing record to prevent concurrent metadata overwrites.
            # F5 FIX: .exists() does not acquire a row lock — use .select_for_update().first()
            # which issues SELECT ... FOR UPDATE and holds the lock for the transaction.
            # F14 FIX: use self._state.db instead of hardcoded 'default' to support DB routing.
            if self.pk:
                db_alias = self._state.db or 'default'
                db_engine = settings.DATABASES.get(db_alias, {}).get('ENGINE', '')
                if 'postgresql' in db_engine:
                    Video.objects.using(db_alias).select_for_update().filter(pk=self.pk).first()
            self.clean()
            super().save(*args, **kwargs)

    @property
    def age_on_recording(self):
        dob_tob = getattr(self.patient, 'dob_tob', None)
        if not dob_tob or not self.recorded_on:
            return None

        return calculate_age_string(
            _local_date(dob_tob),
            _local_date(self.recorded_on),
            "medical"
        )
    
    # FIX 1.1: Removed N+1 query methods - use annotations from VideoQuerySet instead
    # Use Video.objects.with_assessment_status() and check 'is_assessed' annotation
    # These methods caused N+1 queries when iterating over video lists

    # Utility methods
    @property
    def file_extension(self):
        """Get the file extension."""
        if self.video_file:
            return os.path.splitext(self.video_file.name)[1].lower()
        return ''
    
    @property
    def file_size_mb(self):
        """Get file size in MB."""
        if self.file_size_bytes:
            return round(self.file_size_bytes / (1024 * 1024), 2)
        return 0
    
    @property
    def duration_formatted(self):
        """Get formatted duration string (HH:MM:SS)."""
        if not self.duration_seconds:
            return "--:--:--"

        hours, remainder = divmod(self.duration_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    def get_resolution_display(self):
        return self.resolution or "Unknown"

    # FIX 1.4: Removed video_count() method - causes N+1 queries
    # Use patient.videos.count() or annotate Patient queryset with Count('videos')
    # in Patient model manager for better performance

    def age_string_recorded(self):
        """Get formatted age string for how long ago the video was recorded."""
        if not self.recorded_on:
            return "Unknown"
        
        return calculate_age_string(
            _local_date(self.recorded_on),
            timezone.localdate(),
            "simple"
        )
    
    def age_string_uploaded(self):
        """Get formatted age string for how long ago the video was uploaded."""
        if not self.created_at:
            return "Unknown"
        
        return calculate_age_string(
            _local_date(self.created_at),
            timezone.localdate(),
            "simple"
        )
