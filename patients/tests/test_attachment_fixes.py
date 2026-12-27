"""CR-08: attachment upload, replacement and pages."""
import os
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from patients.models import Attachment, Bookmark, Patient

User = get_user_model()

PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'
PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00'
    b'\x1f\x15\xc4\x89\x00\x00\x00\x00IEND\xaeB`\x82'
)


@override_settings(
    RATELIMIT_ENABLE=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class AttachmentFixTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp(prefix='ndas_att_fix_')
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=self.media))

        self.institution = Institution.objects.create(name='Att H', slug='att-h')
        self.owner = self.make_user('att_owner', '0770000931')
        self.colleague = self.make_user('att_colleague', '0770000932')
        self.patient = Patient.objects.create(
            institution=self.institution, bht='ATT-1', baby_name='Baby', mother_name='M',
            gender='Male', dob_tob=timezone.now(), mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38, pog_days=0, birth_weight=3000, ofc=34, tp_mobile='0771234567',
            added_by=self.owner,
        )
        self.attachment = Attachment.objects.create(
            patient=self.patient, title='Scan', attachment=self.upload('scan.pdf', PDF),
            added_by=self.owner, last_edit_by=self.owner,
        )
        self.client.force_login(self.owner)

    def make_user(self, username, mobile, **extra):
        return User.objects.create_user(
            username=username, password='x', mobile_primary=mobile,
            institution=self.institution, **extra,
        )

    @staticmethod
    def upload(name, content):
        return SimpleUploadedFile(name, content)

    def stored_files(self):
        return sorted(name for _, _, names in os.walk(self.media) for name in names)

    def add(self, **data):
        return self.client.post(
            reverse('attachment-add', args=[self.patient.pk]),
            {'title': 'New', 'description': '', **data},
        )

    def edit(self, **data):
        return self.client.post(
            reverse('attachment-edit', args=[self.attachment.pk]),
            {'title': 'Renamed', 'description': 'Text', **data},
        )

    def get_page(self, name):
        return self.client.get(reverse(name, args=[self.attachment.pk])).content.decode()

    # Upload

    def test_upload(self):
        response = self.add(attachment=self.upload('x.png', PNG), description='Hb < 5 & falling')
        self.assertEqual(response.status_code, 200, response.content)
        new = Attachment.objects.get(pk=response.json()['f_id'])
        self.assertEqual(new.attachment_type, 'image')
        self.assertEqual(new.description, 'Hb < 5 & falling')
        self.assertEqual((new.added_by, new.last_edit_by), (self.owner, self.owner))
        self.assertEqual(new.original_filename, 'x.png')
        self.assertEqual(new.file_size, len(PNG))

    def test_refused_upload_says_why_and_stores_nothing(self):
        cases = {
            'no title': ({'title': ' ', 'attachment': self.upload('x.pdf', PDF)}, 'Title'),
            'no file': ({}, 'required'),
            'wrong type': ({'attachment': self.upload('x.exe', b'MZ')}, 'Unsupported file format'),
            'wrong content': ({'attachment': self.upload('x.pdf', PNG)}, 'does not match its extension'),
            'long title': ({'title': 'x' * 201, 'attachment': self.upload('x.pdf', PDF)}, '200'),
        }
        before = self.stored_files()
        for name, (data, text) in cases.items():
            with self.subTest(case=name):
                response = self.add(**data)
                self.assertEqual(response.status_code, 400)
                self.assertFalse(response.json()['success'])
                self.assertIn(text, response.json()['msg'])
        self.assertEqual(Attachment.objects.count(), 1)
        self.assertEqual(self.stored_files(), before)

    def test_too_large_upload_names_the_limit(self):
        limits = {'IMAGE_MAX_SIZE': 1024 * 1024, 'VIDEO_MAX_SIZE': 1, 'DOCUMENT_MAX_SIZE': 1}
        with override_settings(FILE_UPLOAD_LIMITS=limits):
            response = self.add(attachment=self.upload('x.png', PNG + b'\x00' * 1024 * 1024))
        self.assertEqual(response.status_code, 400)
        self.assertIn('1 MB', response.json()['msg'])

    def test_add_page_shows_the_reason_and_offers_every_allowed_type(self):
        html = self.client.get(reverse('attachment-add', args=[self.patient.pk])).content.decode()
        self.assertIn('refusalMessage(xhr)', html)
        self.assertIn('.rtf,.odt"', html)

    # Replacing the file

    def test_replacement_by_another_type(self):
        old_name = self.attachment.attachment.name
        with self.assertLogs('patients.views', 'INFO') as logs:
            response = self.edit(attachment=self.upload('photo.png', PNG))
        self.assertRedirects(
            response, reverse('attachment-view', args=[self.attachment.pk]),
            fetch_redirect_response=False,
        )
        self.attachment.refresh_from_db()
        self.assertEqual(self.attachment.attachment_type, 'image')
        self.assertEqual(self.attachment.original_filename, 'photo.png')
        self.assertFalse(self.attachment.attachment.storage.exists(old_name))
        log = ' '.join(logs.output)
        self.assertIn('File replaced: user=att_owner', log)
        self.assertIn(old_name, log)

    def test_colleague_can_correct_the_text_only(self):
        self.client.force_login(self.colleague)
        self.assertNotIn('type="file"', self.get_page('attachment-edit'))
        self.edit()
        self.attachment.refresh_from_db()
        self.assertEqual(self.attachment.title, 'Renamed')
        self.assertEqual(self.attachment.last_edit_by, self.colleague)

    def test_colleague_cannot_replace_the_file(self):
        before = self.stored_files()
        for is_staff in (False, True):
            with self.subTest(is_staff=is_staff):
                User.objects.filter(pk=self.colleague.pk).update(is_staff=is_staff)
                self.client.force_login(self.colleague)
                response = self.edit(attachment=self.upload('other.pdf', PDF))
                self.assertEqual(response.status_code, 403)
                self.assertContains(response, 'Only the person who uploaded', status_code=403)
                self.attachment.refresh_from_db()
                self.assertEqual(self.attachment.title, 'Scan')
                self.assertEqual(self.stored_files(), before)

    def test_superuser_can_replace_the_file(self):
        self.client.force_login(self.make_user('att_super', '0770000933', is_superuser=True))
        session = self.client.session
        session['active_institution_id'] = self.institution.pk
        session.save()
        self.assertEqual(self.edit(attachment=self.upload('new.pdf', PDF)).status_code, 302)
        self.attachment.refresh_from_db()
        self.assertEqual(self.attachment.original_filename, 'new.pdf')

    def test_refused_replacement_keeps_the_old_file_and_shows_the_reason(self):
        before = self.stored_files()
        response = self.edit(attachment=self.upload('x.pdf', PNG))
        self.assertContains(response, 'does not match its extension')
        self.assertEqual(response.context['attachment'].title, 'Scan')
        self.assertNotIn('<ul', ' '.join(str(m) for m in get_messages(response.wsgi_request)))
        self.attachment.refresh_from_db()
        self.assertEqual(self.attachment.title, 'Scan')
        self.assertEqual(self.stored_files(), before)

    def test_edit_keeps_medical_notation(self):
        self.edit(description='Hb < 5 & falling')
        self.attachment.refresh_from_db()
        self.assertEqual(self.attachment.description, 'Hb < 5 & falling')

    # Pages

    def test_scripts_run_after_jquery(self):
        bookmark = Bookmark.objects.create(
            title='B', bookmark_type='Attachment', object_id=self.attachment.pk, owner=self.owner,
        )
        pages = {
            'edit': (self.get_page('attachment-edit'), "$('#edit-form')"),
            'view': (self.get_page('attachment-view'), "$('.card-body img')"),
            'bookmark': (
                self.client.get(reverse('bookmark-view', args=[bookmark.pk])).content.decode(),
                """$('[data-toggle="tooltip"]')""",
            ),
        }
        for name, (html, script) in pages.items():
            with self.subTest(page=name):
                self.assertLess(html.index('jquery.min.js'), html.rindex(script))
                self.assertNotIn('bsCustomFileInput', html)

    def test_pages_do_not_claim_an_access_level(self):
        for page in ('attachment-view', 'attachment-edit'):
            with self.subTest(page=page):
                self.assertNotIn('Access Level', self.get_page(page))

    def test_edit_page_gets_its_limits_from_the_settings(self):
        html = self.get_page('attachment-edit')
        self.assertIn('&quot;.docx&quot;: 104857600', html)
        self.assertIn('&quot;.mp4&quot;: 2147483648', html)
