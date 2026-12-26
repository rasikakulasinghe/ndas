from django.db import models, transaction
from django.db.models import (
    BooleanField, Case, Exists, ExpressionWrapper, F, OuterRef, Subquery, Value, When,
)
from django.db.models.functions import Coalesce
from django.utils.functional import cached_property
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from dateutil.relativedelta import relativedelta
from datetime import datetime, timedelta
import logging
from djrichtextfield.models import RichTextField

from ndas.custom_codes.choice import (
    MODE_OF_DELIVERY,
    GENDER,
    LEVEL_OF_INDICATION,
    POG_DAYS,
    POG_WKS,
    APGAR,
    BOOKMARK_TYPE,
    DX_CONCLUTION,
    ATTACHMENT_TYPE_CHOICES,
    ATTACHMENT_ACCESS_LEVEL_CHOICES,
    SCAN_RESULT_CHOICES,
    FILE_SIZE_LIMITS,
    ALLOWED_EXTENSIONS,
)
from ndas.custom_codes.custom_methods import (
    getCountZeroIfNone,
    checkRCState,
)
from ndas.custom_codes.validators import (
    validate_birth_weight,
    validate_apgar_score,
    validate_phone_number,
    validate_pog_weeks,
    validate_pog_days,
    validate_attachment_file,
    get_institution_attachment_path,
)
from ndas.custom_codes.Custom_abstract_class import (
    TimeStampedModel,
    UserTrackingMixin,
)

# Import Video model to avoid circular import issues
from django.apps import apps

# ─── Institution-scoped manager (Story 1.4) ──────────────────────────────────
from institution.managers import InstitutionScopedManager as _InstitutionScopedManager

logger = logging.getLogger(__name__)


def validate_not_before_birth(record, field):
    """Refuse a patient record dated before the patient's birth.

    `field` is a date or a date and time. A date without a time may be the day of
    birth. Without a patient there is nothing to compare, so forms must set one.
    """
    value = getattr(record, field)
    if not value or not record.patient_id:
        return
    try:
        born = record.patient.dob_tob
    except Patient.DoesNotExist:
        return
    if not born:
        return
    if not isinstance(value, datetime):
        born = timezone.localdate(born)
    if value < born:
        raise ValidationError(
            {field: _("Assessment date cannot be before patient birth date.")}
        )


class PatientQuerySet(models.QuerySet):
    """
    Custom queryset for Patient that provides status annotation support.
    Inheriting from QuerySet ensures with_status_annotations() is chainable.
    """

    def with_status_annotations(self):
        """
        Annotate queryset with patient status booleans, eliminating N+1 queries
        in list views. Each property checks for the annotation first and falls back
        to direct DB queries for single-instance access.

        Semantic note (F10):
            - _is_last_gma_normal / _is_last_hine_normal: "is the LATEST assessment normal?"
              Latest means by assessment date, not by order of data entry.
              Used for display badges. A patient with past abnormal + recent normal shows True.
            - is_gma_abnormal_ann / is_hine_abnormal_ann (added by getPatientList for filtering):
              "does ANY historical assessment show abnormal?" Used for list filtering.
            Both are semantically correct for their respective purposes.
        """
        # Lazy import to avoid circular: patients.models <-> video.models
        from video.models import Video

        return self.annotate(
            # True = patient HAS videos (isNewPatient property negates this)
            _has_videos=Exists(
                Video.objects.filter(patient=OuterRef('pk'))
            ),
            # The latest CDIC record decides, as on the patient page: a child who
            # came back after a discharge is active again.
            _is_discharged=Coalesce(
                Subquery(
                    CDICRecord.objects.filter(patient=OuterRef('pk'))
                    .order_by('-assessment_date', '-id').values('is_discharged')[:1],
                    output_field=BooleanField()
                ),
                Value(False)
            ),
            # GMA: is_diagnosis_normal is a property checking diagnosis_conclusion=='NORMAL'
            _is_last_gma_normal=Coalesce(
                Subquery(
                    GMAssessment.objects.filter(patient=OuterRef('pk'))
                    .order_by('-date_of_assessment', '-id')
                    .values(is_norm=Case(
                        When(diagnosis_conclusion='NORMAL', then=Value(True)),
                        default=Value(False),
                        output_field=BooleanField()
                    ))[:1],
                    output_field=BooleanField()
                ),
                Value(True)  # Default: no assessment → treated as normal (matches property fallback)
            ),
            # HINE: is_normal is a property checking score > 73
            _is_last_hine_normal=Coalesce(
                Subquery(
                    HINEAssessment.objects.filter(patient=OuterRef('pk'))
                    .order_by('-date_of_assessment', '-id')
                    .values(is_norm=Case(
                        When(score__gt=73, then=Value(True)),
                        default=Value(False),
                        output_field=BooleanField()
                    ))[:1],
                    output_field=BooleanField()
                ),
                Value(True)  # Default: no assessment → treated as normal (matches property fallback)
            ),
            # DA: is_dx_normal is an actual DB field; null means incomplete, so the
            # last record that has a result decides
            _is_last_da_normal=Coalesce(
                Subquery(
                    DevelopmentalAssessment.objects.filter(
                        patient=OuterRef('pk'), is_dx_normal__isnull=False)
                    .order_by('-date_of_assessment', '-id').values('is_dx_normal')[:1],
                    output_field=BooleanField()
                ),
                Value(True)  # Default: no assessment → treated as normal (matches property fallback)
            ),
        )


class PatientManager(_InstitutionScopedManager):
    """
    Extends InstitutionScopedManager with queryset annotation support.
    Uses PatientQuerySet so with_status_annotations() is chainable from views.
    """

    def get_queryset(self):
        return PatientQuerySet(self.model, using=self._db)

    def with_status_annotations(self):
        """Direct access: Patient.objects.with_status_annotations()"""
        return self.get_queryset().with_status_annotations()


class Patient(TimeStampedModel, UserTrackingMixin):
    bht = models.CharField(
        max_length=20,
                null=True,
        blank=True,
        db_index=True,
        verbose_name=_("BHT Number"),
        help_text=_("Bed Head Ticket number - unique hospital identifier"),
    )
    nnc_no = models.CharField(
        max_length=20,
                null=True,
        blank=True,
        db_index=True,
        verbose_name=_("NNC Number"),
        help_text=_("National Neonatal Care number"),
    )
    ptc_no = models.CharField(
        max_length=20,
                null=True,
        blank=True,
        db_index=True,
        verbose_name=_("PTC Number"),
        help_text=_("Perinatal Transport Card number"),
    )
    pc_no = models.CharField(
        max_length=20,
                null=True,
        blank=True,
        db_index=True,
        verbose_name=_("PC Number"),
        help_text=_("Patient Card number"),
    )
    pin = models.CharField(
        max_length=20,
                null=True,
        blank=True,
        db_index=True,
        verbose_name=_("PIN"),
        help_text=_("Patient Identification Number"),
    )
    disk_no = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        verbose_name=_("Disk Number"),
        help_text=_("Physical disk/file number for record storage"),
    )

    # Patient identification - indexed for searches
    baby_name = models.CharField(
        max_length=100,
        db_index=True,
        verbose_name=_("Baby's Name"),
        help_text=_("Full name of the infant"),
    )
    mother_name = models.CharField(
        max_length=100,
        db_index=True,
        verbose_name=_("Mother's Name"),
        help_text=_("Full name of the mother"),
    )

    # Birth details with proper validation
    pog_wks = models.PositiveSmallIntegerField(
        choices=POG_WKS,
        default=40,
        validators=[validate_pog_weeks],
        verbose_name=_("Period of Gestation (Weeks)"),
        help_text=_("Gestational age in completed weeks (20-44)"),
    )
    pog_days = models.PositiveSmallIntegerField(
        choices=POG_DAYS,
        default=0,
        validators=[validate_pog_days],
        verbose_name=_("Period of Gestation (Days)"),
        help_text=_("Additional days beyond completed weeks (0-6)"),
    )

    gender = models.CharField(
        max_length=8,
        choices=GENDER,
        db_index=True,
        verbose_name=_("Gender"),
        help_text=_("Biological sex of the infant"),
    )

    dob_tob = models.DateTimeField(
        db_index=True,
        verbose_name=_("Date and Time of Birth"),
        help_text=_("Exact date and time when the baby was born"),
    )

    mo_delivery = models.CharField(
        max_length=35,
        choices=MODE_OF_DELIVERY,
        default="Normal vaginal delivery (NVD)",
        verbose_name=_("Mode of Delivery"),
        help_text=_("Method by which the baby was delivered"),
    )

    # APGAR scores with validation
    apgar_1 = models.PositiveSmallIntegerField(
        choices=APGAR,
        default=10,
        validators=[validate_apgar_score],
        verbose_name=_("APGAR Score at 1 minute"),
        help_text=_("APGAR score assessed at 1 minute after birth (0-10)"),
    )
    apgar_5 = models.PositiveSmallIntegerField(
        choices=APGAR,
        default=10,
        validators=[validate_apgar_score],
        verbose_name=_("APGAR Score at 5 minutes"),
        help_text=_("APGAR score assessed at 5 minutes after birth (0-10)"),
    )
    apgar_10 = models.PositiveSmallIntegerField(
        choices=APGAR,
        default=10,
        validators=[validate_apgar_score],
        verbose_name=_("APGAR Score at 10 minutes"),
        help_text=_("APGAR score assessed at 10 minutes after birth (0-10)"),
    )

    resuscitated = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name=_("Required Resuscitation"),
        help_text=_("Whether the baby required resuscitation at birth"),
    )
    resustn_note = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Resuscitation Notes"),
        help_text=_("Detailed notes about resuscitation procedures performed"),
    )

    birth_weight = models.PositiveSmallIntegerField(
        validators=[validate_birth_weight],
        verbose_name=_("Birth Weight (grams)"),
        help_text=_("Weight of the baby at birth in grams (300-8000g)"),
    )
    length = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(20), MaxValueValidator(70)],
        verbose_name=_("Length (cm)"),
        help_text=_("Length of the baby at birth in centimeters"),
    )
    ofc = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(20), MaxValueValidator(50)],
        verbose_name=_("Occipital Frontal Circumference (cm)"),
        help_text=_("Head circumference measurement in centimeters"),
    )

    # Contact and location information
    address = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Address"),
        help_text=_("Complete residential address"),
    )
    tp_mobile = models.CharField(
        max_length=15,
        validators=[validate_phone_number],
        verbose_name=_("Primary Mobile Number"),
        help_text=_("Primary contact mobile number"),
    )
    tp_lan = models.CharField(
        max_length=15,
        null=True,
        blank=True,
        validators=[validate_phone_number],
        verbose_name=_("Landline Number"),
        help_text=_("Landline/secondary contact number"),
    )
    moh_area = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("MOH Area"),
        help_text=_("Medical Officer of Health administrative area"),
    )
    phm_area = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("PHM Area"),
        help_text=_("Public Health Midwife coverage area"),
    )

    # Medical history and problems
    problems = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Medical Problems"),
        help_text=_("Current medical problems or concerns"),
    )

    # Related assessments
    indecation_for_gma = models.ManyToManyField(
        "IndicationsForGMA",
        blank=True,
        verbose_name=_("Indications for GMA"),
        help_text=_("Medical indications for General Movement Assessment"),
    )
    indecation_for_gma_other = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Other GMA Indication Details"),
        help_text=_("Specify other indication details when 'Other' is selected"),
    )

    # Medical history fields
    antenatal_hx = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Antenatal History"),
        help_text=_("Medical history during pregnancy"),
    )
    intranatal_hx = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Intranatal History"),
        help_text=_("Medical events during labor and delivery"),
    )
    postnatal_hx = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Postnatal History"),
        help_text=_("Medical events and care after birth"),
    )

    # Admission and discharge tracking
    do_admission = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Date of Admission"),
        help_text=_("When the patient was admitted to the facility"),
    )
    do_discharge = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Date of Discharge"),
        help_text=_("When the patient was discharged from the facility"),
    )

    # Additional relevant medical details
    other_relavent_details = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Other Relevant Details"),
        help_text=_("Any additional medical or social information"),
    )

    # ─── Phase 2: Multi-Institution ─────────────────────────────────────────
    institution = models.ForeignKey(
        'institution.Institution',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='patients',
        help_text="Institution this patient belongs to.",
        verbose_name="Institution",
        db_index=True,
    )

    # Institution-scoped manager with annotation support (Story 1.4 + adversarial review N+1 fix)
    objects = PatientManager()

    class Meta:
        verbose_name = _("Patient")
        verbose_name_plural = _("Patients")
        ordering = ["-created_at", "baby_name"]

        # Identifiers are unique per institution; rows with no institution (Phase 1)
        # stay unique among themselves. NULL identifiers never collide.
        constraints = [
            c
            for f in ("bht", "nnc_no", "ptc_no", "pc_no", "pin")
            for c in (
                models.UniqueConstraint(
                    fields=["institution", f],
                    condition=models.Q(institution__isnull=False),
                    name=f"patient_{f}_unique_per_inst",
                ),
                models.UniqueConstraint(
                    fields=[f],
                    condition=models.Q(institution__isnull=True),
                    name=f"patient_{f}_unique_no_inst",
                ),
            )
        ]

        # Database indexes for performance optimization
        indexes = [
            models.Index(fields=["baby_name", "mother_name"], name="patient_names_idx"),
            models.Index(fields=["dob_tob", "gender"], name="patient_birth_idx"),
            models.Index(
                fields=["created_at", "moh_area"], name="patient_location_idx"
            ),
            models.Index(
                fields=["resuscitated", "birth_weight"], name="patient_risk_idx"
            ),
        ]

    def __str__(self):
        return f"{self.baby_name} | {self.pin or 'No PIN'}"

    def clean(self):
        """Model-wide validation"""
        super().clean()

        # Validate birth date is not in the future
        if self.dob_tob and self.dob_tob > timezone.now():
            raise ValidationError({"dob_tob": _("Birth date cannot be in the future")})

        self._validate_birth_date_against_records()

        for field, label in (("do_admission", _("Admission")), ("do_discharge", _("Discharge"))):
            value = getattr(self, field)
            if not value:
                continue
            if value > timezone.now():
                raise ValidationError(
                    {field: _("%(label)s date cannot be in the future") % {"label": label}}
                )
            # Whole days: the admission time is often rounded to before the birth time.
            if self.dob_tob and timezone.localdate(value) < timezone.localdate(self.dob_tob):
                raise ValidationError(
                    {field: _("%(label)s date cannot be before the date of birth") % {"label": label}}
                )

        # Validate discharge date is after admission date
        if self.do_admission and self.do_discharge:
            if self.do_discharge <= self.do_admission:
                raise ValidationError(
                    {"do_discharge": _("Discharge date must be after admission date")}
                )

    def _stored_dob(self):
        """The birth date now in the database, or None for a new patient."""
        if not self.pk:
            return None
        return (
            Patient._base_manager.filter(pk=self.pk).values_list("dob_tob", flat=True).first()
        )

    def _validate_birth_date_against_records(self):
        """Refuse to move the birth date past the patient's earliest dated record.

        Only a later date is checked, so a patient whose old records are already
        dated before birth can still be edited.
        """
        stored = self._stored_dob()
        if stored is None or not self.dob_tob or self.dob_tob <= stored:
            return

        dates = [
            relation.aggregate(first=models.Min(field))["first"]
            for relation, field in (
                (self.gm_assessments, "date_of_assessment"),
                (self.hine_assessments, "date_of_assessment"),
                (self.developmental_assessments, "date_of_assessment"),
                (self.gpa_assessments, "assessment_date"),
                (self.videos, "recorded_on"),
            )
        ]
        conflicts = [timezone.localdate(d) for d in dates if d and d < self.dob_tob]
        # CDIC records carry a date without a time.
        cdic = self.cdic_records.aggregate(first=models.Min("assessment_date"))["first"]
        if cdic and cdic < timezone.localdate(self.dob_tob):
            conflicts.append(cdic)
        if conflicts:
            raise ValidationError(
                {
                    "dob_tob": _(
                        "Date of birth cannot be after the patient's earliest record (%(date)s)."
                    ) % {"date": min(conflicts).strftime("%d %b %Y")}
                }
            )

    def _recalculate_developmental_results(self):
        """Refresh the stored results, which depend on the birth date."""
        for assessment in self.developmental_assessments.all():
            if assessment.is_dx_normal != assessment.is_normal:
                DevelopmentalAssessment.objects.filter(pk=assessment.pk).update(
                    is_dx_normal=assessment.is_normal
                )

    def save(self, *args, **kwargs):
        """Override save to perform additional validation"""
        # F11 FIX: Clear cached_property values before save so that a re-used instance
        # (e.g. in tests or after assessment changes) gets fresh computed values.
        for prop in ('isScreeningPositive', 'getGMAIndicationsList', 'getDiagnosisList'):
            self.__dict__.pop(prop, None)
        self.full_clean()
        update_fields = kwargs.get("update_fields")
        stored_dob = (
            self._stored_dob()
            if update_fields is None or "dob_tob" in update_fields
            else None
        )
        with transaction.atomic(using=kwargs.get("using")):
            super().save(*args, **kwargs)
            if stored_dob is not None and stored_dob != self.dob_tob:
                self._recalculate_developmental_results()

    # Optimized properties with annotation-first fallback pattern
    @property
    def isNewPatient(self):
        """True if patient has no video records. Uses annotation if pre-fetched."""
        # _has_videos annotation: True = has videos; isNewPatient = not has videos
        has_videos = getattr(self, '_has_videos', None)
        if has_videos is not None:
            return not has_videos
        if hasattr(self, "pk") and self.pk:
            Video = apps.get_model("video", "Video")
            return not Video.objects.filter(patient=self.pk).exists()
        return True

    @property
    def isDischarged(self):
        """Check if patient is discharged. Uses annotation if pre-fetched."""
        annotated = getattr(self, '_is_discharged', None)
        if annotated is not None:
            return annotated
        latest_record = (
            CDICRecord.objects.filter(patient=self).order_by("-assessment_date", "-id").first()
        )
        return latest_record.is_discharged if latest_record else False

    @property
    def getAPGAR(self):
        """Return formatted APGAR scores"""
        return f"{self.apgar_1} - {self.apgar_5} - {self.apgar_10}"

    @cached_property
    def isScreeningPositive(self):
        """Check if patient has positive screening results. TODO: migrate to queryset annotation."""
        if not hasattr(self, "pk") or not self.pk:
            return False

        var_gma_record = self.get_latest_gma_assessment()
        if var_gma_record is not None:
            latest_gma_assessment = var_gma_record.is_diagnosis_normal
        else:
            latest_gma_assessment = True

        hine_records = HINEAssessment.objects.filter(patient=self)
        hine_record_count = getCountZeroIfNone(hine_records)

        if hine_record_count == 0 and latest_gma_assessment == True:
            return False
        if hine_record_count > 0:

            last_hine_record = self.get_latest_hine_assessment()
            last_hine_score = last_hine_record.score if last_hine_record else 0

            if latest_gma_assessment == True and last_hine_score > 73:
                return False
            if latest_gma_assessment == True and last_hine_score <= 73:
                return True
            if latest_gma_assessment == False and last_hine_score <= 73:
                return True
            if latest_gma_assessment == False and last_hine_score > 73:
                return True

    @property
    def getPOG(self):
        """Display gestational age in readable format"""
        return f"{self.pog_wks} Weeks and {self.pog_days} Days"

    @property
    def getResuscitationState(self):
        """Return resuscitation status with notes"""
        if self.resuscitated:
            return f"Resuscitated: {self.resustn_note or 'No details provided'}"
        return "Not resuscitated"

    @property
    def isLastGMANormal(self):
        """Check if last GMA assessment is normal. Uses annotation if pre-fetched."""
        annotated = getattr(self, '_is_last_gma_normal', None)
        if annotated is not None:
            return annotated
        if not hasattr(self, "pk") or not self.pk:
            return True
        try:
            latest = self.get_latest_gma_assessment()
            return latest.is_diagnosis_normal if latest else True
        except Exception as e:
            logger.warning(f"Error checking last GMA status for patient {self.pk}: {e}")
            return False

    @property
    def isLastHINENormal(self):
        """Check if last HINE assessment is normal. Uses annotation if pre-fetched."""
        annotated = getattr(self, '_is_last_hine_normal', None)
        if annotated is not None:
            return annotated
        if not hasattr(self, "pk") or not self.pk:
            return True
        latest = self.get_latest_hine_assessment()
        return latest.is_normal if latest else True

    @property
    def isLastDANormal(self):
        """Check if the last DA with a result is normal. Uses annotation if pre-fetched."""
        annotated = getattr(self, '_is_last_da_normal', None)
        if annotated is not None:
            return annotated
        if not hasattr(self, "pk") or not self.pk:
            return True
        latest = (
            DevelopmentalAssessment.objects.filter(patient=self, is_dx_normal__isnull=False)
            .order_by("-date_of_assessment", "-id")
            .first()
        )
        return latest.is_dx_normal if latest else True

    @property
    def isDiagnosisNormal(self):
        """Check if all latest assessments are normal (backward compatibility)"""
        return self.isLastGMANormal and self.isLastHINENormal and self.isLastDANormal

    @cached_property
    def getGMAIndicationsList(self):
        """Get list of GMA indications. TODO: migrate to queryset annotation."""
        return ", ".join(
            map(
                str, list(self.indecation_for_gma.all().values_list("title", flat=True))
            )
        )

    @cached_property
    def getDiagnosisList(self):
        """Get comprehensive diagnosis list from all assessments. TODO: migrate to queryset annotation."""
        if not hasattr(self, "pk") or not self.pk:
            return "No assessments", "No assessments", "No assessments"

        return self._diagnosis_list(
            self.get_latest_gma_assessment(),
            self.get_latest_hine_assessment(),
            self.get_latest_da_assessment(),
        )

    @staticmethod
    def _diagnosis_list(gma, hine, da):
        """Display texts (GMA, HINE, DA) for the latest record of each type, or None."""
        return (
            ", ".join(d.title for d in gma.diagnosis.all()) if gma else "No GM assessments",
            f"Score - {hine.score}" if hine else "No HINE records",
            da.result_label if da else "No DA records",
        )

    @classmethod
    def attach_diagnosis_lists(cls, patients):
        """Fill getDiagnosisList for a page of patients with a fixed number of queries."""
        patients = list(patients)
        latest = []
        for queryset in (
            GMAssessment.objects.prefetch_related("diagnosis"),
            HINEAssessment.objects.all(),
            DevelopmentalAssessment.objects.all(),
        ):
            by_patient = {}
            for record in queryset.filter(patient__in=[p.pk for p in patients]).order_by(
                "-date_of_assessment", "-id"
            ):
                by_patient.setdefault(record.patient_id, record)
            latest.append(by_patient)
        for patient in patients:
            patient.__dict__["getDiagnosisList"] = cls._diagnosis_list(
                *(by_patient.get(patient.pk) for by_patient in latest)
            )

    @property
    def getCurrentAge(self):
        """Calculate current age from birth date"""
        if not self.dob_tob:
            return "Unknown"

        var_results = relativedelta(timezone.localdate(), timezone.localdate(self.dob_tob))
        return f"{var_results.years} Years {var_results.months} Months {var_results.days} Days"

    @property
    def getCorrectedAge(self):
        """Calculate corrected age based on gestational age"""
        if not self.dob_tob:
            return "Unknown"

        gestational_age = (
            self.pog_wks * 7 + self.pog_days
        )  # Calculate gestational age in days
        term_age = 40 * 7  # Term age in days

        if gestational_age < term_age:
            days_till_term = term_age - gestational_age
            var_results = relativedelta(
                (timezone.localdate() - timedelta(days=days_till_term)),
                timezone.localdate(self.dob_tob),
            )
        else:
            var_results = relativedelta(timezone.localdate(), timezone.localdate(self.dob_tob))
        age_yrs = var_results.years
        age_mnths = var_results.months
        age_days = var_results.days
        return f"{age_yrs} Years {age_mnths} Months {age_days} Days"

    @property
    def getCorrectedGestationalAge(self):
        """Calculate corrected gestational age"""
        if not self.dob_tob:
            return "Unknown"

        final_corr_age_wks = 0
        final_corr_age_ds = 0

        born = timezone.localdate(self.dob_tob)
        today = timezone.localdate()
        ageindays = (today - born).days

        # get current age in wks and days
        ageindays_wks, ageindays_days = divmod(ageindays, 7)

        corr_age_wks = self.pog_wks + ageindays_wks
        corr_age_days = self.pog_days + ageindays_days

        if corr_age_days < 7:
            final_corr_age_wks = corr_age_wks
            final_corr_age_ds = corr_age_days
        elif corr_age_days > 7:
            final_corr_age_wks = corr_age_wks + int(corr_age_days / 7)
            final_corr_age_ds = corr_age_days % 7
        elif corr_age_days == 7:
            final_corr_age_wks = corr_age_wks + int(corr_age_days / 7)
            final_corr_age_ds = 0

        # returning final values
        if final_corr_age_wks < 40:
            return f"{final_corr_age_wks} + {final_corr_age_ds}"
        else:
            return f"Term +"

    @property
    def getRC(self):
        """Get recommendation and care status"""
        if not hasattr(self, "pk") or not self.pk:
            return False

        gma_count = GMAssessment.objects.filter(patient=self).count()
        current_age = int((timezone.localdate() - timezone.localdate(self.dob_tob)).days / 30)

        last_hine_record = self.get_latest_hine_assessment()
        last_hine_score = last_hine_record.score if last_hine_record else 0

        rc_state = False

        # check 1st GMA assessment
        if gma_count == 0 and current_age <= 2:
            check_1st_gma_wm = {
                "msg": "Please perform the initial General Movement Assessment (GMA) to assess writhing movements.",
                "display": True,
            }
        else:
            check_1st_gma_wm = {"msg": "", "display": False}

        # check 1st GMA assessment
        if gma_count == 0 and current_age > 2:
            check_1st_gma_fm = {
                "msg": "Please perform the initial General Movement Assessment (GMA) to assess and identify fidget movements.",
                "display": True,
            }
        else:
            check_1st_gma_fm = {"msg": "", "display": False}

        # check 2nd GMA assessment
        if gma_count == 1 and current_age > 2:
            check_2nd_gma = {
                "msg": "Please perform the second (2nd) General Movement Assessment (GMA) to assess and identify fidget movements.",
                "display": True,
            }
        else:
            check_2nd_gma = {"msg": "", "display": False}

        # check HINE time
        if 4 <= current_age <= 6 and current_age > 2 and gma_count == 2:
            check_HINE_time = {
                "msg": "It is time to perform the HINE (Hammersmith Infant Neurological Examination).",
                "display": True,
            }
        else:
            check_HINE_time = {"msg": "", "display": False}

        # check physiotheraphy indication
        if self.isLastGMANormal == False and last_hine_score <= 73:
            is_pt_indicated = {
                "msg": "Screening positive. Please refer baby to the Multidisciplinary Team (MDT) at the Child Development and Intervention Center/ Clinic (CDIC)",
                "display": True,
            }
        else:
            is_pt_indicated = {"msg": "", "display": False}

        if (
            checkRCState(check_1st_gma_wm)
            or checkRCState(check_1st_gma_fm)
            or checkRCState(check_2nd_gma)
            or checkRCState(check_HINE_time)
            or checkRCState(is_pt_indicated)
        ):
            rc_state = True
        else:
            rc_state = False

        if self.isDischarged:
            return False
        elif not rc_state:
            return []  # nothing due: falsy, so the page shows no box
        else:
            return [
                rc_state,
                check_1st_gma_wm,
                check_1st_gma_fm,
                check_2nd_gma,
                check_HINE_time,
                is_pt_indicated,
            ]

    # Method to get related assessments efficiently
    def get_latest_gma_assessment(self):
        """Get the most recent GMA assessment"""
        if not hasattr(self, "pk") or not self.pk:
            return None
        return (
            GMAssessment.objects.filter(patient=self)
            .select_related("video_file")
            # -id tiebreaker: two assessments can share the exact same
            # date_of_assessment, and order_by on that field alone is
            # nondeterministic between calls in that case.
            .order_by("-date_of_assessment", "-id")
            .first()
        )

    def get_latest_hine_assessment(self):
        """Get the most recent HINE assessment"""
        if not hasattr(self, "pk") or not self.pk:
            return None
        return (
            HINEAssessment.objects.filter(patient=self)
            .order_by("-date_of_assessment", "-id")
            .first()
        )

    def get_latest_da_assessment(self):
        """Get the most recent Developmental assessment"""
        if not hasattr(self, "pk") or not self.pk:
            return None
        return (
            DevelopmentalAssessment.objects.filter(patient=self)
            .order_by("-date_of_assessment", "-id")
            .first()
        )


class GMAssessment(TimeStampedModel, UserTrackingMixin):
    # Core assessment fields with proper validation and indexing
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="gm_assessments",
        db_index=True,
        verbose_name=_("Patient"),
        help_text=_("Patient this assessment belongs to"),
    )
    video_file = models.OneToOneField(
        "video.Video",
        on_delete=models.CASCADE,
        verbose_name=_("Video File"),
        help_text=_("Associated video file for this assessment"),
    )
    date_of_assessment = models.DateTimeField(
        db_index=True,
        verbose_name=_("Date of Assessment"),
        help_text=_("When this assessment was performed"),
    )

    # Diagnosis fields with proper validation
    diagnosis = models.ManyToManyField(
        "DiagnosisList",
        blank=True,
        verbose_name=_("Diagnosis"),
        help_text=_("Selected diagnoses for this assessment"),
    )
    diagnosis_other = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Other Diagnosis"),
        help_text=_("Additional diagnosis notes not covered by standard list"),
    )
    diagnosis_conclusion = models.CharField(
        max_length=8,
        choices=DX_CONCLUTION,
        db_index=True,
        verbose_name=_("Diagnosis Conclusion"),
        help_text=_("Overall assessment conclusion"),
    )

    # Assessment planning and follow-up
    management_plan = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Management Plan"),
        help_text=_("Recommended treatment and intervention plan"),
    )
    next_assessment_date = models.DateField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Next Assessment Date"),
        help_text=_("Scheduled date for follow-up assessment"),
    )
    parent_informed = models.BooleanField(
        default=False,
        verbose_name=_("Parent Informed"),
        help_text=_("Whether the parent has been informed of the results"),
    )

    class Meta:
        verbose_name = _("GM Assessment")
        verbose_name_plural = _("GM Assessments")
        ordering = ["-date_of_assessment", "-created_at"]

        # Database indexes for performance optimization
        indexes = [
            models.Index(
                fields=["patient", "date_of_assessment"], name="gma_patient_date_idx"
            ),
            models.Index(
                fields=["diagnosis_conclusion", "date_of_assessment"],
                name="gma_conclusion_date_idx",
            ),
            models.Index(
                fields=["next_assessment_date", "parent_informed"],
                name="gma_followup_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.date_of_assessment.strftime('%Y-%m-%d')} | {self.patient.baby_name}"
        )

    def clean(self):
        """Model-wide validation"""
        super().clean()

        # Validate assessment date is not in the future
        if self.date_of_assessment and self.date_of_assessment > timezone.now():
            raise ValidationError(
                {"date_of_assessment": _("Assessment date cannot be in the future")}
            )

        validate_not_before_birth(self, "date_of_assessment")

        # Validate next assessment date is after current assessment
        if (
            self.next_assessment_date
            and self.date_of_assessment
            and self.next_assessment_date <= timezone.localdate(self.date_of_assessment)
        ):
            raise ValidationError(
                {
                    "next_assessment_date": _(
                        "Next assessment date must be after current assessment date"
                    )
                }
            )

    def save(self, *args, **kwargs):
        """Override save to perform validation"""
        self.full_clean()
        super().save(*args, **kwargs)

    # Optimized properties with efficient database queries
    @property
    def assessment_age(self):
        """Get the age at time of assessment"""
        if self.video_file:
            return self.video_file.age_on_recording
        return "Unknown"

    @property
    def is_diagnosis_normal(self):
        """Check if diagnosis conclusion is normal"""
        return self.diagnosis_conclusion == "NORMAL"

    @property
    def contradicts_diagnoses(self):
        """True for a Normal conclusion with abnormal diagnoses (older records only)."""
        return self.is_diagnosis_normal and any(
            not diagnosis.is_normal_finding for diagnosis in self.diagnosis.all()
        )

    @property
    def diagnosis_display(self):
        """Get formatted diagnosis string - optimized version"""
        if not self.pk:
            return "No diagnosis available"

        # Use values_list to fetch only needed fields and reduce memory usage
        diagnosis_items = self.diagnosis.values_list("title", "abr", flat=False)

        if not diagnosis_items:
            return self.diagnosis_other or "No specific diagnosis"

        # Return comma-separated list of diagnoses
        titles = [title for title, abr in diagnosis_items]
        result = ", ".join(titles)

        # Append other diagnosis if available
        if self.diagnosis_other:
            result += f" | {self.diagnosis_other}"

        return result

    @property
    def is_follow_up_due(self):
        """Check if follow-up assessment is due"""
        if not self.next_assessment_date:
            return False
        return timezone.localdate() >= self.next_assessment_date

    @property
    def days_until_follow_up(self):
        """Calculate days until next assessment"""
        if not self.next_assessment_date:
            return None
        delta = self.next_assessment_date - timezone.localdate()
        return delta.days

    # Class methods for efficient queries
    @classmethod
    def get_latest_for_patient(cls, patient):
        """Get the most recent assessment for a patient"""
        return (
            cls.objects.filter(patient=patient)
            .select_related("patient", "video_file", "added_by", "last_edit_by")
            .prefetch_related("diagnosis")
            .first()
        )

    @classmethod
    def get_normal_assessments(cls):
        """Get all assessments with normal conclusions"""
        return cls.objects.filter(diagnosis_conclusion="NORMAL").select_related(
            "patient"
        )

    @classmethod
    def get_pending_follow_ups(cls):
        """Get assessments with pending follow-ups"""
        return cls.objects.filter(
            next_assessment_date__lte=timezone.localdate(), parent_informed=True
        ).select_related("patient")

    @classmethod
    def get_assessments_by_date_range(cls, start_date, end_date):
        """Get assessments within a date range"""
        return (
            cls.objects.filter(date_of_assessment__date__range=[start_date, end_date])
            .select_related("patient", "video_file")
            .prefetch_related("diagnosis")
        )

    # Backward compatibility aliases for templates using camelCase
    @property
    def isDiagnosisNormal(self):
        """Alias for is_diagnosis_normal (backward compatibility)"""
        return self.is_diagnosis_normal

    @property
    def getAssessmentAge(self):
        """Alias for assessment_age (backward compatibility)"""
        return self.assessment_age


class CDICRecord(TimeStampedModel, UserTrackingMixin):
    FOLLOW_UP_STATUSES = {
        "scheduled": "Scheduled",
        "overdue": "Overdue",
        "not_scheduled": "Not scheduled",
        "discharged": "Discharged",
    }

    # Core fields with proper validation and indexing
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="cdic_records",
        db_index=True,
        verbose_name=_("Patient"),
        help_text=_("Patient this CDIC record belongs to"),
    )
    assessment_date = models.DateField(
        db_index=True,
        verbose_name=_("Assessment Date"),
        help_text=_("Date when the assessment was performed"),
    )

    # Assessment details
    assessment = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Assessment Details"),
        help_text=_("Detailed assessment findings and observations"),
    )
    assessment_done_by = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Assessment Done By"),
        help_text=_(
            "Name or ID of the healthcare professional who performed the assessment"
        ),
    )

    # Intervention details
    today_interventions = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Today's Interventions"),
        help_text=_("Interventions and treatments provided during this visit"),
    )

    # Follow-up planning
    next_appointment_date = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Next Appointment Date"),
        help_text=_("Scheduled date and time for next appointment"),
    )
    next_appointment_plan = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Next Appointment Plan"),
        help_text=_("Planned activities and goals for next appointment"),
    )

    # Discharge tracking with proper validation
    is_discharged = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name=_("Is Discharged"),
        help_text=_("Whether the patient has been discharged from CDIC care"),
    )
    discharged_by = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Discharged By"),
        help_text=_(
            "Name or ID of the healthcare professional who authorized discharge"
        ),
    )
    discharge_date = models.DateField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Discharge Date"),
        help_text=_("Date when the patient was discharged from CDIC care"),
    )
    discharge_plan = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Discharge Plan"),
        help_text=_("Discharge planning and follow-up instructions"),
    )

    class Meta:
        verbose_name = _("CDIC Record")
        verbose_name_plural = _("CDIC Records")
        ordering = ["-assessment_date", "-created_at"]

        # Database indexes for performance optimization
        indexes = [
            models.Index(
                fields=["patient", "assessment_date"], name="cdic_patient_date_idx"
            ),
            models.Index(
                fields=["is_discharged", "assessment_date"], name="cdic_discharge_idx"
            ),
            models.Index(
                fields=["next_appointment_date", "is_discharged"],
                name="cdic_followup_idx",
            ),
            models.Index(
                fields=["assessment_done_by", "assessment_date"],
                name="cdic_assessor_idx",
            ),
        ]

    def __str__(self):
        try:
            patient_name = self.patient.baby_name if self.patient_id else "Unsaved"
            return f"{self.assessment_date.strftime('%Y-%m-%d')} | {patient_name}"
        except Patient.DoesNotExist:
            return f"{self.assessment_date.strftime('%Y-%m-%d')} | Unknown Patient"

    def clean(self):
        """Model-wide validation"""
        super().clean()

        # Validate assessment date is not in the future
        if self.assessment_date and self.assessment_date > timezone.localdate():
            raise ValidationError(
                {"assessment_date": _("Assessment date cannot be in the future")}
            )

        validate_not_before_birth(self, "assessment_date")

        # Validate next appointment date
        if self.next_appointment_date and self.assessment_date:
            if timezone.localdate(self.next_appointment_date) <= self.assessment_date:
                raise ValidationError(
                    {
                        "next_appointment_date": _(
                            "Next appointment date must be after assessment date"
                        )
                    }
                )

        # Validate discharge information consistency
        if self.is_discharged:
            if not self.discharge_date:
                raise ValidationError(
                    {
                        "discharge_date": _(
                            "Discharge date is required when patient is marked as discharged"
                        )
                    }
                )
            if not self.discharged_by:
                raise ValidationError(
                    {
                        "discharged_by": _(
                            "Discharge authorizer is required when patient is marked as discharged"
                        )
                    }
                )
            if self.assessment_date and self.discharge_date < self.assessment_date:
                raise ValidationError(
                    {
                        "discharge_date": _(
                            "Discharge date cannot be before assessment date"
                        )
                    }
                )

        # Validate discharge date is not in the future
        if self.discharge_date and self.discharge_date > timezone.localdate():
            raise ValidationError(
                {"discharge_date": _("Discharge date cannot be in the future")}
            )

    def save(self, *args, **kwargs):
        """Override save to perform validation"""
        self.full_clean()
        super().save(*args, **kwargs)

    # Optimized properties with efficient database queries
    @property
    def days_since_assessment(self):
        """Calculate days since assessment was performed"""
        if not self.assessment_date:
            return None
        return (timezone.localdate() - self.assessment_date).days

    @property
    def is_follow_up_due(self):
        """Check if follow-up appointment is due"""
        if not self.next_appointment_date or self.is_discharged:
            return False
        return timezone.now() >= self.next_appointment_date

    @property
    def days_until_next_appointment(self):
        """Calculate days until next appointment"""
        if not self.next_appointment_date or self.is_discharged:
            return None
        delta = timezone.localdate(self.next_appointment_date) - timezone.localdate()
        return delta.days

    @property
    def days_since_discharge(self):
        """Calculate days since discharge"""
        if not self.is_discharged or not self.discharge_date:
            return None
        return (timezone.localdate() - self.discharge_date).days

    @property
    def assessment_age(self):
        """Get patient's age at time of assessment"""
        if not self.assessment_date or not self.patient.dob_tob:
            return "Unknown"

        age_delta = relativedelta(self.assessment_date, timezone.localdate(self.patient.dob_tob))
        return (
            f"{age_delta.years} Years {age_delta.months} Months {age_delta.days} Days"
        )

    # Class methods for efficient queries
    @classmethod
    def filter_by_follow_up(cls, queryset, status):
        """Limit a queryset to one FOLLOW_UP_STATUSES entry; an unknown one changes nothing.

        The same rules as the status badges in templates/cdic_record/manager.html.
        """
        today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        rules = {
            "scheduled": {"is_discharged": False, "next_appointment_date__gte": today},
            "overdue": {"is_discharged": False, "next_appointment_date__lt": today},
            "not_scheduled": {"is_discharged": False, "next_appointment_date__isnull": True},
            "discharged": {"is_discharged": True},
        }
        return queryset.filter(**rules.get(status, {}))

    @classmethod
    def get_active_records(cls):
        """Get all non-discharged CDIC records"""
        return cls.objects.filter(is_discharged=False).select_related("patient")

    @classmethod
    def get_discharged_records(cls):
        """Get all discharged CDIC records"""
        return cls.objects.filter(is_discharged=True).select_related("patient")

    @classmethod
    def get_due_follow_ups(cls):
        """Get records with due follow-up appointments"""
        return cls.objects.filter(
            next_appointment_date__lte=timezone.now(), is_discharged=False
        ).select_related("patient")

    @classmethod
    def get_records_by_date_range(cls, start_date, end_date):
        """Get CDIC records within a date range"""
        return cls.objects.filter(
            assessment_date__range=[start_date, end_date]
        ).select_related("patient")

    @classmethod
    def get_records_by_assessor(cls, assessor_name):
        """Get records by specific assessor"""
        return cls.objects.filter(
            assessment_done_by__icontains=assessor_name
        ).select_related("patient")


class GeneralPaediatricAssessment(TimeStampedModel, UserTrackingMixin):
    """
    General Paediatric Assessment (GPA) model for tracking routine clinical evaluations,
    physical examinations, investigations, medication management, and discharge planning.
    """

    # Core fields with proper validation and indexing
    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="gpa_assessments",
        db_index=True,
        verbose_name=_("Patient"),
        help_text=_("Patient this GPA record belongs to"),
    )
    assessment_date = models.DateTimeField(
        db_index=True,
        verbose_name=_("Assessment Date"),
        help_text=_("Date and time when the assessment was performed"),
    )
    healthcare_provider = models.CharField(
        max_length=200,
        db_index=True,
        verbose_name=_("Healthcare Provider"),
        help_text=_("Name of the healthcare professional who performed the assessment"),
    )

    # Clinical assessment fields - all required for comprehensive documentation
    current_problems = models.TextField(
        verbose_name=_("Current Problems"),
        help_text=_("Current medical problems and presenting complaints"),
    )
    physical_examination = models.TextField(
        verbose_name=_("Physical Examination"),
        help_text=_("Detailed physical examination findings"),
    )
    investigation_summary = models.TextField(
        verbose_name=_("Investigation Summary"),
        help_text=_("Summary of investigations performed and results"),
    )
    prescribed_medications = models.TextField(
        verbose_name=_("Prescribed Medications"),
        help_text=_("Current medications and treatment prescriptions"),
    )
    next_plan = models.TextField(
        verbose_name=_("Next Plan/Goals"),
        help_text=_("Planned next steps, goals, and interventions"),
    )

    # Follow-up planning - optional
    next_assessment_date = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("Next Assessment Date"),
        help_text=_("Scheduled date for next assessment (optional)"),
    )

    # Discharge tracking with proper validation - optional
    is_discharged = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name=_("Is Discharged"),
        help_text=_("Whether the patient has been discharged from paediatric care"),
    )
    discharged_authorized_by = models.ForeignKey(
        "users.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authorized_gpa_discharges",
        verbose_name=_("Discharged Authorized By"),
        help_text=_("User who authorized the discharge"),
    )
    discharge_plan = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Discharge Plan"),
        help_text=_("Discharge planning and follow-up instructions"),
    )

    class Meta:
        verbose_name = _("General Paediatric Assessment")
        verbose_name_plural = _("General Paediatric Assessments")
        ordering = ["-assessment_date", "-created_at"]

        # Database indexes for performance optimization
        indexes = [
            models.Index(
                fields=["patient", "assessment_date"], name="gpa_patient_date_idx"
            ),
            models.Index(
                fields=["is_discharged", "assessment_date"], name="gpa_discharge_idx"
            ),
            models.Index(
                fields=["next_assessment_date", "is_discharged"],
                name="gpa_followup_idx",
            ),
            models.Index(
                fields=["healthcare_provider", "assessment_date"],
                name="gpa_provider_idx",
            ),
        ]

    def __str__(self):
        try:
            patient_name = self.patient.baby_name if self.patient_id else "Unsaved"
            return f"{self.assessment_date.strftime('%Y-%m-%d')} | {patient_name}"
        except Patient.DoesNotExist:
            return f"{self.assessment_date.strftime('%Y-%m-%d')} | Unknown Patient"

    def clean(self):
        """Model-wide validation"""
        super().clean()

        # Validate assessment date is not in the future
        if self.assessment_date and self.assessment_date > timezone.now():
            raise ValidationError(
                {"assessment_date": _("Assessment date cannot be in the future")}
            )

        validate_not_before_birth(self, "assessment_date")

        # Validate next assessment date
        if self.next_assessment_date and self.assessment_date:
            if self.next_assessment_date <= self.assessment_date:
                raise ValidationError(
                    {
                        "next_assessment_date": _(
                            "Next assessment date must be after current assessment date"
                        )
                    }
                )

        # Validate discharge information consistency
        if self.is_discharged:
            if not self.discharged_authorized_by:
                raise ValidationError(
                    {
                        "discharged_authorized_by": _(
                            "Discharge authorizer is required when patient is marked as discharged"
                        )
                    }
                )

    def save(self, *args, **kwargs):
        """Override save to perform validation"""
        self.full_clean()
        super().save(*args, **kwargs)

    # Optimized properties with efficient database queries
    @property
    def assessment_age_in_months(self):
        """Calculate patient age at time of assessment"""
        if not self.assessment_date or not self.patient.dob_tob:
            return "Unknown"

        age_delta = relativedelta(timezone.localdate(self.assessment_date), timezone.localdate(self.patient.dob_tob))
        return f"{age_delta.years} Years {age_delta.months} Months {age_delta.days} Days"

    @property
    def days_since_assessment(self):
        """Calculate days since assessment was performed"""
        if not self.assessment_date:
            return None
        return (timezone.now() - self.assessment_date).days

    @property
    def is_follow_up_due(self):
        """Check if follow-up assessment is due"""
        if not self.next_assessment_date or self.is_discharged:
            return False
        return timezone.now() >= self.next_assessment_date

    @property
    def days_until_next_assessment(self):
        """Calculate days until next assessment"""
        if not self.next_assessment_date or self.is_discharged:
            return None
        delta = self.next_assessment_date - timezone.now()
        return delta.days

    # Class methods for efficient queries
    @classmethod
    def get_active_records(cls):
        """Get all non-discharged GPA records"""
        return cls.objects.filter(is_discharged=False).select_related("patient", "discharged_authorized_by")

    @classmethod
    def get_discharged_records(cls):
        """Get all discharged GPA records"""
        return cls.objects.filter(is_discharged=True).select_related("patient", "discharged_authorized_by")

    @classmethod
    def get_due_follow_ups(cls):
        """Get records with due follow-up assessments"""
        return cls.objects.filter(
            next_assessment_date__lte=timezone.now(), is_discharged=False
        ).select_related("patient")

    @classmethod
    def get_records_by_date_range(cls, start_date, end_date):
        """Get GPA records within a date range"""
        return cls.objects.filter(
            assessment_date__range=[start_date, end_date]
        ).select_related("patient", "discharged_authorized_by")

    @classmethod
    def get_records_by_provider(cls, provider_name):
        """Get records by specific healthcare provider"""
        return cls.objects.filter(
            healthcare_provider__icontains=provider_name
        ).select_related("patient")

    @classmethod
    def get_recent_records(cls, days=30):
        """Get GPA records from the last N days"""
        from django.utils import timezone as tz
        cutoff_date = tz.now() - timedelta(days=days)
        return cls.objects.filter(
            assessment_date__gte=cutoff_date
        ).select_related("patient", "discharged_authorized_by")


class Attachment(TimeStampedModel, UserTrackingMixin):

    # Core fields with proper validation and indexing
    patient = models.ForeignKey(
        "Patient",
        on_delete=models.CASCADE,
        related_name="attachments",
        db_index=True,
        verbose_name=_("Patient"),
        help_text=_("Patient this attachment belongs to"),
    )

    title = models.CharField(
        max_length=200,  # Increased from 75 for better descriptions
        db_index=True,
        verbose_name=_("Title"),
        help_text=_("Descriptive title for the attachment (max 200 characters)"),
        validators=[
            RegexValidator(
                regex=r"^[a-zA-Z0-9\s\-_\.(),!?]+$",
                message=_(
                    "Title can only contain letters, numbers, spaces, and basic punctuation (-, _, ., comma, parentheses, !, ?)."
                ),
            )
        ],
    )

    attachment = models.FileField(
        upload_to=get_institution_attachment_path,
        verbose_name=_("Attachment File"),
        help_text=_(
            "Upload file (Images: 10MB max, Videos: 2GB max, Others: 100MB max)"
        ),
        validators=[validate_attachment_file],
    )

    attachment_type = models.CharField(
        max_length=10,
        choices=ATTACHMENT_TYPE_CHOICES,
        db_index=True,
        verbose_name=_("Attachment Type"),
        help_text=_("Type of file being uploaded"),
    )

    description = models.TextField(
        blank=True,
        max_length=1000,  # Added max length for better performance
        verbose_name=_("Description"),
        help_text=_(
            "Detailed description of the attachment content (max 1000 characters)"
        ),
    )

    # File metadata fields
    file_size = models.PositiveBigIntegerField(
        blank=True,
        null=True,
        verbose_name=_("File Size"),
        help_text=_("File size in bytes (auto-detected)"),
    )

    mime_type = models.CharField(
        max_length=100,
        blank=True,
        verbose_name=_("MIME Type"),
        help_text=_("File MIME type (auto-detected)"),
    )

    original_filename = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Original Filename"),
        help_text=_("Original name of the uploaded file"),
    )

    # Access control and security
    is_sensitive = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name=_("Contains Sensitive Content"),
        help_text=_("Mark if attachment contains sensitive medical information"),
    )

    access_level = models.CharField(
        max_length=20,
        choices=ATTACHMENT_ACCESS_LEVEL_CHOICES,
        default="restricted",
        db_index=True,
        verbose_name=_("Access Level"),
        help_text=_("Who can access this attachment"),
    )

    # Virus scan and validation status
    is_scanned = models.BooleanField(
        default=False,
        verbose_name=_("Virus Scanned"),
        help_text=_("Whether the file has been scanned for viruses"),
    )

    scan_result = models.CharField(
        max_length=20,
        choices=SCAN_RESULT_CHOICES,
        default="pending",
        verbose_name=_("Scan Result"),
        help_text=_("Result of virus scan"),
    )

    class Meta:
        verbose_name = _("Attachment")
        verbose_name_plural = _("Attachments")
        ordering = ["-created_at"]

        # Database indexes for performance optimization
        indexes = [
            models.Index(
                fields=["patient", "-created_at"], name="attachment_patient_date_idx"
            ),
            models.Index(
                fields=["attachment_type", "-created_at"],
                name="attachment_type_date_idx",
            ),
            models.Index(
                fields=["added_by", "-created_at"], name="attachment_user_date_idx"
            ),
            models.Index(
                fields=["is_sensitive", "access_level"], name="attachment_access_idx"
            ),
            models.Index(
                fields=["scan_result", "is_scanned"], name="attachment_security_idx"
            ),
        ]

    def __str__(self):
        patient_name = self.patient.baby_name if self.patient else "No Patient"
        attachment_type_display = dict(ATTACHMENT_TYPE_CHOICES).get(
            self.attachment_type, self.attachment_type
        )
        return f"{self.title} | {attachment_type_display} | {patient_name}"

    @property
    def file_exists(self):
        """Check if the physical file exists on disk"""
        if not self.attachment:
            return False
        try:
            return self.attachment.storage.exists(self.attachment.name)
        except (FileNotFoundError, OSError, Exception):
            return False

    @property
    def safe_url(self):
        """
        Safely get file URL, returning None if file doesn't exist.
        Works in both local (file might not exist) and production environments.
        """
        if not self.file_exists:
            return None
        try:
            return self.attachment.url
        except (ValueError, FileNotFoundError, OSError, Exception):
            return None

    @property
    def is_safe_to_view(self):
        """
        Determine if attachment is safe to view.
        Checks both scan status and file existence.
        """
        # File must exist to be viewed
        if not self.file_exists:
            return False

        # Check scan results
        if self.scan_result == "infected":
            return False

        # Allow viewing otherwise. No scanner exists, so files are normally
        # "pending" (Not Scanned); the attachment page shows a notice for them.
        return True

    def clean(self):
        """Model-wide validation"""
        super().clean()

        # Validate file type matches attachment_type
        if self.attachment and self.attachment_type:
            self._validate_file_type_consistency()

        # Validate file size based on type
        if self.attachment:
            self._validate_file_size()

    def save(self, *args, **kwargs):
        """Override save to handle metadata extraction and validation"""
        is_new = self.pk is None
        # An uncommitted FieldFile on an existing row is a replacement upload
        file_replaced = bool(
            not is_new and self.attachment and not self.attachment._committed
        )
        if file_replaced:
            # The old verdict belongs to the old file
            self.is_scanned = False
            self.scan_result = "pending"
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = list(set(update_fields) | {"is_scanned", "scan_result"})

        # Extract metadata if new file, or if the file was replaced (an
        # uncommitted FieldFile is a fresh upload not yet stored)
        if self.attachment and (
            is_new
            or "attachment" in (kwargs.get("update_fields") or [])
            or not self.attachment._committed
        ):
            self._extract_file_metadata()
            self._determine_attachment_type()

        # Perform validation
        self.full_clean()
        super().save(*args, **kwargs)

    def _extract_file_metadata(self):
        """Extract metadata from the uploaded file"""
        if not self.attachment:
            return

        try:
            # Set file size
            self.file_size = self.attachment.size

            # Set original filename
            self.original_filename = self.attachment.name

            # Detect MIME type
            import mimetypes

            mime_type, _ = mimetypes.guess_type(self.attachment.name)
            self.mime_type = mime_type or "application/octet-stream"

        except Exception as e:
            import logging

            logger = logging.getLogger(__name__)
            logger.error(f"Failed to extract metadata for attachment {self.pk}: {e}")

    def _determine_attachment_type(self):
        """Auto-determine attachment type based on file extension"""
        if not self.attachment or self.attachment_type:
            return

        import os

        ext = os.path.splitext(self.attachment.name)[1].lower()

        for att_type, extensions in ALLOWED_EXTENSIONS.items():
            if ext in extensions:
                self.attachment_type = att_type
                break
        else:
            self.attachment_type = "other"

    def _validate_file_type_consistency(self):
        """Validate that file extension matches declared attachment type"""
        import os

        ext = os.path.splitext(self.attachment.name)[1].lower()

        allowed_exts = ALLOWED_EXTENSIONS.get(self.attachment_type, [])
        if allowed_exts and ext not in allowed_exts:
            attachment_type_display = dict(ATTACHMENT_TYPE_CHOICES).get(
                self.attachment_type, self.attachment_type
            )
            raise ValidationError(
                {
                    "attachment": _(
                        f"File extension '{ext}' is not allowed for {attachment_type_display}. "
                        f"Allowed extensions: {', '.join(allowed_exts)}"
                    )
                }
            )

    def _validate_file_size(self):
        """Validate file size based on attachment type"""
        max_size = FILE_SIZE_LIMITS["MAX_FILE_SIZE"]

        if self.attachment_type == "image":
            max_size = FILE_SIZE_LIMITS["MAX_IMAGE_SIZE"]
        elif self.attachment_type == "video":
            max_size = FILE_SIZE_LIMITS["MAX_VIDEO_SIZE"]

        # Only validate if file exists and is accessible
        # Skip validation for existing attachments where file may not be present locally
        try:
            file_size = self.attachment.size
        except (FileNotFoundError, OSError):
            # File doesn't exist (e.g., database from production, file not on local machine)
            # Skip validation for existing records
            if self.pk is not None:
                return
            # For new uploads, re-raise the error
            raise

        if file_size > max_size:
            max_size_mb = max_size / (1024 * 1024)
            attachment_type_display = dict(ATTACHMENT_TYPE_CHOICES).get(
                self.attachment_type, self.attachment_type
            )
            raise ValidationError(
                {
                    "attachment": _(
                        f"File size too large. Maximum allowed size for {attachment_type_display} is {max_size_mb:.1f} MB."
                    )
                }
            )

    # Properties for better data access
    @property
    def file_size_mb(self):
        """Get file size in megabytes"""
        if self.file_size:
            return round(self.file_size / (1024 * 1024), 2)
        return 0

    @property
    def file_size_display(self):
        """Get human-readable file size"""
        if not self.file_size:
            return "Unknown"

        size = self.file_size
        for unit in ["B", "KB", "MB", "GB"]:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"

    @property
    def is_image(self):
        """Check if attachment is an image"""
        return self.attachment_type == "image"

    @property
    def is_video(self):
        """Check if attachment is a video"""
        return self.attachment_type == "video"

    @property
    def is_pdf(self):
        """Check if attachment is a PDF"""
        return self.attachment_type == "pdf"

    @property
    def can_be_previewed(self):
        """Check if file can be previewed in browser"""
        return self.is_safe_to_view and self.attachment_type in ["image", "pdf"]

    def can_be_accessed_by(self, user):
        """Check if user can access this attachment"""
        if not user or not user.is_authenticated:
            return False

        # Superusers can access everything
        if user.is_superuser:
            return True

        # Uploaded by user
        if self.added_by == user:
            return True

        # Access level checks
        if self.access_level == "general":
            return True
        elif self.access_level == "department":
            # TODO: Implement department-based access
            return True
        elif self.access_level == "team":
            # TODO: Implement team-based access
            return True

        return False

    def get_download_url(self):
        """Get secure download URL"""
        if self.attachment and self.is_safe_to_view:
            return self.attachment.url
        return None

    def get_preview_url(self):
        """Get preview URL for supported file types"""
        if self.can_be_previewed:
            return self.attachment.url
        return None

    def get_absolute_url(self):
        """Get detail view URL for this attachment"""
        from django.urls import reverse
        return reverse('attachment-view', args=[str(self.id)])

    def get_delete_url(self):
        """Get delete URL for this attachment"""
        from django.urls import reverse
        return reverse('attachment-delete', args=[str(self.id)])

    # Class methods for efficient queries
    @classmethod
    def get_by_patient(cls, patient, attachment_type=None):
        """Get attachments for a specific patient"""
        queryset = cls.objects.filter(patient=patient).select_related(
            "patient", "added_by", "last_edit_by"
        )

        if attachment_type:
            queryset = queryset.filter(attachment_type=attachment_type)

        return queryset.order_by("-created_at")

    @classmethod
    def get_recent_uploads(cls, days=7):
        """Get recently uploaded attachments"""
        from django.utils import timezone

        cutoff_date = timezone.now() - timezone.timedelta(days=days)

        return cls.objects.filter(created_at__gte=cutoff_date).select_related(
            "patient", "added_by"
        )

    @classmethod
    def get_large_files(cls, size_mb=50):
        """Get files larger than specified size"""
        size_bytes = size_mb * 1024 * 1024
        return cls.objects.filter(file_size__gte=size_bytes).select_related("patient")

    @classmethod
    def get_pending_scans(cls):
        """Get files pending virus scan"""
        return cls.objects.filter(
            scan_result="pending", is_scanned=False
        ).select_related("patient")

    @classmethod
    def get_infected_files(cls):
        """Get files marked as infected"""
        return cls.objects.filter(scan_result="infected").select_related("patient")


class Bookmark(TimeStampedModel, UserTrackingMixin):
    # (app_label, model_name) for each bookmark_type — single source of truth,
    # used by _validate_bookmarked_object, _get_bookmarked_object, and
    # bookmarked_object_exists so none of these can drift apart the way they
    # did when 'Video' was wrong here.
    MODEL_MAPPING = {
        "Patient": ("patients", "Patient"),
        "Video": ("video", "Video"),
        "GMA": ("patients", "GMAssessment"),
        "HINE": ("patients", "HINEAssessment"),
        "Attachment": ("patients", "Attachment"),
        "DA": ("patients", "DevelopmentalAssessment"),
        "CDICR": ("patients", "CDICRecord"),
        "GPA": ("patients", "GeneralPaediatricAssessment"),
    }

    # Core fields with proper validation and indexing
    title = models.CharField(
        max_length=200,  # Increased from 100 for better descriptions
        db_index=True,
        verbose_name=_("Title"),
        help_text=_("Descriptive title for the bookmark (max 200 characters)"),
        validators=[
            RegexValidator(
                regex=r"^[a-zA-Z0-9\s\-_\.(),!?]+$",
                message=_(
                    "Title can only contain letters, numbers, spaces, hyphens, underscores, dots, commas, parentheses, and basic punctuation."
                ),
            )
        ],
    )

    bookmark_type = models.CharField(
        max_length=20,  # Increased from 10 to accommodate longer type names
        choices=BOOKMARK_TYPE,
        default="Video",
        db_index=True,
        verbose_name=_("Bookmark Type"),
        help_text=_("Type of content being bookmarked"),
    )

    object_id = models.PositiveIntegerField(
        db_index=True,
        verbose_name=_("Object ID"),
        help_text=_("ID of the bookmarked object"),
    )

    description = models.TextField(
        blank=True,
        null=True,  # Keep nullable for now
        max_length=1000,  # Added max length for better performance
        verbose_name=_("Description"),
        help_text=_("Detailed description of the bookmark (max 1000 characters)"),
    )

    # User tracking with proper relationships
    owner = models.ForeignKey(
        "users.CustomUser",
        on_delete=models.CASCADE,
        related_name="bookmarks",
        db_index=True,
        null=True,  # Temporarily nullable for migration
        blank=True,
        verbose_name=_("Owner"),
        help_text=_("User who created this bookmark"),
    )

    # Additional fields for better functionality
    is_public = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name=_("Public Bookmark"),
        help_text=_("Allow other users to see this bookmark"),
    )

    tags = models.CharField(
        max_length=500,
        blank=True,
        verbose_name=_("Tags"),
        help_text=_("Comma-separated tags for categorization and search"),
    )

    priority = models.CharField(
        max_length=10,
        choices=[
            ("low", _("Low")),
            ("normal", _("Normal")),
            ("high", _("High")),
            ("urgent", _("Urgent")),
        ],
        default="normal",
        db_index=True,
        verbose_name=_("Priority"),
        help_text=_("Priority level of this bookmark"),
    )

    class Meta:
        verbose_name = _("Bookmark")
        verbose_name_plural = _("Bookmarks")
        ordering = ["-created_at", "title"]

        # Database indexes for performance optimization
        indexes = [
            models.Index(
                fields=["owner", "-created_at"], name="bookmark_owner_date_idx"
            ),
            models.Index(
                fields=["bookmark_type", "object_id"], name="bookmark_type_object_idx"
            ),
            models.Index(
                fields=["is_public", "priority"], name="bookmark_public_priority_idx"
            ),
            models.Index(
                fields=["title", "bookmark_type"], name="bookmark_title_type_idx"
            ),
        ]

    def __str__(self):
        owner_name = self.owner.username if self.owner else "No Owner"
        return f"{self.title} | {self.bookmark_type} | {owner_name}"

    def clean(self):
        """Model-wide validation"""
        super().clean()

        # Validate that the bookmarked object exists
        self._validate_bookmarked_object()

        # Clean title (strip whitespace, etc.)
        if self.title:
            self.title = self.title.strip()

    def save(self, *args, **kwargs):
        """Override save to perform validation"""
        self.full_clean()
        super().save(*args, **kwargs)

    def _validate_bookmarked_object(self):
        """Validate that the referenced object exists"""
        if not self.bookmark_type or not self.object_id:
            return

        if self.bookmark_type not in self.MODEL_MAPPING:
            return

        # Resolving the model class is wrapped separately from the existence
        # check below: a lookup failure here (e.g. a future MODEL_MAPPING
        # typo) is logged and skipped rather than blocking every save, but a
        # ValidationError we deliberately raise for a genuinely-missing
        # object must propagate, not be caught by the same broad except.
        try:
            # Import models dynamically to avoid circular imports
            from django.apps import apps

            app_label, model_name = self.MODEL_MAPPING[self.bookmark_type]
            model_class = apps.get_model(app_label, model_name)
            exists = model_class.objects.filter(pk=self.object_id).exists()
        except Exception as e:
            logger.warning(f"Could not validate bookmarked object: {e}")
            return

        if not exists:
            raise ValidationError(
                {
                    "object_id": _(
                        f"The referenced {self.bookmark_type} object does not exist."
                    )
                }
            )

    # Properties for better data access
    @property
    def bookmarked_object(self):
        """Get the actual bookmarked object"""
        if not hasattr(self, "_bookmarked_object"):
            self._bookmarked_object = self._get_bookmarked_object()
        return self._bookmarked_object

    def _get_bookmarked_object(self):
        """
        Helper method to retrieve the bookmarked object.

        Unlike _validate_bookmarked_object, this intentionally returns None
        on ANY failure (unknown bookmark_type, unresolvable model, deleted
        object, etc.) rather than raising — this is a read-only accessor
        (e.g. for display), not a save()-time validation gate, so callers
        should treat None as "nothing to show" rather than an error.
        """
        try:
            from django.apps import apps

            if self.bookmark_type in self.MODEL_MAPPING:
                app_label, model_name = self.MODEL_MAPPING[self.bookmark_type]
                model_class = apps.get_model(app_label, model_name)
                return model_class.objects.get(pk=self.object_id)

        except Exception:
            pass
        return None

    @property
    def bookmarked_object_exists(self):
        """
        Cheap existence check for the bookmarked object — `.exists()` rather
        than `bookmarked_object`'s `.get(...)`, since callers that only need
        to know "is this bookmark orphaned?" (e.g. bookmark_edit's pre-check)
        shouldn't pay for fetching the full object. Unknown bookmark_type or
        any lookup failure is treated as "exists" (True) — this mirrors
        _validate_bookmarked_object's fail-open behavior for lookup errors,
        not the deliberate ValidationError for a confirmed-missing object.
        """
        if self.bookmark_type not in self.MODEL_MAPPING:
            return True
        try:
            from django.apps import apps

            app_label, model_name = self.MODEL_MAPPING[self.bookmark_type]
            model_class = apps.get_model(app_label, model_name)
            return model_class.objects.filter(pk=self.object_id).exists()
        except Exception:
            return True

    @property
    def bookmarked_object_title(self):
        """Get a display title for the bookmarked object"""
        obj = self.bookmarked_object
        if obj:
            if hasattr(obj, "title"):
                return obj.title
            elif hasattr(obj, "baby_name"):
                return obj.baby_name
            elif hasattr(obj, "__str__"):
                return str(obj)
        return f"{self.bookmark_type} #{self.object_id}"

    @property
    def age_display(self):
        """Get human-readable age of the bookmark"""
        from django.utils import timezone

        age = timezone.now() - self.created_at
        days = age.days

        if days == 0:
            return _("Today")
        elif days == 1:
            return _("Yesterday")
        elif days < 7:
            return _(f"{days} days ago")
        elif days < 30:
            weeks = days // 7
            return _(f"{weeks} week{'s' if weeks > 1 else ''} ago")
        elif days < 365:
            months = days // 30
            return _(f"{months} month{'s' if months > 1 else ''} ago")
        else:
            years = days // 365
            return _(f"{years} year{'s' if years > 1 else ''} ago")

    def get_tags_list(self):
        """Get tags as a list"""
        if self.tags:
            return [tag.strip() for tag in self.tags.split(",") if tag.strip()]
        return []

    def add_tag(self, tag):
        """Add a new tag to the bookmark"""
        tags = self.get_tags_list()
        tag = tag.strip()
        if tag and tag not in tags:
            tags.append(tag)
            self.tags = ", ".join(tags)

    def remove_tag(self, tag):
        """Remove a tag from the bookmark"""
        tags = self.get_tags_list()
        tag = tag.strip()
        if tag in tags:
            tags.remove(tag)
            self.tags = ", ".join(tags)

    def get_absolute_url(self):
        """Get the URL to view this bookmark"""
        from django.urls import reverse

        return reverse("bookmark-view", kwargs={"pk": self.pk})

    # Class methods for efficient queries
    @classmethod
    def get_by_user(cls, user, bookmark_type=None):
        """Get bookmarks for a specific user"""
        queryset = cls.objects.filter(owner=user).select_related(
            "owner", "last_edit_by"
        )

        if bookmark_type:
            queryset = queryset.filter(bookmark_type=bookmark_type)

        return queryset.order_by("-created_at")

    @classmethod
    def get_for_object(cls, obj, bookmark_type, user):
        """Return `user`'s own bookmark on `obj`, or None."""
        return cls.get_by_user(user, bookmark_type).filter(object_id=obj.pk).first()

    @classmethod
    def attach_for_user(cls, objects, bookmark_type, user):
        """
        Set `user_bookmark` (`user`'s own Bookmark, or None) on every object.

        Costs one query however many objects there are. Pass the evaluated page
        or list the template iterates, not a queryset that will be re-evaluated.
        """
        objects = list(objects)
        if not objects:
            return
        own = {}
        # Newest first, so setdefault keeps the same one get_for_object returns.
        for bookmark in cls.get_by_user(user, bookmark_type).filter(
            object_id__in=[obj.pk for obj in objects]
        ):
            own.setdefault(bookmark.object_id, bookmark)
        for obj in objects:
            obj.user_bookmark = own.get(obj.pk)

    @classmethod
    def get_bookmark_stats(cls, user=None):
        """Get bookmark statistics"""
        from django.db.models import Count

        queryset = cls.objects.all()
        if user:
            queryset = queryset.filter(owner=user)

        stats = (
            queryset.values("bookmark_type")
            .annotate(count=Count("id"))
            .order_by("-count")
        )

        return {
            "total": queryset.count(),
            "by_type": list(stats),
            "public_count": queryset.filter(is_public=True).count(),
        }


class IndicationsForGMA(TimeStampedModel, UserTrackingMixin):
    title = models.CharField(max_length=75, null=False, blank=False, unique=True, db_index=True)
    level = models.CharField(max_length=6, choices=LEVEL_OF_INDICATION, null=False, db_index=True)
    description = models.TextField(null=True, blank=True)

    class Meta:
        verbose_name = "Indication for GMA"
        verbose_name_plural = "Indications for GMA"
        ordering = ['level', 'title']
        indexes = [
            models.Index(fields=['title']),
            models.Index(fields=['level']),
        ]

    def __str__(self):
        return str(self.title + " | " + self.level)


class DiagnosisList(TimeStampedModel, UserTrackingMixin):
    abr = models.CharField(max_length=6, null=False, blank=False, unique=True, db_index=True)
    title = models.CharField(max_length=255, null=False, blank=False, db_index=True)
    description = models.TextField()

    # Abbreviations of the findings that agree with a Normal GMA conclusion:
    # "Normal" and present fidgety movements. Every other entry is abnormal.
    NORMAL_ABBREVIATIONS = ("normal", "fms")

    class Meta:
        verbose_name = "Diagnosis"
        verbose_name_plural = "Diagnoses"
        ordering = ['title']
        indexes = [
            models.Index(fields=['title']),
            models.Index(fields=['abr']),
        ]

    def __str__(self):
        return str(self.title + " (" + self.abr + ")")

    @property
    def is_normal_finding(self):
        return self.abr.strip().lower() in self.NORMAL_ABBREVIATIONS


class Help(TimeStampedModel, UserTrackingMixin):

    title = models.CharField(
        max_length=200,
        unique=True,
        db_index=True,
        verbose_name=_("Title"),
        help_text=_("Title of the help content"),
    )
    description = RichTextField(
        null=True,
        blank=True,
        verbose_name=_("Description"),
        help_text=_("Detailed description of the help content"),
    )
    video_1 = models.FileField(
        upload_to="tutorials/%Y/%m/",
        blank=True,
        null=True,
        verbose_name=_("Primary Video"),
        help_text=_("Main tutorial video file"),
    )
    video_2 = models.FileField(
        upload_to="tutorials/%Y/%m/",
        blank=True,
        null=True,
        verbose_name=_("Secondary Video"),
        help_text=_("Additional tutorial video file"),
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name=_("Is Active"),
        help_text=_("Whether this help content is currently active"),
    )
    display_order = models.PositiveIntegerField(
        default=0,
        db_index=True,
        verbose_name=_("Display Order"),
        help_text=_("Order in which help items should be displayed"),
    )

    class Meta:
        ordering = ["display_order", "title"]
        verbose_name = _("Help Content")
        verbose_name_plural = _("Help Contents")
        indexes = [
            models.Index(fields=["is_active", "display_order"]),
            models.Index(fields=["title"]),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        """Custom validation for Help model"""
        super().clean()
        if not self.title.strip():
            raise ValidationError(
                {"title": _("Title cannot be empty or contain only whitespace.")}
            )


class HINEAssessment(TimeStampedModel, UserTrackingMixin):
    # The only definition of the score bands: key -> (label, lowest, highest score).
    # Together they must cover 0-78 without a gap.
    SCORE_BANDS = {
        "normal": ("Normal", 74, 78),
        "mild": ("Mild Abnormality", 61, 73),
        "moderate": ("Moderate Abnormality", 41, 60),
        "significant": ("Severe Abnormality", 0, 40),
    }


    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="hine_assessments",
        db_index=True,
        verbose_name=_("Patient"),
        help_text=_("Patient being assessed"),
    )
    date_of_assessment = models.DateTimeField(
        db_index=True,
        verbose_name=_("Assessment Date"),
        help_text=_("Date and time when the HINE assessment was performed"),
    )
    score = models.PositiveSmallIntegerField(
        verbose_name=_("HINE Score"),
        validators=[MinValueValidator(0), MaxValueValidator(78)],
        db_index=True,
        help_text=_(
            "Total HINE score (0-78, higher scores indicate better neurological function)"
        ),
    )
    assessment_done_by = models.CharField(
        max_length=200,
        db_index=True,
        verbose_name=_("Assessed By"),
        help_text=_("Name of the healthcare professional who conducted the assessment"),
    )
    comment = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Comments"),
        help_text=_("Additional notes and observations from the assessment"),
    )

    class Meta:
        ordering = ["-date_of_assessment"]
        verbose_name = _("HINE Assessment")
        verbose_name_plural = _("HINE Assessments")
        indexes = [
            models.Index(fields=["patient", "-date_of_assessment"]),
            models.Index(fields=["score", "date_of_assessment"]),
            models.Index(fields=["assessment_done_by"]),
        ]

    def __str__(self):
        return f"{self.score} - {self.date_of_assessment.strftime('%Y-%m-%d')}"

    def clean(self):
        """Custom validation for HINE Assessment"""
        super().clean()

        # Validate assessment date is not in the future
        if self.date_of_assessment and self.date_of_assessment > timezone.now():
            raise ValidationError(
                {"date_of_assessment": _("Assessment date cannot be in the future.")}
            )

        validate_not_before_birth(self, "date_of_assessment")

    @property
    def assessment_age_in_months(self):
        """Calculate patient age at time of assessment"""
        if not self.date_of_assessment or not self.patient.dob_tob:
            return "Unknown"

        age_in_days = (self.date_of_assessment - self.patient.dob_tob).days
        months, days = divmod(age_in_days, 30)
        return f"{months} months and {days} days"

    @property
    def is_normal(self):
        """Determine if HINE score indicates normal neurological function"""
        return self.score > 73

    @property
    def score_band(self):
        """Key of the SCORE_BANDS entry this score falls in."""
        for key, (_label, low, high) in self.SCORE_BANDS.items():
            if low <= self.score <= high:
                return key
        return None

    @property
    def severity_category(self):
        """Categorize HINE score severity"""
        band = self.SCORE_BANDS.get(self.score_band)
        return band[0] if band else "Unknown"

    @classmethod
    def filter_by_band(cls, queryset, band):
        """Limit a HINE queryset to one score band; an unknown band changes nothing."""
        if band not in cls.SCORE_BANDS:
            return queryset
        _label, low, high = cls.SCORE_BANDS[band]
        return queryset.filter(score__gte=low, score__lte=high)


class DevelopmentalAssessment(TimeStampedModel, UserTrackingMixin):
    DAYS_PER_MONTH = 30
    # Completed months: from the first value up to, but not including, the second.
    # The last range includes 72 months.
    AGE_RANGES = {
        "0-6": (0, 6),
        "6-12": (6, 12),
        "12-24": (12, 24),
        "24-36": (24, 36),
        "36-48": (36, 48),
        "48-72": (48, 73),
    }
    # Field prefix -> name of each developmental area.
    DOMAINS = {
        "gm": "Gross Motor",
        "fmv": "Fine Motor and Vision",
        "hsl": "Hearing, Speech and Language",
        "seb": "Social, Emotional and Behavioral",
    }
    # Values of is_dx_normal -> text shown to the user.
    RESULT_LABELS = {True: "Normal", False: "Abnormal", None: "Incomplete"}

    patient = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="developmental_assessments",
        db_index=True,
        verbose_name=_("Patient"),
        help_text=_("Patient being assessed"),
    )
    date_of_assessment = models.DateTimeField(
        db_index=True,
        verbose_name=_("Assessment Date"),
        help_text=_("Date and time when the developmental assessment was performed"),
    )

    # Gross Motor (GM) domain
    gm_age_from = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("GM Age From (months)"),
        help_text=_("Gross motor developmental age range start in months"),
    )
    gm_age_to = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("GM Age To (months)"),
        help_text=_("Gross motor developmental age range end in months"),
    )
    gm_details = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("GM Details"),
        help_text=_("Detailed observations for gross motor development"),
    )

    # Fine Motor and Vision (FMV) domain
    fmv_age_from = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("FMV Age From (months)"),
        help_text=_("Fine motor and vision developmental age range start in months"),
    )
    fmv_age_to = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("FMV Age To (months)"),
        help_text=_("Fine motor and vision developmental age range end in months"),
    )
    fmv_details = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("FMV Details"),
        help_text=_("Detailed observations for fine motor and vision development"),
    )

    # Hearing, Speech and Language (HSL) domain
    hsl_age_from = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("HSL Age From (months)"),
        help_text=_(
            "Hearing, speech and language developmental age range start in months"
        ),
    )
    hsl_age_to = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("HSL Age To (months)"),
        help_text=_(
            "Hearing, speech and language developmental age range end in months"
        ),
    )
    hsl_details = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("HSL Details"),
        help_text=_(
            "Detailed observations for hearing, speech and language development"
        ),
    )

    # Social, Emotional and Behavioral (SEB) domain
    seb_age_from = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("SEB Age From (months)"),
        help_text=_(
            "Social, emotional and behavioral developmental age range start in months"
        ),
    )
    seb_age_to = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(72)],
        verbose_name=_("SEB Age To (months)"),
        help_text=_(
            "Social, emotional and behavioral developmental age range end in months"
        ),
    )
    seb_details = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("SEB Details"),
        help_text=_(
            "Detailed observations for social, emotional and behavioral development"
        ),
    )

    assessment_done_by = models.CharField(
        max_length=200,
        db_index=True,
        verbose_name=_("Assessed By"),
        help_text=_("Name of the healthcare professional who conducted the assessment"),
    )
    comment = models.TextField(
        null=True,
        blank=True,
        verbose_name=_("Comments"),
        help_text=_("Additional notes and observations from the assessment"),
    )
    is_dx_normal = models.BooleanField(
        null=True,
        blank=True,
        db_index=True,
        db_column="isDxNormal",
        verbose_name=_("Is Diagnosis Normal"),
        help_text=_(
            "Whether the overall developmental assessment is considered normal; "
            "empty when the age ranges are incomplete"
        ),
    )

    class Meta:
        ordering = ["-date_of_assessment"]
        verbose_name = _("Developmental Assessment")
        verbose_name_plural = _("Developmental Assessments")
        indexes = [
            models.Index(fields=["patient", "-date_of_assessment"]),
            models.Index(fields=["is_dx_normal", "date_of_assessment"]),
            models.Index(fields=["assessment_done_by"]),
        ]

    def __str__(self):
        try:
            patient_name = self.patient.baby_name if self.patient_id else "Unsaved"
            return f"{patient_name} - {self.date_of_assessment.strftime('%Y-%m-%d')}"
        except Patient.DoesNotExist:
            return f"Unknown Patient - {self.date_of_assessment.strftime('%Y-%m-%d')}"

    def clean(self):
        """Custom validation for Developmental Assessment"""
        super().clean()

        # Validate assessment date is not in the future
        if self.date_of_assessment and self.date_of_assessment > timezone.now():
            raise ValidationError(
                {"date_of_assessment": _("Assessment date cannot be in the future.")}
            )

        validate_not_before_birth(self, "date_of_assessment")

        # Validate age ranges for each domain
        for prefix, (from_val, to_val) in self.age_ranges.items():
            if from_val is not None and to_val is not None and from_val > to_val:
                raise ValidationError(
                    {
                        f"{prefix}_age_to": _(
                            f'{self.DOMAINS[prefix]} age range "to" value must be greater than or equal to "from" value.'
                        )
                    }
                )

    @property
    def age_ranges(self):
        """Field prefix -> (from, to) in months for every developmental area."""
        return {
            prefix: (getattr(self, f"{prefix}_age_from"), getattr(self, f"{prefix}_age_to"))
            for prefix in self.DOMAINS
        }

    @property
    def domain_details(self):
        """The developmental areas in the order of the form, for the record page."""
        return [
            {
                "name": self.DOMAINS[prefix],
                "age_from": age_from,
                "age_to": age_to,
                "details": getattr(self, f"{prefix}_details"),
            }
            for prefix, (age_from, age_to) in self.age_ranges.items()
        ]

    @property
    def assessment_age_in_months(self):
        """Calculate patient age at time of assessment"""
        if not self.date_of_assessment or not self.patient.dob_tob:
            return "Unknown"

        age_in_days = (self.date_of_assessment - self.patient.dob_tob).days
        months, days = divmod(age_in_days, 30)
        return f"{months} months and {days} days"

    @property
    def age_in_months(self):
        """Completed 30-day months at the assessment, or None."""
        if not self.date_of_assessment or not self.patient.dob_tob:
            return None
        return (self.date_of_assessment - self.patient.dob_tob).days // self.DAYS_PER_MONTH

    @classmethod
    def filter_by_age_range(cls, queryset, age_range):
        """Limit a queryset to one AGE_RANGES entry; an unknown range changes nothing."""
        if age_range not in cls.AGE_RANGES:
            return queryset
        low, high = cls.AGE_RANGES[age_range]
        return queryset.annotate(
            _age=ExpressionWrapper(
                F("date_of_assessment") - F("patient__dob_tob"),
                output_field=models.DurationField(),
            )
        ).filter(
            _age__gte=timedelta(days=low * cls.DAYS_PER_MONTH),
            _age__lt=timedelta(days=high * cls.DAYS_PER_MONTH),
        )

    @property
    def is_normal(self):
        """Whether every recorded area is within the normal range for the patient's age.

        None means incomplete: no area has a full age range, or one has only one end.
        """
        age_in_months = self.age_in_months
        ranges = [r for r in self.age_ranges.values() if r != (None, None)]
        if age_in_months is None or not ranges or any(None in r for r in ranges):
            return None
        return all(age_from <= age_in_months <= age_to for age_from, age_to in ranges)

    @property
    def result_label(self):
        """The stored result as text: Normal, Abnormal or Incomplete."""
        return self.RESULT_LABELS[self.is_dx_normal]

    @property
    def developmental_summary(self):
        """Get a summary of developmental domains"""
        domains = []
        if self.gm_age_from is not None and self.gm_age_to is not None:
            domains.append(f"GM: {self.gm_age_from}-{self.gm_age_to}m")
        if self.fmv_age_from is not None and self.fmv_age_to is not None:
            domains.append(f"FMV: {self.fmv_age_from}-{self.fmv_age_to}m")
        if self.hsl_age_from is not None and self.hsl_age_to is not None:
            domains.append(f"HSL: {self.hsl_age_from}-{self.hsl_age_to}m")
        if self.seb_age_from is not None and self.seb_age_to is not None:
            domains.append(f"SEB: {self.seb_age_from}-{self.seb_age_to}m")

        return " | ".join(domains) if domains else "No developmental data"

    # Backward compatibility aliases for templates using camelCase
    @property
    def isNormal(self):
        """Alias for is_normal (backward compatibility)"""
        return self.is_normal

    @property
    def getAssessmentAgeInMonths(self):
        """Alias for assessment_age_in_months (backward compatibility)"""
        return self.assessment_age_in_months

    def save(self, *args, **kwargs):
        """Override save to automatically update is_dx_normal"""
        self.is_dx_normal = self.is_normal
        super().save(*args, **kwargs)
