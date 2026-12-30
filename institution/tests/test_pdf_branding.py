"""
institution/tests/test_pdf_branding.py
Tests for PDF Report Branding (Story 3.4 — FR59).

Builds real PDFs and checks what is drawn in their page headers.
"""
import os
import shutil
import tempfile
from datetime import timedelta
from unittest import mock

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from reportlab.pdfgen.canvas import Canvas

from institution.models import Institution
from institution.tests.test_branding import make_minimal_png
from ndas.custom_codes.choice import UserType, SubscriptionStatus
from patients.models import Patient
from reports.models import ReportTemplate
from reports.utils.pdf_generator import BasePDFGenerator, PatientPDFGenerator

User = get_user_model()


class PDFBrandingTestBase(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_user(
            username='sa_pdf', password='Testpass1!',
            first_name='Super', last_name='Admin',
            position='Administrator', mobile_primary='0771551001',
            user_type=UserType.SUPERADMIN, is_superuser=True, institution=None,
        )
        self.inst_a = Institution.objects.create(
            name='Alpha PDF Hospital', slug='alpha-pdf',
            subscription_status=SubscriptionStatus.ACTIVE, is_active=True,
            created_by=self.superadmin,
        )
        self.inst_b = Institution.objects.create(
            name='Beta PDF Clinic', slug='beta-pdf',
            subscription_status=SubscriptionStatus.ACTIVE, is_active=True,
            created_by=self.superadmin,
        )


@override_settings(MULTI_INSTITUTION_ENABLED=True)
class PDFBrandingTest(PDFBrandingTestBase):
    """AC #1-#3: the header of a finished PDF carries the institution's name and logo."""

    def setUp(self):
        super().setUp()
        root = tempfile.mkdtemp(prefix='ndas_pdf_branding_')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=root, PRIVATE_REPORTS_ROOT=root))
        self.patient = Patient.objects.create(
            bht='PDF-1', baby_name='Branded Baby', mother_name='Mother', gender='Male',
            dob_tob=timezone.now() - timedelta(days=30), pog_wks=38, pog_days=0, birth_weight=3000,
            ofc=34, mo_delivery='Normal vaginal delivery (NVD)', tp_mobile='0771234567',
            institution=self.inst_a,
        )

    def build(self, institution=None):
        """Build the patient PDF; returns (texts of the headers, logo files drawn)."""
        texts, images = [], []
        real_text, real_image = BasePDFGenerator._draw_centred, Canvas.drawImage

        def draw_text(generator, canvas, doc, text, style_name, *args, **kwargs):
            if style_name == 'PageHeader':
                texts.append(text)
            return real_text(generator, canvas, doc, text, style_name, *args, **kwargs)

        def draw_image(canvas, image, *args, **kwargs):
            images.append(image)
            return real_image(canvas, image, *args, **kwargs)

        with mock.patch.object(BasePDFGenerator, '_draw_centred', draw_text), \
                mock.patch.object(Canvas, 'drawImage', draw_image):
            path = PatientPDFGenerator(institution=institution).generate(self.patient.pk)
        with open(path, 'rb') as pdf:
            self.assertTrue(pdf.read().startswith(b'%PDF'))
        return texts, images

    def test_header_names_the_institution_it_was_given(self):
        for institution in (self.inst_a, self.inst_b):
            with self.subTest(institution.name):
                texts, images = self.build(institution)
                self.assertEqual(set(texts), {institution.name})
                self.assertEqual(images, [])

    def test_without_an_institution_the_header_of_the_template_is_used(self):
        ReportTemplate.objects.update(header_text='<b>Template header</b>')
        texts, images = self.build()
        self.assertEqual((set(texts), images), ({'Template header'}, []))

    def test_logo_is_drawn(self):
        self.inst_a.logo.save('logo.png', ContentFile(make_minimal_png()))
        _texts, images = self.build(self.inst_a)
        self.assertEqual(set(images), {self.inst_a.logo.path})

    def test_missing_or_broken_logo_is_left_out(self):
        self.inst_a.logo.save('logo.png', ContentFile(make_minimal_png()))
        with open(self.inst_a.logo.path, 'wb') as logo:
            logo.write(b'not an image')
        self.assertEqual(set(self.build(self.inst_a)[0]), {self.inst_a.name})
        os.remove(self.inst_a.logo.path)
        texts, images = self.build(self.inst_a)
        self.assertEqual((set(texts), images), ({self.inst_a.name}, []))
