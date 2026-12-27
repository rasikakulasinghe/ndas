from django.contrib import admin
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from django.urls import reverse
from ndas.custom_codes.admin_mixins import PatientFileAdmin
from . import metadata_jobs
from .forms import VideoForm
from .models import Video


@admin.register(Video)
class VideoAdmin(PatientFileAdmin):
    form = VideoForm
    file_field = "video_file"

    list_display = [
        "title",
        "patient_link",
        "recorded_on",
        "duration_formatted",
        "file_size_display",
        "created_at",
    ]

    list_filter = [
        "recorded_on",
        "created_at",
        ("patient", admin.RelatedOnlyFieldListFilter),
    ]

    search_fields = [
        "title",
        "patient__baby_name",
        "patient__mother_name",
        "patient__bht",
        "description",
    ]

    readonly_fields = [
        "file_size_bytes",
        "duration_seconds",
        "age_on_recording_display",
        "file_info_display",
        "created_at",
        "updated_at",
        "added_by",
        "last_edit_by",
    ]

    fieldsets = [
        (
            "Basic Information",
            {
                "fields": (
                    "title",
                    "patient",
                    "recorded_on",
                    "description",
                )
            },
        ),
        (
            "Video File",
            {
                "fields": (
                    "video_file",
                    "file_info_display",
                )
            },
        ),
        (
            "Computed Information",
            {
                "classes": ("collapse",),
                "fields": (
                    "age_on_recording_display",
                    "file_size_bytes",
                ),
            },
        ),
        (
            "Audit Trail",
            {
                "classes": ("collapse",),
                "fields": (
                    "created_at",
                    "updated_at",
                    "added_by",
                    "last_edit_by",
                ),
            },
        ),
    ]

    ordering = ["-recorded_on", "-created_at"]
    date_hierarchy = "recorded_on"

    def file_stored(self, obj):
        metadata_jobs.schedule(obj.pk)

    def patient_link(self, obj):
        """Display patient as a clickable link."""
        if obj.patient:
            url = reverse("admin:patients_patient_change", args=[obj.patient.pk])
            return format_html('<a href="{}">{}</a>', url, str(obj.patient))
        return "-"

    patient_link.short_description = "Patient"
    patient_link.admin_order_field = "patient__baby_name"

    def file_size_display(self, obj):
        """Display file size in human readable format."""
        if obj.file_size_mb:
            if obj.file_size_mb > 1000:
                return f"{obj.file_size_mb / 1000:.1f} GB"
            return f"{obj.file_size_mb} MB"
        return "-"

    file_size_display.short_description = "File Size"
    file_size_display.admin_order_field = "file_size_bytes"

    def age_on_recording_display(self, obj):
        """Display patient age at recording time."""
        return obj.age_on_recording or "-"

    age_on_recording_display.short_description = "Age at Recording"

    def file_info_display(self, obj):
        """Display comprehensive file information."""
        if not obj.video_file:
            return "No file uploaded"

        rows = [("File", obj.video_file.name)]
        if obj.file_size_mb:
            rows.append(("Size", self.file_size_display(obj)))
        if obj.duration_seconds:
            rows.append(("Duration", obj.duration_formatted))
        if obj.file_extension:
            rows.append(("Format", obj.file_extension.upper()))
        return format_html_join(mark_safe("<br>"), "<strong>{}:</strong> {}", rows)

    file_info_display.short_description = "File Information"
