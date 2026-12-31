"""Reports and exports: findings of the 2026-12-25 code review (CR-09)."""
import os
import shutil
import tempfile
import time
from datetime import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from institution.models import Institution
from ndas.custom_codes.custom_methods import escape_excel_formula
from patients.models import (
    CDICRecord, DevelopmentalAssessment, GeneralPaediatricAssessment,
    GMAssessment, HINEAssessment, Patient,
)
from reports.models import ReportConfig, ReportTemplate
from reports.tests.export_helpers import run_inline
from reports.utils import export_jobs, fonts, pdf_generator
from reports.utils.excel_generator import ExcelReportGenerator
from users.middleware import BACKGROUND_VIEWS
from video.models import Video

User = get_user_model()
ALL_SHEETS = {
    'patients': True, 'gm_assessments': True, 'hine_assessments': True,
    'developmental_assessments': True, 'cdic_records': True, 'gpa_assessments': True,
}
SINHALA = 'ශ්\u200dරී ලංකා'
TAMIL = 'தமிழ்'


def local(*args):
    return timezone.make_aware(datetime(*args))


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
    RATELIMIT_ENABLE=False,
)
class ReportFixBase(TestCase):

    def setUp(self):
        self.enterContext(timezone.override('Asia/Colombo'))
        self.root = tempfile.mkdtemp(prefix='ndas_report_fix_')
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.enterContext(override_settings(PRIVATE_REPORTS_ROOT=self.root))
        self.inst = Institution.objects.create(name='Fix A', slug='fix-a')
        self.other = Institution.objects.create(name='Fix B', slug='fix-b')
        self.user = self.make_user('fix_a', self.inst, '0770000801')
        # 02:00 local time is still the previous day in UTC
        self.low = self.make_patient('LOW', dob_tob=local(2026, 3, 10, 2, 0), apgar_5=2, resuscitated=True)
        self.high = self.make_patient('HIGH', dob_tob=local(2026, 3, 1, 12, 0), apgar_5=9, gender='Female')
        self.client.force_login(self.user)

    def make_user(self, name, institution, mobile):
        return User.objects.create_user(
            username=name, password='x', institution=institution, mobile_primary=mobile)

    def make_patient(self, bht, institution=None, **fields):
        values = dict(
            institution=institution or self.inst, bht=bht, baby_name=f'Baby {bht}', mother_name='Mother',
            gender='Male', mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234567', apgar_1=8,
        )
        return Patient.objects.create(**{**values, **fields})

    def add_gm(self, patient, when, conclusion='NORMAL', **fields):
        video = Video.objects.bulk_create([Video(
            patient=patient, title='V', video_file='videos/x.mp4', recorded_on=when)])[0]
        return GMAssessment.objects.create(
            patient=patient, video_file=video, date_of_assessment=when,
            diagnosis_conclusion=conclusion, **fields)

    def add_all(self, patient, when, conclusion='NORMAL', score=70):
        self.add_gm(patient, when, conclusion)
        HINEAssessment.objects.create(
            patient=patient, date_of_assessment=when, score=score, assessment_done_by='Dr. T')
        DevelopmentalAssessment.objects.create(patient=patient, date_of_assessment=when)
        CDICRecord.objects.create(patient=patient, assessment_date=timezone.localdate(when))
        GeneralPaediatricAssessment.objects.create(
            patient=patient, assessment_date=when, healthcare_provider='Dr. T', current_problems='-',
            physical_examination='-', investigation_summary='-', prescribed_medications='-', next_plan='-')

    def export(self, filters=None, **options):
        parameters = {**ALL_SHEETS, 'filters': filters or {}, **options.pop('parameters', {})}
        path, metadata = ExcelReportGenerator().generate(
            parameters=parameters, institution=self.inst, **options)
        return load_workbook(path), metadata

    def rows(self, sheet):
        headers, *rows = sheet.iter_rows(values_only=True)
        return [dict(zip(headers, row)) for row in rows]

    def pdf_text(self, generator, pk):
        """Text of every Paragraph in the PDF."""
        texts = []
        real = pdf_generator.Paragraph

        def record(*args, **kwargs):
            paragraph = real(*args, **kwargs)
            texts.append(paragraph.getPlainText())
            return paragraph

        with patch.object(pdf_generator, 'Paragraph', record):
            generator(institution=self.inst).generate(pk)
        return texts

    def after(self, texts, label):
        return texts[texts.index(label) + 1]


class ExcelContentTest(ReportFixBase):

    def test_developmental_sheet_has_language_and_social_values(self):
        """F-062"""
        DevelopmentalAssessment.objects.create(
            patient=self.low, date_of_assessment=local(2026, 9, 10, 9, 0),
            hsl_age_from=0, hsl_age_to=4, hsl_details='babbles',
            seb_age_from=5, seb_age_to=6, seb_details='smiles')
        row = self.rows(self.export()[0]['Developmental Assessments'])[0]
        self.assertEqual(
            [row[f'Language {x}'] for x in ('Age From (months)', 'Age To (months)', 'Details')], [0, 4, 'babbles'])
        self.assertEqual(
            [row[f'Social {x}'] for x in ('Age From (months)', 'Age To (months)', 'Details')], [5, 6, 'smiles'])

    def test_age_at_assessment_uses_local_dates(self):
        """F-063: born 10 March 02:00, seen 31 March 01:00 local time = 21 days."""
        when = local(2026, 3, 31, 1, 0)
        self.add_all(self.low, when)
        workbook = self.export()[0]
        for sheet in ('GM Assessments', 'HINE Assessments'):
            row = self.rows(workbook[sheet])[0]
            self.assertEqual((row['Age at Assessment (weeks)'], row['Age at Assessment (days)']), (3, 0), sheet)

    def test_discharge_fields_are_exported(self):
        """F-064"""
        when = local(2026, 9, 10, 9, 0)
        CDICRecord.objects.create(
            patient=self.low, assessment_date=when.date(), is_discharged=True, discharged_by='Dr. D',
            discharge_date=when.date(), discharge_plan='cdic plan')
        GeneralPaediatricAssessment.objects.create(
            patient=self.low, assessment_date=when, healthcare_provider='Dr. T', current_problems='-',
            physical_examination='-', investigation_summary='-', prescribed_medications='-', next_plan='-',
            is_discharged=True, discharged_authorized_by=self.user, discharge_plan='gpa plan')
        workbook = self.export()[0]
        self.assertEqual(self.rows(workbook['CDIC Records'])[0]['Discharge Plan'], 'cdic plan')
        gpa = self.rows(workbook['GPA Assessments'])[0]
        self.assertEqual(
            (gpa['Is Discharged'], gpa['Discharge Authorized By'], gpa['Discharge Plan']),
            (True, 'fix_a', 'gpa plan'))

    def test_control_characters_do_not_break_the_export(self):
        """F-153"""
        Patient.objects.filter(pk=self.low.pk).update(mother_name='A\x0bB\x00')
        names = {row['Mother Name'] for row in self.rows(self.export()[0]['Patients'])}
        self.assertIn('AB', names)
        self.assertEqual(escape_excel_formula('\x0b=1+1'), "'=1+1")
        self.assertEqual(escape_excel_formula('a\nb\tc'), 'a\nb\tc')

    def test_names_removed_note(self):
        """F-006: the workbook itself says that it is not anonymous."""
        def notes(**parameters):
            sheet = self.export(parameters=parameters)[0]['Summary Statistics']
            return ' '.join(str(cell.value) for cell in sheet['A'] if cell.value)
        self.assertIn('NOT anonymous', notes(anonymize_data=True))
        self.assertIn('were not removed', notes())

    def test_institution_workbook_has_local_birth_time(self):
        """F-065"""
        path, _ = ExcelReportGenerator().per_institution_aggregate(self.inst)
        born = {row['BHT']: row['DOB'] for row in self.rows(load_workbook(path)['Patients'])}
        self.assertEqual(born['LOW'], datetime(2026, 3, 10, 2, 0))

    def test_network_workbook_counts_and_totals(self):
        """F-158, F-203"""
        for day in (1, 2, 3):
            self.add_all(self.low, local(2026, 5, day, 9, 0))
        self.add_all(self.make_patient('B1', self.other, dob_tob=local(2026, 3, 1, 9, 0)), local(2026, 5, 1, 9, 0))
        self.make_user('fix_a2', self.inst, '0770000802')
        path, _ = ExcelReportGenerator().cross_institution_aggregate()
        workbook = load_workbook(path)
        rows = {row['Institution']: row for row in self.rows(workbook['Network Summary']) if row['Institution']}
        columns = ('Total Patients', 'Total Users', 'GMA Assessments', 'HINE Assessments',
                   'CDIC Records', 'GPA Assessments', 'DA Assessments')
        self.assertEqual([rows['Fix A'][c] for c in columns], [2, 2, 3, 3, 3, 3, 3])
        self.assertEqual([rows['Fix B'][c] for c in columns], [1, 0, 1, 1, 1, 1, 1])
        self.assertIsNone(rows['NETWORK TOTAL']['Is Active'])
        self.assertTrue(rows['NETWORK TOTAL']['Total Patients'].startswith('=SUM(E2:'))


class OnePatientGroupTest(ReportFixBase):
    """F-068, F-154"""

    def setUp(self):
        super().setUp()
        self.add_all(self.low, local(2026, 5, 1, 9, 0), 'ABNORMAL', score=30)
        self.add_all(self.high, local(2026, 5, 2, 9, 0), 'NORMAL', score=75)

    def assert_only(self, bht, filters, **options):
        workbook, metadata = self.export(filters, **options)
        self.assertEqual({row['BHT'] for row in self.rows(workbook['Patients'])}, {bht}, filters)
        for sheet in ('GM Assessments', 'HINE Assessments', 'Developmental Assessments',
                      'CDIC Records', 'GPA Assessments'):
            self.assertEqual({row['Patient BHT'] for row in self.rows(workbook[sheet])}, {bht}, (filters, sheet))
        return metadata

    def test_every_filter_limits_every_sheet(self):
        for filters in (
            {'apgar_timepoint': '5', 'apgar_max': 3},
            {'resuscitation_status': ['yes']},
            {'gender': ['Male']},
            {'gm_diagnosis': ['ABNORMAL']},
            {'hine_score_max': 40},
        ):
            self.assert_only('LOW', filters)

    def test_other_assessments_of_a_matching_patient_stay(self):
        """A second GM that does not match is left out; the CDIC records are not."""
        self.add_all(self.low, local(2026, 6, 1, 9, 0), 'NORMAL', score=60)
        metadata = self.assert_only('LOW', {'gm_diagnosis': ['ABNORMAL']})
        self.assertEqual(metadata['sheets']['GM Assessments'], 1)
        self.assertEqual(metadata['sheets']['CDIC Records'], 2)

    def test_quality_figures_describe_the_exported_rows(self):
        GMAssessment.objects.filter(patient=self.low).update(management_plan='review')
        metrics = self.export({'gender': ['Male']})[1]['quality_metrics']
        self.assertIn('1/1', metrics['Patient Birth Data Completeness']['notes'])
        self.assertIn('1/1', metrics['Patient Assessment Coverage']['notes'])
        self.assertIn('1/1', metrics['GM Assessments With a Management Plan']['notes'])
        metrics = self.export()[1]['quality_metrics']
        self.assertIn('1/2', metrics['GM Assessments With a Management Plan']['notes'])

    def test_quality_figures_follow_the_dates(self):
        day = local(2026, 5, 1).date()
        metadata = self.export(start_date=day, end_date=day)[1]
        self.assertEqual(metadata['sheets']['GM Assessments'], 1)
        self.assertEqual(metadata['sheets']['CDIC Records'], 1)
        self.assertIn('/1 ', metadata['quality_metrics']['GM Assessments With a Management Plan']['notes'])
        self.assertNotIn('Patient Birth Data Completeness', metadata['quality_metrics'])


class BuilderFormTest(ReportFixBase):
    """F-067, F-068 (APGAR), F-203"""

    def post(self, **data):
        with patch('reports.utils.export_jobs.launch') as launch:
            response = self.client.post(reverse('reports:generate'), {
                'patients': 'on', 'patient_fields': ['bht', 'disk_no'], 'anonymize_data': 'on', **data})
        self.launched = launch.called
        return response

    def assert_refused(self, message, **data):
        response = self.post(**data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.launched)
        self.assertContains(response, message)
        return response

    def test_error_keeps_the_submitted_values(self):
        response = self.assert_refused(
            'start date must not be after', start_date='2026-05-02', end_date='2026-05-01',
            pog_min='30', gender=['Female'], apgar_timepoint='5', apgar_max='3')
        for tag in (
            'id="anonymize_data" checked>', 'id="patient_field_disk_no" checked>', 'id="gender_female" checked>',
            'placeholder="e.g., 28" value="30">', '<option value="5" selected>',
            'name="start_date" value="2026-05-02">',
        ):
            self.assertContains(response, tag)
        for tag in ('id="patient_field_baby_name">', 'id="gm_assessments">', 'id="gender_male">'):
            self.assertContains(response, tag)

    def test_first_page_ticks_all_data_but_not_the_removal_of_names(self):
        response = self.client.get(reverse('reports:builder'))
        self.assertContains(response, 'id="patient_field_baby_name" checked>')
        self.assertContains(response, 'id="anonymize_data">')
        self.assertContains(response, 'does not make the export anonymous')

    def test_no_known_patient_field_is_refused(self):
        self.assert_refused('Select at least one patient field', patient_fields=[])
        self.assert_refused('Select at least one patient field', patient_fields=['tp_mobile'])

    def test_no_patient_field_is_needed_without_the_patient_sheet(self):
        self.assertEqual(self.post(patients='', patient_fields=[], gm_assessments='on').status_code, 302)

    def test_filters_that_cannot_be_used_are_refused(self):
        self.assert_refused('Select the timepoint', apgar_max='3')
        self.assert_refused('must be a whole number', pog_min='3O')
        self.assert_refused('must be a whole number', hine_score_max='²')
        self.assert_refused('must not be greater', pog_min='38', pog_max='30')

    def test_missing_institution_stays_a_permission_error(self):
        with patch('reports.views.get_scoped_institution', side_effect=PermissionDenied):
            self.assertEqual(self.post().status_code, 403)


class ExportJobOwnershipTest(ReportFixBase):

    def start(self, client=None):
        with run_inline():
            response = (client or self.client).post(
                reverse('reports:generate'), {'patients': 'on', 'patient_fields': ['bht']})
        return response['Location'].rstrip('/').rsplit('/', 1)[1]

    def test_download_does_not_depend_on_the_cache(self):
        """F-017"""
        job_id = self.start()
        self.client.get(reverse('reports:export-status', args=[job_id]))
        cache.clear()  # another worker process has another cache
        response = self.client.get(reverse('reports:export-download', args=[job_id]))
        self.assertEqual(response.status_code, 200)
        b''.join(response.streaming_content)  # closes the file

    def test_other_users_and_sessions_get_404(self):
        job_id = self.start()
        for user in (self.make_user('fix_a3', self.inst, '0770000803'), self.user):
            client = Client()
            client.force_login(user)
            for name in ('status', 'download'):
                self.assertEqual(client.get(reverse(f'reports:export-{name}', args=[job_id])).status_code, 404)
            self.assertEqual(client.post(reverse('reports:export-delete', args=[job_id])).status_code, 404)
            self.assertEqual(client.get(reverse('reports:history')).context['reports'], [])
        self.assertIsNotNone(export_jobs.read_spec(job_id))

    def test_job_files_do_not_hold_the_session_key(self):
        """F-157"""
        self.start()
        key = self.client.session.session_key
        folder = os.path.join(self.root, 'jobs')
        content = ''.join(open(os.path.join(folder, n), encoding='utf-8').read() for n in os.listdir(folder))
        self.assertIn('"session"', content)
        self.assertNotIn(key, content)

    def test_history_lists_and_deletes_the_exports_of_the_session(self):
        """F-018"""
        first, second = self.start(), self.start()
        old = time.time() - 3600
        os.utime(export_jobs._path(first, '.json'), (old, old))
        response = self.client.get(reverse('reports:history'))
        self.assertEqual([r['job_id'] for r in response.context['reports']], [second, first])
        self.assertContains(response, reverse('reports:export-download', args=[first]))
        self.assertAlmostEqual(response.context['reports'][1]['expires_in'], 23, delta=0.1)

        path = export_jobs.output_path(export_jobs.read_status(first))
        url = reverse('reports:export-delete', args=[first])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse('reports:history'))
        self.assertFalse(os.path.exists(path))
        self.assertIsNone(export_jobs.read_spec(first))
        self.assertIsNotNone(export_jobs.output_path(export_jobs.read_status(second)))

    def test_running_export_is_listed_but_not_deleted(self):
        with patch('reports.utils.export_jobs.launch'):
            response = self.client.post(
                reverse('reports:generate'), {'patients': 'on', 'patient_fields': ['bht']})
        job_id = response['Location'].rstrip('/').rsplit('/', 1)[1]
        self.assertContains(self.client.get(reverse('reports:history')), 'In progress')
        self.client.post(reverse('reports:export-delete', args=[job_id]))
        self.assertIsNotNone(export_jobs.read_spec(job_id))

    def test_purged_file_is_not_listed(self):
        job_id = self.start()
        os.remove(export_jobs.output_path(export_jobs.read_status(job_id)))
        self.assertEqual(self.client.get(reverse('reports:history')).context['reports'], [])

    def test_status_allows_an_hour_of_polling(self):
        """F-155"""
        cache.clear()
        self.addCleanup(cache.clear)
        job_id = self.start()
        url = reverse('reports:export-status', args=[job_id])
        with override_settings(RATELIMIT_ENABLE=True), patch('reports.views._owned_job') as owned:
            owned.return_value = ({'kind': export_jobs.KIND_BUILDER}, {'state': export_jobs.RUNNING})
            codes = {self.client.get(url, {'json': 1}).status_code for _ in range(400)}
        self.assertEqual(codes, {200})

    def test_polling_does_not_keep_the_session_signed_in(self):
        self.assertIn('reports:export-status', BACKGROUND_VIEWS)
        self.assertIn('institution:superadmin-export-status', BACKGROUND_VIEWS)


class PDFContentTest(ReportFixBase):

    def test_developmental_pdf_has_every_part(self):
        """F-064"""
        record = DevelopmentalAssessment.objects.create(
            patient=self.low, date_of_assessment=local(2026, 9, 10, 9, 0), assessment_done_by='Dr. Who',
            comment='see again', gm_age_from=0, gm_age_to=3, gm_details='rolls',
            hsl_age_from=5, hsl_age_to=7, hsl_details='babbles', seb_age_from=6, seb_age_to=8, seb_details='smiles')
        texts = self.pdf_text(pdf_generator.DAAssessmentPDFGenerator, record.pk)
        for text in ('0-3 months', 'rolls', '5-7 months', 'babbles', '6-8 months', 'smiles', 'Dr. Who', 'see again'):
            self.assertIn(text, texts)
        self.assertEqual(self.after(texts, 'Conclusion:'), 'Abnormal')

    def test_age_range_with_one_end(self):
        self.assertEqual(pdf_generator.format_age_range(3, None), 'From 3 months')
        self.assertEqual(pdf_generator.format_age_range(None, 0), 'Up to 0 months')
        self.assertEqual(pdf_generator.format_age_range(None, None), 'N/A')

    def test_discharge_details(self):
        """F-064"""
        when = local(2026, 9, 10, 9, 0)
        cdic = CDICRecord.objects.create(
            patient=self.low, assessment_date=when.date(), is_discharged=True, discharged_by='Dr. D',
            discharge_date=when.date(), discharge_plan='cdic plan')
        gpa = GeneralPaediatricAssessment.objects.create(
            patient=self.low, assessment_date=when, healthcare_provider='Dr. T', current_problems='-',
            physical_examination='-', investigation_summary='-', prescribed_medications='-', next_plan='-',
            is_discharged=True, discharged_authorized_by=self.user, discharge_plan='gpa plan')
        self.assertIn('cdic plan', self.pdf_text(pdf_generator.CDICAssessmentPDFGenerator, cdic.pk))
        texts = self.pdf_text(pdf_generator.GPAAssessmentPDFGenerator, gpa.pk)
        self.assertIn('gpa plan', texts)
        self.assertNotEqual(self.after(texts, 'Authorized By:'), 'N/A')

    def test_times_are_local(self):
        """F-065"""
        gm = self.add_gm(self.low, local(2026, 3, 31, 1, 0))
        texts = self.pdf_text(pdf_generator.GMAssessmentPDFGenerator, gm.pk)
        self.assertEqual(self.after(texts, 'Assessment Date:'), '2026-03-31 01:00')
        self.assertEqual(self.after(texts, 'Age at Assessment:'), '3 weeks 0 days')
        texts = self.pdf_text(pdf_generator.PatientPDFGenerator, self.low.pk)
        self.assertEqual(self.after(texts, 'Date of Birth:'), '2026-03-10 02:00')

    def test_notes_longer_than_a_page(self):
        """F-066: Latin, Sinhala and one very long word."""
        when = local(2026, 9, 10, 9, 0)
        for note in ('word ' * 2000, f'{SINHALA} ' * 600, 'W' * 5000):
            gpa = GeneralPaediatricAssessment.objects.create(
                patient=self.low, assessment_date=when, healthcare_provider='Dr. T', current_problems=note,
                physical_examination=note, investigation_summary='-', prescribed_medications='-', next_plan='-')
            response = self.client.get(reverse('reports:pdf-gpa', args=[gpa.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(b''.join(response.streaming_content).startswith(b'%PDF'))

    def test_every_script_gets_a_font_that_has_its_letters(self):
        """F-016"""
        for text, font in ((SINHALA, 'NotoSansSinhala'), (TAMIL, 'NotoSansTamil'), ('≥38', 'NotoSansMath')):
            self.assertEqual({name for word in text.split() for name, _ in fonts._runs(word)}, {font})
            content, shaping = fonts.markup(text)
            self.assertTrue(shaping)
            self.assertIn(f'<font name="{font}">', content)
        self.assertEqual(fonts.markup('Baby <b> 37.5°C'), ('Baby &lt;b&gt; 37.5°C', False))
        self.assertIn('NotoSansSinhala-Bold', fonts.markup(SINHALA, bold=True)[0])

    def test_letters_are_joined(self):
        """F-016: needs uharfbuzz. Without shaping the vowel sign stays a letter of its own."""
        from reportlab.pdfbase import pdfmetrics
        self.assertTrue(pdfmetrics.getFont('NotoSansSinhala').shapable)
        paragraph = pdf_generator.text_paragraph('ශ්\u200dරී', pdf_generator._CELL_STYLE)
        paragraph.wrap(400, 400)
        printed = ''.join(word.text for word in paragraph.blPara.lines[0].words)
        self.assertLess(len(printed), 5)

    def test_patient_pdf_is_limited_to_the_institution(self):
        """F-019"""
        self.add_all(self.low, local(2026, 9, 10, 9, 0), 'ABNORMAL', score=41)
        response = self.client.get(reverse('reports:pdf-patient', args=[self.low.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn(f'Patient_{self.low.pk}_', response['Content-Disposition'])
        b''.join(response.streaming_content)  # closes the file
        foreign = self.make_patient('B1', self.other, dob_tob=local(2026, 3, 1, 9, 0))
        self.assertEqual(self.client.get(reverse('reports:pdf-patient', args=[foreign.pk])).status_code, 404)

        texts = self.pdf_text(pdf_generator.PatientPDFGenerator, self.low.pk)
        self.assertEqual(self.after(texts, 'HINE, 2026-09-10'), 'Score 41')
        for name in ('GM Assessment', 'Developmental', 'CDIC Record', 'General Paediatric'):
            self.assertIn(f'{name}, 2026-09-10', texts)

    def test_patient_page_links_to_the_pdf(self):
        response = self.client.get(reverse('view-patient', args=[self.low.pk]))
        self.assertContains(response, reverse('reports:pdf-patient', args=[self.low.pk]))


class ReportSettingsTest(ReportFixBase):
    """F-020"""

    def test_only_the_setting_that_is_used_remains(self):
        self.assertEqual(list(ReportConfig.objects.values_list('key', flat=True)), ['pdf_page_size'])

    def test_admin_records_the_author(self):
        admin = User.objects.create_superuser(username='fix_su', password='x', mobile_primary='0770000899')
        self.client.force_login(admin)
        response = self.client.post(reverse('admin:reports_reporttemplate_add'), {
            'name': 'T1', 'description': '', 'header_text': '', 'footer_text': '', 'is_active': 'on'})
        self.assertEqual(response.status_code, 302)
        template = ReportTemplate.objects.get(name='T1')
        self.assertEqual((template.added_by, template.last_edit_by), (admin, admin))
        config = ReportConfig.objects.get()
        self.client.post(reverse('admin:reports_reportconfig_change', args=[config.pk]), {
            'key': 'pdf_page_size', 'value': 'LETTER', 'value_type': 'STRING', 'description': ''})
        config.refresh_from_db()
        self.assertEqual((config.value, config.last_edit_by), ('LETTER', admin))
