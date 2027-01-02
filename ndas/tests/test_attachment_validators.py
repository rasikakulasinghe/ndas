"""
T25 (EDGE-42, GAP-11): per-type attachment size caps and content-sniffed MIME
checks for the attachment validators.

Sizes are faked by overriding ``size`` on a small upload; no large files are
created.
"""
import struct
import tempfile
from unittest import mock, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from ndas.custom_codes.validators import (
    detect_file_mime, validate_attachment_file, validateAttachmentType,
)
from patients.models import Attachment, Patient

try:
    import magic  # noqa: F401
    HAVE_MAGIC = True
except ImportError:
    HAVE_MAGIC = False

PDF_BYTES = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'
EXE_BYTES = b'MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff' + b'\x00' * 64
PNG_BYTES = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
             b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\x00IEND\xaeB`\x82')
# Start of a Word 97-2003 file: the header of an OLE container. As in a real
# file, the part that names it as Word comes after the 2 KB that are checked.
DOC_BYTES = (
    b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 16
    + struct.pack('<HHHHH6xIIIIIIIII', 0x3e, 3, 0xfffe, 9, 6,
                  0, 1, 46, 0, 4096, 48, 1, 0xfffffffe, 0)
    + struct.pack('<I', 45) + b'\xff' * 432
).ljust(24 * 1024, b'\x00')

LIMITS = settings.FILE_UPLOAD_LIMITS
MB = 1024 * 1024


def sized(name, content, size, content_type=None):
    """A small real upload whose reported size is overridden."""
    f = SimpleUploadedFile(name, content, content_type=content_type)
    f.size = size
    return f


class AttachmentSizeCapTest(SimpleTestCase):
    """EDGE-42: the cap depends on the file type."""

    def test_oversized_image_rejected_with_limit_in_message(self):
        for name in ('x.jpg', 'x.png'):
            with self.subTest(name=name):
                f = sized(name, PNG_BYTES, LIMITS['IMAGE_MAX_SIZE'] + 1)
                with self.mock_content_ok():
                    with self.assertRaises(ValidationError) as ctx:
                        validate_attachment_file(f)
                self.assertIn('10 MB', ctx.exception.messages[0])

    def test_oversized_document_rejected_with_limit_in_message(self):
        for name in ('x.pdf', 'x.docx'):
            with self.subTest(name=name):
                f = sized(name, PDF_BYTES, LIMITS['DOCUMENT_MAX_SIZE'] + 1)
                with self.mock_content_ok():
                    with self.assertRaises(ValidationError) as ctx:
                        validate_attachment_file(f)
                self.assertIn('100 MB', ctx.exception.messages[0])

    def test_image_and_document_at_limit_pass(self):
        with self.mock_content_ok():
            validate_attachment_file(sized('x.jpg', PNG_BYTES, LIMITS['IMAGE_MAX_SIZE']))
            validate_attachment_file(sized('x.pdf', PDF_BYTES, LIMITS['DOCUMENT_MAX_SIZE']))

    def test_two_gb_image_and_document_no_longer_pass(self):
        two_gb = LIMITS['VIDEO_MAX_SIZE']
        with self.mock_content_ok():
            for name in ('x.png', 'x.pdf'):
                with self.subTest(name=name), self.assertRaises(ValidationError):
                    validate_attachment_file(sized(name, PDF_BYTES, two_gb))

    def test_video_between_100mb_and_2gb_passes(self):
        with self.mock_content_ok():
            validate_attachment_file(sized('x.mp4', b'\x00' * 16, 500 * MB))
            validate_attachment_file(sized('x.mp4', b'\x00' * 16, LIMITS['VIDEO_MAX_SIZE']))

    def test_video_over_2gb_rejected(self):
        with self.mock_content_ok():
            with self.assertRaises(ValidationError) as ctx:
                validate_attachment_file(sized('x.mp4', b'\x00' * 16, LIMITS['VIDEO_MAX_SIZE'] + 1))
        self.assertIn('2.0 GB', ctx.exception.messages[0])

    @staticmethod
    def mock_content_ok():
        """Isolate the size check from content sniffing of fake payloads."""
        return mock.patch(
            'ndas.custom_codes.validators.validate_file_content_matches_extension',
            return_value=True,
        )


@skipUnless(HAVE_MAGIC, 'python-magic not installed')
class AttachmentMimeSniffingTest(SimpleTestCase):
    """GAP-11: content must match the extension."""

    def test_detects_executable_and_pdf(self):
        self.assertIn('dosexec', detect_file_mime(SimpleUploadedFile('a.pdf', EXE_BYTES)))
        self.assertEqual(detect_file_mime(SimpleUploadedFile('a.pdf', PDF_BYTES)), 'application/pdf')

    def test_renamed_executable_rejected(self):
        f = SimpleUploadedFile('x.pdf', EXE_BYTES)
        self.assertFalse(validateAttachmentType(f))
        with self.assertRaises(ValidationError):
            validate_attachment_file(SimpleUploadedFile('x.pdf', EXE_BYTES))

    def test_genuine_pdf_passes(self):
        self.assertTrue(validateAttachmentType(SimpleUploadedFile('x.pdf', PDF_BYTES)))
        validate_attachment_file(SimpleUploadedFile('x.pdf', PDF_BYTES))

    def test_word_97_document_passes(self):
        self.assertTrue(validateAttachmentType(SimpleUploadedFile('x.doc', DOC_BYTES)))
        validate_attachment_file(SimpleUploadedFile('x.doc', DOC_BYTES))

    def test_word_97_document_passes_with_every_libmagic_name(self):
        # The name of an OLE container depends on the libmagic version
        for mime in ('application/msword', 'application/CDFV2', 'application/x-ole-storage'):
            with self.subTest(mime=mime), mock.patch(
                'ndas.custom_codes.validators.detect_file_mime', return_value=mime,
            ):
                validate_attachment_file(SimpleUploadedFile('x.doc', DOC_BYTES))

    def test_other_content_named_doc_rejected(self):
        for content in (EXE_BYTES, PDF_BYTES, PNG_BYTES):
            with self.subTest(content=content[:4]), self.assertRaises(ValidationError):
                validate_attachment_file(SimpleUploadedFile('x.doc', content))

    def test_word_97_document_with_another_extension_rejected(self):
        for name in ('x.pdf', 'x.jpg', 'x.docx'):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                validate_attachment_file(SimpleUploadedFile(name, DOC_BYTES))

    def test_unsupported_extension_rejected(self):
        self.assertFalse(validateAttachmentType(SimpleUploadedFile('x.exe', EXE_BYTES)))


@override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    RATELIMIT_ENABLE=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
@skipUnless(HAVE_MAGIC, 'python-magic not installed')
class AttachmentAddViewMimeTest(TestCase):
    """GAP-11: a renamed executable POSTed to attachment-add creates no row."""

    def setUp(self):
        self.inst = Institution.objects.create(name='Att Hospital', slug='att-hospital')
        self.user = get_user_model().objects.create_user(
            username='att_user', password='Testpass1!', is_staff=True,
            institution=self.inst,
        )
        self.patient = Patient.objects.create(
            bht='ATT-001', baby_name='Att Baby', mother_name='Att Mother',
            dob_tob=timezone.now(), gender='Male', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=33, mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234500', institution=self.inst, added_by=self.user,
        )
        self.client.force_login(self.user)
        self.url = reverse('attachment-add', args=[self.patient.pk])

    def test_word_97_document_is_saved(self):
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            resp = self.client.post(self.url, {
                'title': 'Letter', 'description': '',
                'attachment': SimpleUploadedFile('letter.doc', DOC_BYTES),
            })
            self.assertEqual(resp.status_code, 200, resp.content)
            self.assertEqual(Attachment.objects.get().original_filename, 'letter.doc')

    def test_renamed_executable_creates_no_row(self):
        resp = self.client.post(self.url, {
            'title': 'Evil', 'description': '',
            'attachment': SimpleUploadedFile('evil.pdf', EXE_BYTES),
        })
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.json()['success'])
        self.assertEqual(Attachment.objects.count(), 0)
