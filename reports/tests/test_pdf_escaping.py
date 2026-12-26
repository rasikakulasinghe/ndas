"""
Free text in the PDF reports (ADV-31, EDGE-38).

ReportLab's Paragraph parses its text as markup, so stored values must be
escaped before they reach it.
"""
import shutil
import tempfile
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from patients.models import (
    CDICRecord, DevelopmentalAssessment, DiagnosisList,
    GeneralPaediatricAssessment, GMAssessment, HINEAssessment, Patient,
)
from reports.utils import pdf_generator
from video.models import Video

# '<b>bold' is unclosed (parse error), '<i>x</i>' would be eaten as formatting,
# '&amp;' would be decoded and '<img>' would make ReportLab open the file.
NAME = 'Baby <b>bold & <i>x</i>'
BHT = 'B<1&amp;2'
TITLE = 'HC <3rd centile & <LLN'
OTHER = '<img src="no-such-file.png"/> a<br/>b'


class PDFEscapingTest(TestCase):

    def setUp(self):
        root = tempfile.mkdtemp(prefix='ndas_pdf_test_')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        overrides = override_settings(PRIVATE_REPORTS_ROOT=root)
        overrides.enable()
        self.addCleanup(overrides.disable)

        now = timezone.now()
        self.patient = Patient.objects.create(
            bht=BHT, baby_name=NAME, mother_name='Mother', gender='Male',
            dob_tob=now - timezone.timedelta(days=30),
            mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38, pog_days=0, birth_weight=3000, ofc=34,
            tp_mobile='0771234567',
        )
        # bulk_create skips Video.save(), which reads the file from storage
        video = Video.objects.bulk_create([Video(
            patient=self.patient, title='Video',
            video_file='videos/dummy.mp4', recorded_on=now,
        )])[0]
        gm = GMAssessment.objects.create(
            patient=self.patient, video_file=video, date_of_assessment=now, diagnosis_conclusion='NORMAL',
            diagnosis_other=OTHER,
        )
        gm.diagnosis.add(DiagnosisList.objects.create(
            abr='ESC', title=TITLE, description='-',
        ))
        hine = HINEAssessment.objects.create(
            patient=self.patient, date_of_assessment=now, score=70,
            assessment_done_by='Dr. Test',
        )
        da = DevelopmentalAssessment.objects.create(
            patient=self.patient, date_of_assessment=now,
        )
        cdic = CDICRecord.objects.create(patient=self.patient, assessment_date=now.date())
        gpa = GeneralPaediatricAssessment.objects.create(
            patient=self.patient, assessment_date=now, healthcare_provider='Dr. Test',
            current_problems='None', physical_examination='Normal',
            investigation_summary='None', prescribed_medications='None',
            next_plan='Follow-up',
        )
        self.reports = {
            pdf_generator.PatientPDFGenerator: self.patient.pk,
            pdf_generator.GMAssessmentPDFGenerator: gm.pk,
            pdf_generator.HINEAssessmentPDFGenerator: hine.pk,
            pdf_generator.DAAssessmentPDFGenerator: da.pk,
            pdf_generator.CDICAssessmentPDFGenerator: cdic.pk,
            pdf_generator.GPAAssessmentPDFGenerator: gpa.pk,
        }

    def _paragraphs(self, generator, pk):
        """Build the PDF and return the text each Paragraph puts on the page."""
        texts = []
        real_paragraph = pdf_generator.Paragraph

        def record(*args, **kwargs):
            paragraph = real_paragraph(*args, **kwargs)
            texts.append(paragraph.getPlainText())
            return paragraph

        with patch.object(pdf_generator, 'Paragraph', record):
            generator().generate(pk)
        return texts

    def test_markup_characters_print_as_stored(self):
        for generator, pk in self.reports.items():
            with self.subTest(generator=generator.__name__):
                texts = self._paragraphs(generator, pk)
                if generator is pdf_generator.PatientPDFGenerator:
                    self.assertIn(f'Patient Report: {NAME}', texts)
                    continue
                self.assertIn(f'Patient: {NAME}', texts)
                self.assertIn(f'BHT: {BHT}', texts)
                if generator is pdf_generator.GMAssessmentPDFGenerator:
                    self.assertIn(f'• {TITLE}', texts)
                    self.assertIn(f'Other: {OTHER}', texts)


class PDFWrapCellTest(TestCase):
    """Long free text must wrap inside its table cell (not overflow the page)."""

    def test_wrap_cell_returns_wrapping_escaped_paragraph(self):
        cell = pdf_generator.wrap_cell('<b>x</b> & ' + 'word ' * 200 + '\nline2')
        self.assertIsInstance(cell, pdf_generator.Paragraph)
        text = cell.getPlainText()
        self.assertIn('<b>x</b> &', text)
        self.assertIn('line2', text)
        width, height = cell.wrap(3.5 * 72, 10000)
        self.assertLessEqual(width, 3.5 * 72)
        self.assertGreater(height, 12 * 5)  # many lines, i.e. it wrapped

    def test_wrap_cell_blank_uses_default(self):
        self.assertEqual(pdf_generator.wrap_cell('').getPlainText(), 'N/A')
        self.assertEqual(pdf_generator.wrap_cell(None, default='-').getPlainText(), '-')
