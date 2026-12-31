from django import forms
from django.conf import settings
from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from ndas.custom_codes.admin_mixins import InstitutionRecordAdmin, PatientFileAdmin, UserTrackingAdmin
from patients.forms import AttachmentkForm, NormalConclusionMixin
from patients.models import (
    Patient,
    GMAssessment,
    DevelopmentalAssessment,
    IndicationsForGMA,
    DiagnosisList,
    Help,
    Bookmark,
    Attachment,
    CDICRecord,
    HINEAssessment,
    GeneralPaediatricAssessment,
)


class PatientAdminForm(forms.ModelForm):
    def _get_validation_exclusions(self):
        """
        Check the identifiers of an existing patient too: they are unique per
        institution, which is read-only there and would be left out.
        """
        exclude = super()._get_validation_exclusions()
        if self.instance.pk and self.instance.institution_id:
            exclude.discard("institution")
        return exclude


class PatientsAdmin(InstitutionRecordAdmin):
    form = PatientAdminForm
    institution_path = "institution"
    list_display = (
        "id",
        "bht",
        "nnc_no",
        "ptc_no",
        "pin",
        "disk_no",
        "baby_name",
        "gender",
        "dob_tob",
        "address",
    )
    ordering = ("-created_at",)
    filter_horizontal = ()
    list_filter = ()
    fieldsets = ()
    readonly_fields = ()
    fields = (
        "institution",
        "bht",
        "nnc_no",
        "ptc_no",
        "pc_no",
        "pin",
        "disk_no",
        "baby_name",
        "mother_name",
        "pog_wks",
        "pog_days",
        "gender",
        "dob_tob",
        "mo_delivery",
        "apgar_1",
        "apgar_5",
        "apgar_10",
        "apgar_unconfirmed",
        "resuscitated",
        "resustn_note",
        "birth_weight",
        "length",
        "ofc",
        "address",
        "tp_mobile",
        "tp_lan",
        "problems",
        "indecation_for_gma",
        "antenatal_hx",
        "postnatal_hx",
        "other_relavent_details",
        "added_by",
        "last_edit_by",
    )

    def get_readonly_fields(self, request, obj=None):
        """The patient move page changes the institution: it also moves the files."""
        fields = super().get_readonly_fields(request, obj)
        return fields + ("institution",) if obj else fields

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "institution":
            # Without an institution no clinician can open the patient
            formfield.required = settings.MULTI_INSTITUTION_ENABLED
        return formfield


class IndicationsForGMAAdmin(UserTrackingAdmin):
    list_display = (
        "id",
        "title",
        "level",
        "description",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = ("level",)
    fieldsets = ()
    readonly_fields = ("added_by", "created_at", "last_edit_by", "updated_at")
    fields = (
        "title",
        "level",
        "description",
    )


class GMAssessmentAdminForm(NormalConclusionMixin, forms.ModelForm):
    def clean(self):
        cleaned_data = super().clean()
        patient, video = cleaned_data.get("patient"), cleaned_data.get("video_file")
        if patient and video and video.patient_id != patient.pk:
            self.add_error("video_file", _("This video belongs to another patient."))
        return cleaned_data


class GMAssessmentAdmin(InstitutionRecordAdmin):
    form = GMAssessmentAdminForm
    list_display = (
        "id",
        "patient",
        "date_of_assessment",
        "diagnosis_conclusion",
        "parent_informed",
        "added_by",
        "created_at",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = (
        "date_of_assessment",
        "parent_informed",
    )
    fieldsets = ()
    readonly_fields = ("last_edit_by", "updated_at", "added_by", "created_at")
    fields = (
        "patient",
        "video_file",
        "date_of_assessment",
        "diagnosis",
        "diagnosis_other",
        "diagnosis_conclusion",
        "management_plan",
        "parent_informed",
        "next_assessment_date",
    )


class HelpAdmin(UserTrackingAdmin):
    list_display = (
        "id",
        "title",
        "description",
        "video_1",
        "video_2",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = ()
    fieldsets = ()
    readonly_fields = ()
    fields = (
        "title",
        "description",
        "video_1",
        "video_2",
    )


class BookmarkAdmin(InstitutionRecordAdmin):
    institution_path = "owner__institution"
    list_display = (
        "id",
        "title",
        "description",
        "bookmark_type",
        "owner",
        "created_at",
        "updated_at",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = ()
    fieldsets = ()
    readonly_fields = ()
    fields = (
        "title",
        "description",
        "bookmark_type",
        "owner",
        "object_id",
    )


class AttachmentAdmin(PatientFileAdmin):
    form = AttachmentkForm
    file_field = "attachment"
    list_display = (
        "id",
        "patient",
        "title",
        "description",
        "attachment_type",
        "added_by",
        "created_at",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = ()
    fieldsets = ()
    readonly_fields = ("attachment_type",)  # follows from the file
    fields = (
        "title",
        "description",
        "attachment",
        "attachment_type",
        "patient",
        "added_by",
    )


class CDICRecordAdmin(InstitutionRecordAdmin):
    list_display = (
        "patient",
        "assessment_date",
        "assessment",
        "assessment_done_by",
        "today_interventions",
        "next_appointment_date",
        "next_appointment_plan",
        "is_discharged",
        "discharged_by",
        "discharge_date",
        "discharge_plan",
        "added_by",
        "created_at",
        "last_edit_by",
        "updated_at",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = ("is_discharged", "assessment_date", "discharge_date")
    fieldsets = ()
    readonly_fields = ("created_at", "updated_at", "added_by", "last_edit_by")
    fields = (
        "patient",
        "assessment_date",
        "assessment",
        "assessment_done_by",
        "today_interventions",
        "next_appointment_date",
        "next_appointment_plan",
        "is_discharged",
        "discharged_by",
        "discharge_date",
        "discharge_plan",
    )


class HINEAssessmentAdmin(InstitutionRecordAdmin):
    list_display = (
        "patient",
        "date_of_assessment",
        "score",
        "assessment_done_by",
        "comment",
        "added_by",
        "created_at",
        "last_edit_by",
        "updated_at",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = ()
    fieldsets = ()
    readonly_fields = ()
    fields = (
        "patient",
        "date_of_assessment",
        "score",
        "assessment_done_by",
        "comment",
        "added_by",
    )


class DevelopmentalAssessmentAdmin(InstitutionRecordAdmin):
    list_display = (
        "patient",
        "date_of_assessment",
        "is_dx_normal",
        "assessment_done_by",
        "comment",
        "added_by",
        "created_at",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    list_filter = ()
    fieldsets = ()
    readonly_fields = ()
    fields = (
        "patient",
        "date_of_assessment",
        "assessment_done_by",
        "gm_age_from",
        "gm_age_to",
        "gm_details",
        "fmv_age_from",
        "fmv_age_to",
        "fmv_details",
        "hsl_age_from",
        "hsl_age_to",
        "hsl_details",
        "seb_age_from",
        "seb_age_to",
        "seb_details",
        "comment",
        "added_by",
    )


class GeneralPaediatricAssessmentAdmin(InstitutionRecordAdmin):
    list_display = (
        "patient",
        "assessment_date",
        "healthcare_provider",
        "is_discharged",
        "next_assessment_date",
        "added_by",
        "created_at",
        "last_edit_by",
        "updated_at",
    )
    ordering = ("-assessment_date", "-id")
    list_filter = ("is_discharged", "assessment_date")
    search_fields = ("patient__baby_name", "healthcare_provider", "current_problems")
    readonly_fields = ("created_at", "updated_at", "added_by", "last_edit_by")

    fieldsets = (
        ("Patient Information", {
            "fields": ("patient",)
        }),
        ("Assessment Details", {
            "fields": (
                "assessment_date",
                "healthcare_provider",
                "current_problems",
                "physical_examination",
                "investigation_summary",
                "prescribed_medications",
                "next_plan",
            )
        }),
        ("Follow-up Planning", {
            "fields": ("next_assessment_date",)
        }),
        ("Discharge Information", {
            "fields": ("is_discharged", "discharged_authorized_by", "discharge_plan"),
            "classes": ("collapse",),
        }),
        ("Audit Trail", {
            "fields": ("added_by", "created_at", "last_edit_by", "updated_at"),
            "classes": ("collapse",),
        }),
    )


# Register your models here.
admin.site.register(Patient, PatientsAdmin)
admin.site.register(DiagnosisList, UserTrackingAdmin)
admin.site.register(IndicationsForGMA, IndicationsForGMAAdmin)
admin.site.register(GMAssessment, GMAssessmentAdmin)
admin.site.register(Help, HelpAdmin)
admin.site.register(Bookmark, BookmarkAdmin)
admin.site.register(Attachment, AttachmentAdmin)
admin.site.register(CDICRecord, CDICRecordAdmin)
admin.site.register(HINEAssessment, HINEAssessmentAdmin)
admin.site.register(DevelopmentalAssessment, DevelopmentalAssessmentAdmin)
admin.site.register(GeneralPaediatricAssessment, GeneralPaediatricAssessmentAdmin)
