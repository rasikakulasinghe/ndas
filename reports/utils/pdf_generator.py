"""
PDF Report Generation Utilities

This module contains PDF generator classes for creating professional medical reports
using reportlab. All generators inherit from BasePDFGenerator for consistent styling.

Print stored text with text_paragraph() or info_table() only: they escape it,
choose a font that has its letters and let it run over several pages.
"""

import os
import uuid
from datetime import datetime

from django.utils import timezone
from django.utils.html import strip_tags
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from patients.models import (
    Patient, GMAssessment, HINEAssessment,
    DevelopmentalAssessment, CDICRecord, GeneralPaediatricAssessment
)
from reports.models import ReportTemplate, ReportConfig
from reports.utils.dates import age_in_days
from reports.utils.fonts import BASE, BASE_BOLD, markup, register_fonts
from reports.utils.storage import get_reports_dir

GREY = colors.HexColor('#ecf0f1')
BLUE = colors.HexColor('#e3f2fd')
GREEN = colors.HexColor('#e8f5e9')

register_fonts()
_CELL_STYLE = ParagraphStyle('PdfCell', fontName=BASE, fontSize=10, leading=14)
_LABEL_STYLE = ParagraphStyle('PdfLabel', parent=_CELL_STYLE, fontName=BASE_BOLD)


def text_paragraph(text, style):
    """A Paragraph that prints `text` as stored: no markup, any supported script."""
    content, shaping = markup(text, bold=style.fontName == BASE_BOLD)
    if shaping:
        style = ParagraphStyle(f'{style.name}Shaped', parent=style, shaping=1)
    return Paragraph(content, style)


def wrap_cell(value, default='N/A'):
    """Free text for a table cell; it breaks across lines."""
    return text_paragraph(value if value not in (None, '') else default, _CELL_STYLE)


def format_date(value):
    """Local date of a date or datetime, or N/A."""
    if not value:
        return 'N/A'
    if isinstance(value, datetime):
        value = timezone.localtime(value)
    return value.strftime('%Y-%m-%d')


def format_datetime(value):
    """Local date and time of a datetime, or N/A."""
    return timezone.localtime(value).strftime('%Y-%m-%d %H:%M') if value else 'N/A'


def format_age_range(age_from, age_to):
    """'0-3 months'. Zero is an age; None is not recorded."""
    if age_from is None and age_to is None:
        return 'N/A'
    if age_to is None:
        return f'From {age_from} months'
    if age_from is None:
        return f'Up to {age_to} months'
    return f'{age_from}-{age_to} months'


def yes_no(value):
    return 'Yes' if value else 'No'


class BasePDFGenerator:
    """Base class for PDF generation with common utilities"""

    def __init__(self, template=None, institution=None):
        """
        Initialize PDF generator with optional template and institution branding.

        Args:
            template: ReportTemplate instance (uses default if None)
            institution: Institution instance for branding injection (Story 3.4 — FR59)
        """
        self.template = template or self.get_template()
        self.institution = institution  # Phase 2: institution-specific branding (Story 3.4)
        self.styles = self.get_styles()
        self.page_size = self.get_page_size()

    def get_template(self):
        """Load active default template"""
        return ReportTemplate.objects.filter(is_active=True, is_default=True).first()

    def get_page_size(self):
        """Get configured page size"""
        try:
            config = ReportConfig.objects.get(key='pdf_page_size')
            page_size_name = config.get_value()
            return letter if page_size_name == 'LETTER' else A4
        except ReportConfig.DoesNotExist:
            return A4

    def get_styles(self):
        """Configure paragraph and text styles"""
        styles = getSampleStyleSheet()
        styles['Normal'].fontName = BASE

        # Custom title style
        styles.add(ParagraphStyle(
            name='CustomTitle',
            parent=styles['Heading1'],
            fontName=BASE_BOLD,
            fontSize=18,
            leading=25,
            textColor=colors.HexColor('#2c3e50'),
            spaceAfter=12,
            alignment=TA_CENTER
        ))

        # Custom heading style
        styles.add(ParagraphStyle(
            name='CustomHeading',
            parent=styles['Heading2'],
            fontName=BASE_BOLD,
            fontSize=14,
            leading=20,
            textColor=colors.HexColor('#34495e'),
            spaceAfter=10,
            spaceBefore=12
        ))

        # Custom subheading style
        styles.add(ParagraphStyle(
            name='CustomSubHeading',
            parent=styles['Heading3'],
            fontName=BASE_BOLD,
            fontSize=12,
            leading=17,
            textColor=colors.HexColor('#7f8c8d'),
            spaceAfter=8,
            spaceBefore=10
        ))

        for name, font_name, size in (('PageHeader', BASE_BOLD, 10), ('PageFooter', BASE, 8)):
            styles.add(ParagraphStyle(
                name=name, fontName=font_name, fontSize=size, leading=size * 1.4,
                alignment=TA_CENTER,
            ))

        return styles

    def _draw_centred(self, canvas_obj, doc, text, style_name, y, margin=0):
        """Draw centred text whose bottom line sits at `y`; longer text grows upwards."""
        paragraph = text_paragraph(text, self.styles[style_name])
        width = doc.width - 2 * margin
        paragraph.wrap(width, doc.topMargin)
        paragraph.drawOn(canvas_obj, doc.leftMargin + margin, y)

    def _draw_logo(self, canvas_obj, doc, logo):
        """Draw the logo in the page header; a missing or broken file is left out."""
        if not logo:
            return
        try:
            if os.path.exists(logo.path):
                canvas_obj.drawImage(
                    logo.path,
                    doc.leftMargin,
                    doc.height + doc.topMargin + 0.3 * inch,
                    width=1.5 * inch,
                    height=0.5 * inch,
                    preserveAspectRatio=True
                )
        except Exception:
            pass  # AC #2: no broken placeholder — graceful skip

    def create_header_footer(self, canvas_obj, doc):
        """Draw header and footer on each page"""
        canvas_obj.saveState()

        # Institution branding takes priority over the template (FR59)
        header_text, logo = '', None
        if self.institution:
            header_text, logo = str(self.institution.name), self.institution.logo
        elif self.template:
            header_text, logo = strip_tags(self.template.header_text or ''), self.template.logo
        if header_text:
            self._draw_centred(
                canvas_obj, doc, header_text[:100], 'PageHeader',
                doc.height + doc.topMargin + 0.45 * inch, margin=1.6 * inch if logo else 0,
            )
        self._draw_logo(canvas_obj, doc, logo)

        # Above the line with the time and page number
        if self.template and self.template.footer_text:
            self._draw_centred(
                canvas_obj, doc, strip_tags(self.template.footer_text)[:150], 'PageFooter', 0.68 * inch,
            )

        # Page number
        canvas_obj.setFont(BASE, 9)
        canvas_obj.drawRightString(
            doc.width + doc.leftMargin,
            0.5 * inch,
            f"Page {doc.page}"
        )

        # Generation timestamp
        canvas_obj.setFont(BASE, 8)
        canvas_obj.drawString(
            doc.leftMargin,
            0.5 * inch,
            f"Generated: {format_datetime(timezone.now())}"
        )

        canvas_obj.restoreState()

    def get_temp_path(self, filename=None):
        """Generate temp file path for PDF"""
        if filename is None:
            filename = f"{uuid.uuid4()}.pdf"

        return os.path.join(get_reports_dir('temp'), filename)

    # Building blocks of the reports

    def heading(self, text, style='CustomHeading'):
        return text_paragraph(text, self.styles[style])

    def info_table(self, rows, label_width=2.5 * inch, color=GREY):
        """Two columns: label and value. A value longer than a page is split."""
        table = Table(
            [[text_paragraph(label, _LABEL_STYLE), wrap_cell(value)] for label, value in rows],
            colWidths=[label_width, 6 * inch - label_width],
            splitInRow=1,
        )
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), color),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
        return table

    def title_and_patient(self, title, patient):
        """The start of every assessment report."""
        return [
            self.heading(title, 'CustomTitle'),
            Spacer(1, 0.2 * inch),
            text_paragraph(f"Patient: {patient.baby_name or 'N/A'}", self.styles['Normal']),
            text_paragraph(f"BHT: {patient.bht or 'N/A'}", self.styles['Normal']),
            Spacer(1, 0.2 * inch),
        ]

    def section(self, title, rows, **table_options):
        return [self.heading(title), self.info_table(rows, **table_options), Spacer(1, 0.2 * inch)]

    def build(self, story, output_path, prefix):
        """Write the PDF and return its path."""
        if output_path is None:
            output_path = self.get_temp_path(f"{prefix}_{uuid.uuid4()}.pdf")
        doc = SimpleDocTemplate(
            output_path,
            pagesize=self.page_size,
            rightMargin=72,
            leftMargin=72,
            topMargin=100,
            bottomMargin=72
        )
        doc.build(story, onFirstPage=self.create_header_footer, onLaterPages=self.create_header_footer)
        return output_path


class PatientPDFGenerator(BasePDFGenerator):
    """Patient details with a list of all assessments"""

    def generate(self, patient_id, output_path=None):
        """
        Generate the patient report

        Args:
            patient_id: Patient ID
            output_path: Optional output file path (auto-generated if None)

        Returns:
            str: Path to generated PDF file
        """
        try:
            patient = Patient.objects.get(id=patient_id)
        except Patient.DoesNotExist:
            raise ValueError(f"Patient with ID {patient_id} not found")

        def score(value):
            return 'N/A' if value is None else value

        story = [
            self.heading(f"Patient Report: {patient.baby_name or 'N/A'}", 'CustomTitle'),
            Spacer(1, 0.2 * inch),
        ]
        story += self.section("Patient Information", [
            ('Patient Name:', patient.baby_name),
            ("Mother's Name:", patient.mother_name),
            ('Gender:', patient.gender),
            ('Date of Birth:', format_datetime(patient.dob_tob)),
            ('BHT Number:', patient.bht),
            ('NNC Number:', patient.nnc_no),
        ])
        story += self.section("Birth Information", [
            ('Gestational Age:',
             f"{patient.pog_wks} weeks {patient.pog_days or 0} days" if patient.pog_wks else None),
            ('Birth Weight:', f"{patient.birth_weight} g" if patient.birth_weight else None),
            ('APGAR 1 min:', score(patient.apgar_1)),
            ('APGAR 5 min:', score(patient.apgar_5)),
            ('APGAR 10 min:', score(patient.apgar_10)),
            ('Mode of Delivery:', patient.mo_delivery),
        ])

        assessments = [
            (f'GM Assessment, {format_date(a.date_of_assessment)}', a.get_diagnosis_conclusion_display())
            for a in patient.gm_assessments.order_by('date_of_assessment')
        ] + [
            (f'HINE, {format_date(a.date_of_assessment)}', f'Score {score(a.score)}')
            for a in patient.hine_assessments.order_by('date_of_assessment')
        ] + [
            (f'Developmental, {format_date(a.date_of_assessment)}', a.result_label)
            for a in patient.developmental_assessments.order_by('date_of_assessment')
        ] + [
            (f'CDIC Record, {format_date(a.assessment_date)}', a.assessment)
            for a in patient.cdic_records.order_by('assessment_date')
        ] + [
            (f'General Paediatric, {format_date(a.assessment_date)}', a.current_problems)
            for a in patient.gpa_assessments.order_by('assessment_date')
        ]
        if assessments:
            story += self.section("Assessments", assessments)
        else:
            story += [self.heading("Assessments"),
                      text_paragraph("No assessments recorded.", self.styles['Normal'])]

        return self.build(story, output_path, f'patient_{patient_id}')


class GMAssessmentPDFGenerator(BasePDFGenerator):
    """Generate GM Assessment report PDF"""

    def generate(self, assessment_id, output_path=None):
        """
        Generate GM Assessment PDF

        Args:
            assessment_id: GMAssessment ID
            output_path: Optional output file path

        Returns:
            str: Path to generated PDF file
        """
        try:
            assessment = GMAssessment.objects.select_related('patient').prefetch_related('diagnosis').get(id=assessment_id)
        except GMAssessment.DoesNotExist:
            raise ValueError(f"GM Assessment with ID {assessment_id} not found")

        patient = assessment.patient
        days = age_in_days(patient.dob_tob, assessment.date_of_assessment)
        if days is None:
            age = 'N/A'
        elif days < 0:
            age = 'Invalid dates'
        else:
            age = f"{days // 7} weeks {days % 7} days"

        story = self.title_and_patient("GM Assessment Report", patient)
        story += self.section("Assessment Details", [
            ('Assessment Date:', format_datetime(assessment.date_of_assessment)),
            ('Age at Assessment:', age),
            ('Diagnosis Conclusion:', assessment.get_diagnosis_conclusion_display()),
            ('Management Plan:', assessment.management_plan),
        ])

        # Diagnosis details if available
        diagnosis_list = assessment.diagnosis.all()
        if diagnosis_list or assessment.diagnosis_other:
            story.append(self.heading("Diagnosis Details"))
            for dx in diagnosis_list:
                story.append(text_paragraph(f"• {dx.title}", self.styles['Normal']))
            if assessment.diagnosis_other:
                story.append(text_paragraph(f"Other: {assessment.diagnosis_other}", self.styles['Normal']))
            story.append(Spacer(1, 0.2 * inch))

        # Follow-up information
        if assessment.next_assessment_date:
            story += self.section("Follow-up Planning", [
                ('Next Assessment Date:', format_date(assessment.next_assessment_date)),
                ('Parent Informed:', yes_no(assessment.parent_informed)),
            ], color=BLUE)

        return self.build(story, output_path, f'gm_assessment_{assessment_id}')


class HINEAssessmentPDFGenerator(BasePDFGenerator):
    """Generate HINE Assessment report PDF"""

    def generate(self, assessment_id, output_path=None):
        """Generate HINE Assessment PDF"""
        try:
            assessment = HINEAssessment.objects.select_related('patient').get(id=assessment_id)
        except HINEAssessment.DoesNotExist:
            raise ValueError(f"HINE Assessment with ID {assessment_id} not found")

        story = self.title_and_patient("HINE Assessment Report", assessment.patient)
        story += self.section("Assessment Details", [
            ('Assessment Date:', format_datetime(assessment.date_of_assessment)),
            ('HINE Score:', assessment.score),
            ('Assessed By:', assessment.assessment_done_by),
            ('Comments:', assessment.comment),
        ])
        return self.build(story, output_path, f'hine_assessment_{assessment_id}')


class DAAssessmentPDFGenerator(BasePDFGenerator):
    """Generate Developmental Assessment report PDF"""

    def generate(self, assessment_id, output_path=None):
        """Generate Developmental Assessment PDF"""
        try:
            assessment = DevelopmentalAssessment.objects.select_related('patient').get(id=assessment_id)
        except DevelopmentalAssessment.DoesNotExist:
            raise ValueError(f"Developmental Assessment with ID {assessment_id} not found")

        story = self.title_and_patient("Developmental Assessment Report", assessment.patient)
        story += self.section("Assessment Details", [
            ('Assessment Date:', format_datetime(assessment.date_of_assessment)),
            ('Assessed By:', assessment.assessment_done_by),
            ('Conclusion:', assessment.result_label),
            ('Comments:', assessment.comment),
        ])
        for domain in assessment.domain_details:
            story += [
                self.heading(domain['name'], 'CustomSubHeading'),
                self.info_table([
                    ('Age Range:', format_age_range(domain['age_from'], domain['age_to'])),
                    ('Details:', domain['details']),
                ], label_width=2 * inch),
                Spacer(1, 0.2 * inch),
            ]
        return self.build(story, output_path, f'da_assessment_{assessment_id}')


class CDICAssessmentPDFGenerator(BasePDFGenerator):
    """Generate CDIC Record report PDF"""

    def generate(self, assessment_id, output_path=None):
        """Generate CDIC Record PDF"""
        try:
            assessment = CDICRecord.objects.select_related('patient').get(id=assessment_id)
        except CDICRecord.DoesNotExist:
            raise ValueError(f"CDIC Record with ID {assessment_id} not found")

        story = self.title_and_patient("CDIC Record", assessment.patient)
        story += self.section("Assessment Details", [
            ('Assessment Date:', format_date(assessment.assessment_date)),
            ('Assessed By:', assessment.assessment_done_by),
            ('Assessment:', assessment.assessment),
            ("Today's Interventions:", assessment.today_interventions),
        ])

        # Follow-up Planning
        if assessment.next_appointment_date or assessment.next_appointment_plan:
            story += self.section("Follow-up Planning", [
                ('Next Appointment:', format_datetime(assessment.next_appointment_date)),
                ('Plan:', assessment.next_appointment_plan),
            ])

        # Discharge Status
        if assessment.is_discharged or assessment.discharge_plan:
            story += self.section("Discharge Information", [
                ('Discharged:', yes_no(assessment.is_discharged)),
                ('Discharge Date:', format_date(assessment.discharge_date)),
                ('Discharged By:', assessment.discharged_by),
                ('Discharge Plan:', assessment.discharge_plan),
            ], color=GREEN)

        return self.build(story, output_path, f'cdic_record_{assessment_id}')


class GPAAssessmentPDFGenerator(BasePDFGenerator):
    """Generate GPA Assessment report PDF"""

    def generate(self, assessment_id, output_path=None):
        """Generate General Paediatric Assessment PDF"""
        try:
            assessment = GeneralPaediatricAssessment.objects.select_related(
                'patient', 'discharged_authorized_by',
            ).get(id=assessment_id)
        except GeneralPaediatricAssessment.DoesNotExist:
            raise ValueError(f"GPA Assessment with ID {assessment_id} not found")

        story = self.title_and_patient("General Paediatric Assessment", assessment.patient)
        story += self.section("Assessment Information", [
            ('Assessment Date:', format_datetime(assessment.assessment_date)),
            ('Healthcare Provider:', assessment.healthcare_provider),
        ])
        story += self.section("Clinical Assessment", [
            ('Current Problems:', assessment.current_problems),
            ('Physical Examination:', assessment.physical_examination),
            ('Investigation Summary:', assessment.investigation_summary),
            ('Prescribed Medications:', assessment.prescribed_medications),
            ('Next Plan/Goals:', assessment.next_plan),
        ])

        # Follow-up
        if assessment.next_assessment_date:
            story += self.section("Follow-up Planning", [
                ('Next Assessment Date:', format_datetime(assessment.next_assessment_date)),
            ], color=BLUE)

        if assessment.is_discharged or assessment.discharge_plan:
            authorized_by = assessment.discharged_authorized_by
            story += self.section("Discharge Information", [
                ('Discharged:', yes_no(assessment.is_discharged)),
                ('Authorized By:', authorized_by and (authorized_by.get_full_name() or authorized_by.username)),
                ('Discharge Plan:', assessment.discharge_plan),
            ], color=GREEN)

        return self.build(story, output_path, f'gpa_assessment_{assessment_id}')
