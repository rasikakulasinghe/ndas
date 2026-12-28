"""
Excel Report Generation Utilities

This module contains Excel generator classes for creating data export reports
using openpyxl for research and statistical analysis.
"""

import logging
import re
import os
import uuid
from datetime import datetime, time

from django.db.models import Count, Q
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

from ndas.custom_codes.choice import SubscriptionStatus
from ndas.custom_codes.custom_methods import escape_excel_formula, escape_excel_row
from patients.models import (
    Patient, GMAssessment, HINEAssessment,
    DevelopmentalAssessment, CDICRecord, GeneralPaediatricAssessment
)
from reports.utils.dates import age_in_days
from reports.utils.storage import get_reports_dir

logger = logging.getLogger(__name__)


class ExcelReportGenerator:
    """Generate Excel reports for research data exports"""

    def __init__(self):
        """Initialize Excel generator"""
        self.workbook = None

    @staticmethod
    def make_naive(dt):
        """
        Convert timezone-aware datetime to naive datetime for Excel compatibility

        Args:
            dt: datetime object (can be aware or naive)

        Returns:
            Naive datetime object or original value if not datetime
        """
        if dt is None:
            return None
        if hasattr(dt, 'tzinfo') and dt.tzinfo is not None:
            # Convert to local time and remove timezone info
            return timezone.localtime(dt).replace(tzinfo=None)
        return dt

    @staticmethod
    def sanitize_row(row):
        """
        Escape spreadsheet formula injection in every cell of a data row
        before ws.append(). See ndas.custom_codes.custom_methods.escape_excel_row.
        """
        return escape_excel_row(row)

    @staticmethod
    def anonymize_value(value, field_name, patient_id):
        """
        Replace names and hospital numbers with a code (form option "Remove names
        and hospital numbers"). This does not make the export anonymous.

        Args:
            value: Original field value
            field_name: Name of the field being anonymized
            patient_id: Patient ID for generating consistent anonymous IDs

        Returns:
            The code, or the original value if the field is not an identifier
        """
        # Fields that should be anonymized
        anonymizable_fields = ['baby_name', 'mother_name', 'bht', 'nnc_no', 'ptc_no', 'pc_no', 'pin', 'disk_no']

        if field_name in anonymizable_fields:
            if field_name == 'baby_name':
                return f'PATIENT_{patient_id:03d}'
            elif field_name == 'mother_name':
                return f'MOTHER_{patient_id:03d}'
            elif field_name in ['bht', 'nnc_no', 'ptc_no', 'pc_no', 'pin', 'disk_no']:
                return f'ANON_{field_name.upper()}_{patient_id:03d}'

        return value

    @classmethod
    def patient_identifier(cls, patient, field_name, anonymize):
        """Identifier cell value for an assessment row, anonymized when requested."""
        value = getattr(patient, field_name, None) or ''
        if anonymize:
            return cls.anonymize_value(value, field_name, patient.id)
        return value

    def unique_sheet_name(self, name):
        """Excel-safe, unique sheet title: no []:*?/\\, at most 31 characters."""
        cleaned = re.sub(r'[\[\]:*?/\\\x00-\x1f]', ' ', str(name or '')).strip().strip("'") or 'Institution'
        base = cleaned[:31]
        candidate, n = base, 2
        existing = {title.lower() for title in self.workbook.sheetnames}
        while candidate.lower() in existing:
            suffix = f' ({n})'
            candidate = base[:31 - len(suffix)] + suffix
            n += 1
        return candidate

    def get_field_header_map(self):
        """
        Get mapping of field names to human-readable headers

        Returns:
            dict: Mapping of field names to display headers
        """
        return {
            'id': 'ID',
            'baby_name': 'Baby Name',
            'mother_name': 'Mother Name',
            'bht': 'BHT',
            'nnc_no': 'NNC',
            'ptc_no': 'PTC',
            'pc_no': 'PC',
            'pin': 'PIN',
            'disk_no': 'Disk No',
            'sex': 'Gender',
            'dob_tob': 'Date/Time of Birth',
            'pog_wks': 'Gestational Age (weeks)',
            'pog_days': 'Gestational Age (days)',
            'mode_of_delivery': 'Mode of Delivery',
            'apgar_1': 'APGAR 1min',
            'apgar_5': 'APGAR 5min',
            'apgar_10': 'APGAR 10min',
            'resuscitated': 'Resuscitated',
            'created_at': 'Created At',
            'updated_at': 'Updated At',
        }

    @staticmethod
    def age_cells(assessment):
        """[weeks, days] from birth to the assessment, blank if it cannot be calculated."""
        days = age_in_days(assessment.patient.dob_tob, assessment.date_of_assessment)
        return ['', ''] if days is None or days < 0 else [days // 7, days % 7]

    def apply_advanced_filters(self, queryset, filters, model_type='patient'):
        """
        Apply the filters that concern the queryset's own model. generate()
        combines them into one patient group for all sheets.

        Args:
            queryset: Django queryset to filter
            filters: Dict of filter parameters
            model_type: Type of model ('patient', 'gm', 'hine')

        Returns:
            Filtered queryset
        """
        if not filters:
            return queryset

        if model_type == 'patient':
            # Gestational age filter
            if 'pog_min' in filters:
                queryset = queryset.filter(pog_wks__gte=filters['pog_min'])
            if 'pog_max' in filters:
                queryset = queryset.filter(pog_wks__lte=filters['pog_max'])

            # APGAR score filter
            # Only the known timepoints: the value becomes a field-name suffix
            if str(filters.get('apgar_timepoint')) in ('1', '5', '10'):
                timepoint = str(filters['apgar_timepoint'])
                field_name = f'apgar_{timepoint}'
                if 'apgar_min' in filters:
                    queryset = queryset.filter(**{f'{field_name}__gte': filters['apgar_min']})
                if 'apgar_max' in filters:
                    queryset = queryset.filter(**{f'{field_name}__lte': filters['apgar_max']})

            # Gender filter
            if 'gender' in filters:
                queryset = queryset.filter(gender__in=filters['gender'])

            # Resuscitation status filter
            if 'resuscitation_status' in filters:
                resus_values = []
                if 'yes' in filters['resuscitation_status']:
                    resus_values.append(True)
                if 'no' in filters['resuscitation_status']:
                    resus_values.append(False)
                if resus_values:
                    queryset = queryset.filter(resuscitated__in=resus_values)

        elif model_type == 'gm':
            if 'gm_diagnosis' in filters:
                queryset = queryset.filter(diagnosis_conclusion__in=filters['gm_diagnosis'])

        elif model_type == 'hine':
            if 'hine_score_min' in filters:
                queryset = queryset.filter(score__gte=filters['hine_score_min'])
            if 'hine_score_max' in filters:
                queryset = queryset.filter(score__lte=filters['hine_score_max'])

        return queryset

    def create_workbook(self):
        """Initialize new workbook"""
        self.workbook = Workbook()
        # Remove default sheet
        if 'Sheet' in self.workbook.sheetnames:
            del self.workbook['Sheet']

    def calculate_quality_metrics(self, querysets):
        """
        Calculate data quality metrics from the rows of the workbook

        Args:
            querysets: Dict of sheet name -> exported queryset

        Returns:
            dict: Quality metrics with status and notes
        """
        metrics = {}

        def add(name, count, total, good, warning, notes):
            percentage = count / total * 100
            metrics[name] = {
                'value': f'{percentage:.1f}%',
                'status': 'Good' if percentage >= good else 'Warning' if percentage >= warning else 'Critical',
                'notes': f'{count}/{total} {notes}',
            }

        patients = querysets.get('Patients')
        total_patients = patients.count() if patients is not None else 0
        if total_patients:
            complete_birth_data = patients.filter(
                pog_wks__isnull=False,
                apgar_1__isnull=False,
                apgar_5__isnull=False,
                dob_tob__isnull=False
            ).count()
            add('Patient Birth Data Completeness', complete_birth_data, total_patients, 80, 50,
                'patients have complete birth data')

            assessments = [qs for name, qs in querysets.items() if name != 'Patients']
            if assessments:
                has_assessment = Q()
                for queryset in assessments:
                    has_assessment |= Q(pk__in=queryset.order_by().values('patient_id'))
                add('Patient Assessment Coverage', patients.filter(has_assessment).count(), total_patients,
                    60, 30, 'patients have an assessment in this workbook')

        gm_assessments = querysets.get('GM Assessments')
        gm_total = gm_assessments.count() if gm_assessments is not None else 0
        if gm_total:
            planned = gm_assessments.exclude(
                Q(management_plan__isnull=True) | Q(management_plan='')
            ).count()
            add('GM Assessments With a Management Plan', planned, gm_total, 90, 0,
                'GM assessments have a management plan recorded')

        return metrics

    def style_header_row(self, worksheet, row_num=1):
        """Apply styling to header row"""
        header_fill = PatternFill(
            start_color='4472C4',
            end_color='4472C4',
            fill_type='solid'
        )
        header_font = Font(bold=True, color='FFFFFF', size=11)
        header_alignment = Alignment(horizontal='center', vertical='center')

        for cell in worksheet[row_num]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment

    def auto_adjust_column_widths(self, worksheet):
        """Auto-adjust column widths based on content (optimized)"""
        # Optimized: Calculate max width from header + sample rows instead of all rows
        for idx, column in enumerate(worksheet.columns, 1):
            max_length = 0
            column_letter = get_column_letter(idx)

            # Check header (row 1)
            header_cell = worksheet.cell(row=1, column=idx)
            if header_cell.value:
                max_length = len(str(header_cell.value))

            # Sample first 100 rows for width calculation (performance optimization)
            sample_size = min(100, worksheet.max_row)
            for row_num in range(2, sample_size + 1):
                cell = worksheet.cell(row=row_num, column=idx)
                try:
                    if cell.value:
                        max_length = max(max_length, len(str(cell.value)))
                except (TypeError, ValueError):
                    pass

            adjusted_width = min(max_length + 2, 50)  # Max width 50
            worksheet.column_dimensions[column_letter].width = adjusted_width

    def add_patients_sheet(self, workbook, queryset, selected_fields=None, anonymize=False):
        """
        Add comprehensive Patients worksheet with customizable fields and anonymization

        Args:
            workbook: Openpyxl workbook object
            queryset: Patient queryset
            selected_fields: List of field names to include (None = all fields)
            anonymize: Boolean, whether to replace names and hospital numbers

        Raises:
            ValueError: if selected_fields names no known field. Exporting every
                field instead would include the names nobody asked for.
        """
        ws = workbook.create_sheet("Patients")

        # Get field header map
        field_header_map = self.get_field_header_map()

        # Allow-list: only known fields can be exported. An unknown name (from
        # a crafted POST) would otherwise reach the row builder unchecked and
        # export data the anonymizer never sees (ADV-30, EDGE-34).
        # The report builder form posts the model field name `mo_delivery`.
        field_aliases = {'mo_delivery': 'mode_of_delivery'}
        if selected_fields is None:
            selected_fields = field_header_map
        selected_fields = list(dict.fromkeys(
            field_aliases.get(field, field) for field in selected_fields
            if isinstance(field, str)
            and field_aliases.get(field, field) in field_header_map
        ))
        if not selected_fields:
            raise ValueError('No known patient field selected')

        # Build headers based on selected fields
        headers = [field_header_map[field] for field in selected_fields]
        ws.append(headers)

        # Style header
        self.style_header_row(ws)

        # Data rows with selected fields
        for patient in queryset:
            row = []
            for field in selected_fields:
                value = None

                # Get field value
                if field == 'id':
                    value = patient.id
                elif field == 'baby_name':
                    value = patient.baby_name or ''
                elif field == 'mother_name':
                    value = patient.mother_name or ''
                elif field == 'bht':
                    value = patient.bht or ''
                elif field == 'nnc_no':
                    value = patient.nnc_no or ''
                elif field == 'ptc_no':
                    value = patient.ptc_no or ''
                elif field == 'pc_no':
                    value = patient.pc_no or ''
                elif field == 'pin':
                    value = patient.pin or ''
                elif field == 'disk_no':
                    value = patient.disk_no or ''
                elif field == 'sex':
                    value = patient.gender or ''
                elif field == 'dob_tob':
                    value = self.make_naive(patient.dob_tob)
                elif field == 'pog_wks':
                    value = patient.pog_wks
                elif field == 'pog_days':
                    value = patient.pog_days
                elif field == 'mode_of_delivery':
                    value = patient.mo_delivery or ''
                elif field == 'apgar_1':
                    value = patient.apgar_1
                elif field == 'apgar_5':
                    value = patient.apgar_5
                elif field == 'apgar_10':
                    value = patient.apgar_10
                elif field == 'resuscitated':
                    value = patient.resuscitated
                elif field == 'created_at':
                    value = self.make_naive(patient.created_at)
                elif field == 'updated_at':
                    value = self.make_naive(patient.updated_at)

                # Apply anonymization if enabled
                if anonymize:
                    value = self.anonymize_value(value, field, patient.id)

                row.append(value)

            ws.append(self.sanitize_row(row))

        # Auto-adjust widths
        self.auto_adjust_column_widths(ws)

    def add_gm_assessments_sheet(self, workbook, queryset, anonymize=False):
        """Add GM Assessments worksheet"""
        ws = workbook.create_sheet("GM Assessments")

        # Headers
        headers = [
            'ID', 'Patient BHT', 'Patient Name', 'Assessment Date',
            'Age at Assessment (weeks)', 'Age at Assessment (days)',
            'Classification', 'Created At'
        ]
        ws.append(headers)

        # Style header
        self.style_header_row(ws)

        # Data rows
        for assessment in queryset.select_related('patient'):
            row = [
                assessment.id,
                self.patient_identifier(assessment.patient, 'bht', anonymize),
                self.patient_identifier(assessment.patient, 'baby_name', anonymize),
                self.make_naive(assessment.date_of_assessment),
                *self.age_cells(assessment),
                assessment.diagnosis_conclusion,
                self.make_naive(assessment.created_at),
            ]
            ws.append(self.sanitize_row(row))

        # Auto-adjust widths
        self.auto_adjust_column_widths(ws)

    def add_hine_assessments_sheet(self, workbook, queryset, anonymize=False):
        """Add HINE Assessments worksheet"""
        ws = workbook.create_sheet("HINE Assessments")

        # Headers
        headers = [
            'ID', 'Patient BHT', 'Patient Name', 'Assessment Date',
            'Age at Assessment (weeks)', 'Age at Assessment (days)',
            'Total Score', 'Created At'
        ]
        ws.append(headers)

        # Style header
        self.style_header_row(ws)

        # Data rows
        for assessment in queryset.select_related('patient'):
            row = [
                assessment.id,
                self.patient_identifier(assessment.patient, 'bht', anonymize),
                self.patient_identifier(assessment.patient, 'baby_name', anonymize),
                self.make_naive(assessment.date_of_assessment),
                *self.age_cells(assessment),
                assessment.score,
                self.make_naive(assessment.created_at),
            ]
            ws.append(self.sanitize_row(row))

        # Auto-adjust widths
        self.auto_adjust_column_widths(ws)

    def add_developmental_assessments_sheet(self, workbook, queryset, anonymize=False):
        """Add Developmental Assessments worksheet"""
        ws = workbook.create_sheet("Developmental Assessments")

        # Headers
        headers = [
            'ID', 'Patient BHT', 'Patient Name', 'Assessment Date',
            'GM Age From (months)', 'GM Age To (months)', 'GM Details',
            'FMV Age From (months)', 'FMV Age To (months)', 'FMV Details',
            'Language Age From (months)', 'Language Age To (months)', 'Language Details',
            'Social Age From (months)', 'Social Age To (months)', 'Social Details',
            'Created At', 'Added By'
        ]
        ws.append(headers)
        self.style_header_row(ws)

        # Data rows
        for assessment in queryset.select_related('patient', 'added_by'):
            row = [
                assessment.id,
                self.patient_identifier(assessment.patient, 'bht', anonymize),
                self.patient_identifier(assessment.patient, 'baby_name', anonymize),
                self.make_naive(assessment.date_of_assessment),
                assessment.gm_age_from,
                assessment.gm_age_to,
                assessment.gm_details or '',
                assessment.fmv_age_from,
                assessment.fmv_age_to,
                assessment.fmv_details or '',
                assessment.hsl_age_from,
                assessment.hsl_age_to,
                assessment.hsl_details or '',
                assessment.seb_age_from,
                assessment.seb_age_to,
                assessment.seb_details or '',
                self.make_naive(assessment.created_at),
                assessment.added_by.username if assessment.added_by else '',
            ]
            ws.append(self.sanitize_row(row))

        self.auto_adjust_column_widths(ws)

    def add_cdic_records_sheet(self, workbook, queryset, anonymize=False):
        """Add CDIC Records worksheet"""
        ws = workbook.create_sheet("CDIC Records")

        # Headers
        headers = [
            'ID', 'Patient BHT', 'Patient Name', 'Assessment Date',
            'Assessment Done By', 'Assessment', 'Today Interventions',
            'Next Appointment Date', 'Next Appointment Plan',
            'Is Discharged', 'Discharge Date', 'Discharged By', 'Discharge Plan',
            'Created At', 'Added By'
        ]
        ws.append(headers)
        self.style_header_row(ws)

        # Data rows
        for record in queryset.select_related('patient', 'added_by'):
            row = [
                record.id,
                self.patient_identifier(record.patient, 'bht', anonymize),
                self.patient_identifier(record.patient, 'baby_name', anonymize),
                self.make_naive(record.assessment_date) if record.assessment_date else '',
                record.assessment_done_by or '',
                record.assessment or '',
                record.today_interventions or '',
                self.make_naive(record.next_appointment_date),
                record.next_appointment_plan or '',
                record.is_discharged,
                self.make_naive(record.discharge_date) if record.discharge_date else '',
                record.discharged_by or '',
                record.discharge_plan or '',
                self.make_naive(record.created_at),
                record.added_by.username if record.added_by else '',
            ]
            ws.append(self.sanitize_row(row))

        self.auto_adjust_column_widths(ws)

    def add_gpa_assessments_sheet(self, workbook, queryset, anonymize=False):
        """Add General Paediatric Assessments worksheet"""
        ws = workbook.create_sheet("GPA Assessments")

        # Headers
        headers = [
            'ID', 'Patient BHT', 'Patient Name', 'Assessment Date',
            'Healthcare Provider', 'Current Problems', 'Physical Examination',
            'Investigation Summary', 'Prescribed Medications', 'Next Plan',
            'Next Assessment Date', 'Is Discharged', 'Discharge Authorized By', 'Discharge Plan',
            'Created At', 'Added By'
        ]
        ws.append(headers)
        self.style_header_row(ws)

        # Data rows
        for assessment in queryset.select_related('patient', 'added_by', 'discharged_authorized_by'):
            row = [
                assessment.id,
                self.patient_identifier(assessment.patient, 'bht', anonymize),
                self.patient_identifier(assessment.patient, 'baby_name', anonymize),
                self.make_naive(assessment.assessment_date),
                assessment.healthcare_provider or '',
                assessment.current_problems or '',
                assessment.physical_examination or '',
                assessment.investigation_summary or '',
                assessment.prescribed_medications or '',
                assessment.next_plan or '',
                self.make_naive(assessment.next_assessment_date),
                assessment.is_discharged,
                assessment.discharged_authorized_by.username if assessment.discharged_authorized_by else '',
                assessment.discharge_plan or '',
                self.make_naive(assessment.created_at),
                assessment.added_by.username if assessment.added_by else '',
            ]
            ws.append(self.sanitize_row(row))

        self.auto_adjust_column_widths(ws)

    def add_summary_statistics_sheet(self, workbook, metadata):
        """
        Add statistical summary sheet for researchers

        Args:
            workbook: Openpyxl workbook object
            metadata: Dict containing sheet counts and statistics

        Unlike the other add_*_sheet methods, this one writes cells directly
        (ws['A1'] = ...) instead of via ws.append(self.sanitize_row(row)).
        Safe today because `metadata` only ever carries generator-produced
        values (dates, counts) — never user free text — but if a free-text
        field (e.g. a custom report title) is ever added here, it MUST go
        through escape_excel_formula() first.
        """
        ws = workbook.create_sheet("Summary Statistics", 0)  # Make it the first sheet

        # Title
        title_font = Font(bold=True, size=14, color='1F4E78')
        ws['A1'] = 'NDAS Research Export - Summary Statistics'
        ws['A1'].font = title_font
        ws.merge_cells('A1:D1')

        # Generation info
        ws['A3'] = 'Generated:'
        ws['B3'] = timezone.localtime().strftime('%Y-%m-%d %H:%M:%S')
        ws['A4'] = 'Date Range:'
        ws['B4'] = f"{metadata.get('start_date', 'All')} to {metadata.get('end_date', 'All')}"

        # Record counts
        ws['A7'] = 'Dataset'
        ws['B7'] = 'Record Count'
        ws['C7'] = 'Percentage'
        ws['D7'] = 'Status'
        self.style_header_row(ws, row_num=7)

        row = 8
        total_records = metadata.get('total_records', 0)

        for sheet_name, count in metadata.get('sheets', {}).items():
            ws[f'A{row}'] = sheet_name
            ws[f'B{row}'] = count
            ws[f'C{row}'] = f"{(count/total_records*100):.1f}%" if total_records > 0 else '0%'
            ws[f'D{row}'] = 'Complete' if count > 0 else 'No Data'

            # Color code status
            if count > 0:
                ws[f'D{row}'].fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
            else:
                ws[f'D{row}'].fill = PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid')

            row += 1

        # Total row
        ws[f'A{row}'] = 'TOTAL'
        ws[f'A{row}'].font = Font(bold=True)
        ws[f'B{row}'] = total_records
        ws[f'B{row}'].font = Font(bold=True)
        ws[f'C{row}'] = '100%'
        ws[f'C{row}'].font = Font(bold=True)

        # Data Quality Metrics
        row += 3
        ws[f'A{row}'] = 'Data Quality Assessment:'
        ws[f'A{row}'].font = Font(bold=True, size=12)
        row += 2

        ws[f'A{row}'] = 'Quality Metric'
        ws[f'B{row}'] = 'Value'
        ws[f'C{row}'] = 'Status'
        ws[f'D{row}'] = 'Notes'
        self.style_header_row(ws, row_num=row)
        row += 1

        # Quality metrics from metadata
        quality_metrics = metadata.get('quality_metrics', {})

        for metric_name, metric_data in quality_metrics.items():
            ws[f'A{row}'] = metric_name
            ws[f'B{row}'] = metric_data.get('value', 'N/A')
            ws[f'C{row}'] = metric_data.get('status', 'Unknown')
            ws[f'D{row}'] = metric_data.get('notes', '')

            # Color code quality status
            status = metric_data.get('status', '').lower()
            if status == 'good':
                ws[f'C{row}'].fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
            elif status == 'warning':
                ws[f'C{row}'].fill = PatternFill(start_color='FFEB9C', end_color='FFEB9C', fill_type='solid')
            elif status == 'critical':
                ws[f'C{row}'].fill = PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid')

            row += 1

        # General data quality notes
        row += 2
        ws[f'A{row}'] = 'Data Quality Notes:'
        ws[f'A{row}'].font = Font(bold=True, size=12)
        row += 1
        ws[f'A{row}'] = '• All timestamps are in local system time'
        row += 1
        ws[f'A{row}'] = '• Empty cells indicate missing/not applicable data'
        row += 1
        ws[f'A{row}'] = '• For research use, verify data completeness before analysis'
        row += 1
        if metadata.get('names_removed'):
            ws[f'A{row}'] = (
                '• Names and hospital numbers were replaced with codes. This export is NOT anonymous: '
                'record IDs, birth dates, notes and staff names can still identify patients'
            )
        else:
            ws[f'A{row}'] = '• Names and hospital numbers were not removed from this export'
        row += 1
        ws[f'A{row}'] = '• Data quality metrics assess completeness and consistency'

        # Column widths
        ws.column_dimensions['A'].width = 35
        ws.column_dimensions['B'].width = 15
        ws.column_dimensions['C'].width = 15
        ws.column_dimensions['D'].width = 40

    def generate(self, output_path=None, start_date=None, end_date=None, parameters=None, institution=None):
        """
        Generate Excel report with selected data

        Args:
            output_path: Optional output file path
            start_date: Optional start date filter
            end_date: Optional end date filter
            parameters: Dict of what to include {'patients': bool, 'gm_assessments': bool, ...}

        Returns:
            tuple: (file_path, metadata dict with counts)
        """
        if parameters is None:
            parameters = {
                'patients': True,
                'gm_assessments': True,
                'hine_assessments': True,
                'developmental_assessments': True,
                'cdic_records': True,
                'gpa_assessments': True,
            }

        # Generate output path
        if output_path is None:
            filename = f"report_{uuid.uuid4()}.xlsx"
            output_path = os.path.join(get_reports_dir('temp'), filename)

        # Create workbook
        self.create_workbook()

        # Whole local days
        start_datetime = timezone.make_aware(datetime.combine(start_date, time.min)) if start_date else None
        end_datetime = timezone.make_aware(datetime.combine(end_date, time.max)) if end_date else None

        def in_range(queryset, field, start, end):
            if start:
                queryset = queryset.filter(**{f'{field}__gte': start})
            if end:
                queryset = queryset.filter(**{f'{field}__lte': end})
            return queryset

        filters = parameters.get('filters') or {}

        # Applies to every sheet that shows patient identifiers
        anonymize = parameters.get('anonymize_data', False)

        # One patient group for all sheets: patients who meet the patient filters
        # and, if asked for, have a matching GM and a matching HINE in the range.
        # institution=None -> all institutions (Phase 1 safe, deliberate)
        group = self.apply_advanced_filters(
            Patient.objects.for_institution(institution), filters, 'patient',
        )
        gm = self.apply_advanced_filters(
            in_range(GMAssessment.objects.all(), 'date_of_assessment', start_datetime, end_datetime),
            filters, 'gm',
        )
        hine = self.apply_advanced_filters(
            in_range(HINEAssessment.objects.all(), 'date_of_assessment', start_datetime, end_datetime),
            filters, 'hine',
        )
        if 'gm_diagnosis' in filters:
            group = group.filter(pk__in=gm.order_by().values('patient_id'))
        if 'hine_score_min' in filters or 'hine_score_max' in filters:
            group = group.filter(pk__in=hine.order_by().values('patient_id'))
        group_ids = group.order_by().values('pk')

        # Parameter -> sheet name, rows, method that adds the sheet
        sheets = {
            'patients': (
                'Patients', in_range(group, 'created_at', start_datetime, end_datetime),
                lambda workbook, queryset, anonymize: self.add_patients_sheet(
                    workbook, queryset, parameters.get('patient_fields'), anonymize),
            ),
            'gm_assessments': ('GM Assessments', gm, self.add_gm_assessments_sheet),
            'hine_assessments': ('HINE Assessments', hine, self.add_hine_assessments_sheet),
            'developmental_assessments': (
                'Developmental Assessments',
                in_range(DevelopmentalAssessment.objects.all(), 'date_of_assessment', start_datetime, end_datetime),
                self.add_developmental_assessments_sheet,
            ),
            # The CDIC assessment date has no time
            'cdic_records': (
                'CDIC Records',
                in_range(CDICRecord.objects.all(), 'assessment_date', start_date, end_date),
                self.add_cdic_records_sheet,
            ),
            'gpa_assessments': (
                'GPA Assessments',
                in_range(GeneralPaediatricAssessment.objects.all(), 'assessment_date', start_datetime, end_datetime),
                self.add_gpa_assessments_sheet,
            ),
        }

        metadata = {
            'sheets': {},
            'total_records': 0,
            'start_date': start_date.strftime('%Y-%m-%d') if start_date else 'All',
            'end_date': end_date.strftime('%Y-%m-%d') if end_date else 'All',
            'names_removed': anonymize,
        }
        exported = {}
        for parameter, (name, queryset, add_sheet) in sheets.items():
            if not parameters.get(parameter, False):
                continue
            if parameter != 'patients':
                queryset = queryset.filter(patient__in=group_ids)
            add_sheet(self.workbook, queryset, anonymize=anonymize)
            exported[name] = queryset
            metadata['sheets'][name] = queryset.count()
        metadata['total_records'] = sum(metadata['sheets'].values())
        metadata['quality_metrics'] = self.calculate_quality_metrics(exported)

        # Add summary statistics sheet (first sheet)
        self.add_summary_statistics_sheet(self.workbook, metadata)

        # Save workbook
        self.workbook.save(output_path)

        return output_path, metadata

    # ─── Story 2.5 — Institution-scoped aggregate exports ─────────────────────

    def per_institution_aggregate(self, institution):
        """
        Generate a multi-sheet Excel workbook for one institution's full data.
        Sheet 1: Summary | Sheet 2: Patients | Sheet 3+: Assessment types.

        Args:
            institution: Institution model instance (the target institution)

        Returns:
            (output_path, metadata) tuple
        """
        from institution.models import Institution as InstitutionModel

        self.workbook = Workbook()
        # Remove default empty sheet
        if 'Sheet' in self.workbook.sheetnames:
            del self.workbook['Sheet']

        # ── Patients sheet ─────────────────────────────────────────────────
        patients_qs = Patient.objects.filter(
            institution=institution
        ).select_related('added_by')

        ws_patients = self.workbook.create_sheet("Patients")
        patient_headers = ['ID', 'Name', 'BHT', 'NNC', 'Gender', 'DOB', 'Gestational Age (wks)', 'Created At']
        for col_num, header in enumerate(patient_headers, 1):
            cell = ws_patients.cell(row=1, column=col_num, value=header)
            cell.font = Font(bold=True)
        for patient in patients_qs:
            ws_patients.append(self.sanitize_row([
                patient.id,
                patient.baby_name,
                patient.bht,
                patient.nnc_no,
                patient.gender,
                self.make_naive(patient.dob_tob),
                patient.pog_wks,
                self.make_naive(patient.created_at),
            ]))

        # ── Assessment sheets (scoped to this institution's patients) ───────
        patient_ids = patients_qs.values_list('id', flat=True)

        for model_cls, sheet_name in [
            (GMAssessment, 'GMA'),
            (HINEAssessment, 'HINE'),
            (CDICRecord, 'CDIC'),
            (GeneralPaediatricAssessment, 'GPA'),
            (DevelopmentalAssessment, 'DA'),
        ]:
            ws = self.workbook.create_sheet(sheet_name)
            qs = model_cls.objects.filter(patient_id__in=patient_ids).select_related('patient')
            ws.cell(row=1, column=1, value='Patient ID').font = Font(bold=True)
            ws.cell(row=1, column=2, value='Patient Name').font = Font(bold=True)
            ws.cell(row=1, column=3, value='Created At').font = Font(bold=True)
            for rec in qs:
                ws.append(self.sanitize_row([
                    rec.patient_id,
                    rec.patient.baby_name,
                    self.make_naive(rec.created_at),
                ]))

        # ── Summary sheet (first) ─────────────────────────────────────────
        ws_summary = self.workbook.create_sheet("Summary", 0)
        ws_summary.cell(row=1, column=1, value="Per-Institution Report").font = Font(bold=True, size=14)
        ws_summary.cell(row=2, column=1, value=escape_excel_formula(f"Institution: {institution.name}"))
        ws_summary.cell(row=3, column=1, value=f"Slug: {institution.slug}")
        ws_summary.cell(row=4, column=1, value=f"Generated: {timezone.localtime().strftime('%Y-%m-%d %H:%M:%S')}")
        ws_summary.cell(row=6, column=1, value="Total Patients").font = Font(bold=True)
        ws_summary.cell(row=6, column=2, value=patients_qs.count())

        # ── Save ─────────────────────────────────────────────────────────
        output_dir = get_reports_dir('institution')
        output_path = os.path.join(output_dir, f"{institution.slug}_{uuid.uuid4().hex}.xlsx")
        self.workbook.save(output_path)

        metadata = {
            'institution': institution.name,
            'total_records': patients_qs.count(),
        }
        return output_path, metadata

    def cross_institution_aggregate(self):
        """
        Generate an aggregate summary workbook across ALL institutions.
        One row per institution with patient count, assessment volumes, subscription status.

        Returns:
            (output_path, metadata) tuple
        """
        from institution.models import Institution as InstitutionModel

        self.workbook = Workbook()
        if 'Sheet' in self.workbook.sheetnames:
            del self.workbook['Sheet']

        ws = self.workbook.create_sheet("Network Summary")
        headers = [
            'Institution', 'Slug', 'Subscription Status', 'Is Active',
            'Total Patients', 'Total Users',
            'GMA Assessments', 'HINE Assessments', 'CDIC Records',
            'GPA Assessments', 'DA Assessments',
        ]
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_num, value=header)
            cell.font = Font(bold=True)

        # Each model is counted by itself: joined in one query, the rows multiply.
        institutions = list(InstitutionModel.objects.order_by('name'))
        for attribute, model, path in (
            ('patient_count', Patient, 'institution'),
            ('user_count', InstitutionModel._meta.get_field('users').related_model, 'institution'),
            ('gma_count', GMAssessment, 'patient__institution'),
            ('hine_count', HINEAssessment, 'patient__institution'),
            ('cdic_count', CDICRecord, 'patient__institution'),
            ('gpa_count', GeneralPaediatricAssessment, 'patient__institution'),
            ('da_count', DevelopmentalAssessment, 'patient__institution'),
        ):
            counts = dict(
                model.objects.order_by().values_list(path).annotate(rows=Count('pk'))
            )
            for inst in institutions:
                setattr(inst, attribute, counts.get(inst.pk, 0))

        for inst in institutions:
            gma, hine, cdic = inst.gma_count, inst.hine_count, inst.cdic_count
            gpa, da = inst.gpa_count, inst.da_count

            ws.append(self.sanitize_row([
                inst.name,
                inst.slug,
                inst.current_subscription_status,
                inst.is_active,
                inst.patient_count,
                inst.user_count,
                gma, hine, cdic, gpa, da,
            ]))

        # Grand totals row (bold)
        last_data_row = ws.max_row
        totals_row = last_data_row + 1
        ws.cell(row=totals_row, column=1, value='NETWORK TOTAL').font = Font(bold=True)
        ws.cell(row=totals_row, column=2, value='').font = Font(bold=True)
        ws.cell(row=totals_row, column=3, value='').font = Font(bold=True)
        # Sum the count columns 5-11 (column 4 is "Is Active") from row 2 to last_data_row
        for col_idx in range(5, 12):
            col_letter = ws.cell(row=2, column=col_idx).column_letter
            ws.cell(row=totals_row, column=col_idx,
                    value=f'=SUM({col_letter}2:{col_letter}{last_data_row})').font = Font(bold=True)

        ws.cell(row=totals_row + 2, column=1, value="Report Generated").font = Font(bold=True)
        ws.cell(row=totals_row + 2, column=2, value=timezone.localtime().strftime('%Y-%m-%d %H:%M:%S'))

        # ── AC #2: Per-institution breakdown sheets (Sheets 2..N) ────────────
        for inst in institutions:
            # Excel sheet names max 31 chars
            ws_inst = self.workbook.create_sheet(self.unique_sheet_name(inst.name))

            ws_inst.cell(
                row=1, column=1, value=escape_excel_formula(f'{inst.name} — Summary')
            ).font = Font(bold=True, size=12)
            ws_inst.cell(row=2, column=1, value=f'Subscription: {SubscriptionStatus(inst.current_subscription_status).label}')
            ws_inst.cell(row=3, column=1, value=f'Slug: {inst.slug}')

            # Assessment summary table
            summary_headers = ['Category', 'Count']
            ws_inst.cell(row=5, column=1, value=summary_headers[0]).font = Font(bold=True)
            ws_inst.cell(row=5, column=2, value=summary_headers[1]).font = Font(bold=True)

            patient_count = inst.patient_count
            gma_c, hine_c, cdic_c = inst.gma_count, inst.hine_count, inst.cdic_count
            gpa_c, da_c = inst.gpa_count, inst.da_count

            rows = [
                ('Patients', patient_count),
                ('GMA Assessments', gma_c),
                ('HINE Assessments', hine_c),
                ('CDIC Records', cdic_c),
                ('GPA Assessments', gpa_c),
                ('Developmental Assessments', da_c),
                ('Total Assessments', gma_c + hine_c + cdic_c + gpa_c + da_c),
            ]
            for r_idx, (label, count) in enumerate(rows, 6):
                ws_inst.cell(row=r_idx, column=1, value=label)
                ws_inst.cell(row=r_idx, column=2, value=count)

            ws_inst.column_dimensions['A'].width = 30
            ws_inst.column_dimensions['B'].width = 12

        output_dir = get_reports_dir('network')
        output_path = os.path.join(output_dir, f"network_{uuid.uuid4().hex}.xlsx")
        self.workbook.save(output_path)

        metadata = {
            'scope': 'cross_institution',
            'total_institutions': len(institutions),
        }
        return output_path, metadata
