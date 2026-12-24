"""
Attachment scan status: no scanner exists, so nothing may claim a file was scanned.
"""
import shutil
import tempfile
from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from patients.models import Attachment, Patient

User = get_user_model()

PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


@override_settings(
    RATELIMIT_ENABLE=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class AttachmentScanStatusTest(TestCase):
    def setUp(self):
        media = tempfile.mkdtemp(prefix='ndas_scan_media_')
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

        institution = Institution.objects.create(name='Scan Hospital', slug='scan-hospital')
        self.user = User.objects.create_user(
            username='scan_user', password='testpass123', mobile_primary='0771230060',
            is_staff=True, institution=institution,
        )
        self.client.force_login(self.user)
        self.patient = Patient.objects.create(
            bht='SCAN-1', baby_name='Scan Baby', mother_name='Mother', gender='Male',
            dob_tob=timezone.now(), pog_wks=38, pog_days=0, birth_weight=3000, ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)', tp_mobile='0711234567',
            institution=institution, added_by=self.user, last_edit_by=self.user,
        )
        self.attachment = self.make_attachment()

    def make_attachment(self, title='Scan File'):
        return Attachment.objects.create(
            patient=self.patient, title=title, attachment_type='pdf',
            attachment=SimpleUploadedFile('scan.pdf', PDF, content_type='application/pdf'),
            added_by=self.user, last_edit_by=self.user,
        )

    def set_scan(self, scan_result, is_scanned):
        Attachment.objects.filter(pk=self.attachment.pk).update(
            scan_result=scan_result, is_scanned=is_scanned,
        )
        self.attachment.refresh_from_db()

    @staticmethod
    def csp_directives(response):
        return [d.strip() for d in response['Content-Security-Policy'].split(';')]

    def get_page(self, name):
        response = self.client.get(reverse(name, args=[self.attachment.pk]))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_new_upload_is_not_marked_as_scanned(self):
        """S1."""
        self.attachment.refresh_from_db()
        self.assertFalse(self.attachment.is_scanned)
        self.assertEqual(self.attachment.scan_result, 'pending')
        for page in ('attachment-view', 'attachment-edit'):
            with self.subTest(page=page):
                self.assertIn('Not Scanned', self.get_page(page))

    def test_unscanned_file_is_shown_with_a_notice(self):
        """S2."""
        self.assertTrue(self.attachment.is_safe_to_view)
        html = self.get_page('attachment-view')
        url = self.attachment.attachment.url
        self.assertIn(f'<iframe src="{url}"', html)
        self.assertIn(f'<a href="{url}" download', html)
        self.assertIn('This file has not been scanned for viruses', html)
        self.assertNotIn('Security Alert!', html)

    def test_pdf_preview_may_be_framed_by_this_site_only(self):
        """The page and the file must both allow the frame, or browsers block it."""
        page = self.client.get(reverse('attachment-view', args=[self.attachment.pk]))
        self.assertIn("frame-src 'self'", self.csp_directives(page))
        self.assertEqual(page['X-Frame-Options'], 'DENY')

        for mode in ('django', 'x-accel'):
            with self.subTest(mode=mode), override_settings(MEDIA_SERVE_MODE=mode):
                file = self.client.get(self.attachment.attachment.url)
                file.getvalue()  # reads to the end, which closes the file
                self.assertEqual(file.status_code, 200)
                self.assertEqual(file['X-Frame-Options'], 'SAMEORIGIN')

    def test_framing_stays_blocked_everywhere_else(self):
        other_page = self.client.get(reverse('attachment-edit', args=[self.attachment.pk]))
        self.assertIn("frame-src 'none'", self.csp_directives(other_page))

        image = self.attachment.attachment.storage.save(
            'scan-hospital/attachments/x.png', SimpleUploadedFile('x.png', b'png'))
        for mode in ('django', 'x-accel'):
            with self.subTest(mode=mode), override_settings(MEDIA_SERVE_MODE=mode):
                file = self.client.get(f'/media/{image}')
                file.getvalue()  # reads to the end, which closes the file
                self.assertEqual(file.status_code, 200)
                self.assertEqual(file['X-Frame-Options'], 'DENY')

    def test_infected_file_is_blocked(self):
        """S3."""
        self.set_scan('infected', True)
        self.assertFalse(self.attachment.is_safe_to_view)
        self.assertIsNone(self.attachment.get_download_url())
        self.assertIsNone(self.attachment.get_preview_url())
        html = self.get_page('attachment-view')
        self.assertNotIn(self.attachment.attachment.url, html)
        self.assertIn('flagged as potentially harmful', html)
        self.assertNotIn('has not been scanned', html)

    def test_edit_page_never_links_to_the_file(self):
        for scan_result in ('pending', 'infected'):
            with self.subTest(scan_result=scan_result):
                self.set_scan(scan_result, scan_result == 'infected')
                html = self.get_page('attachment-edit')
                self.assertIn('type="file"', html)
                self.assertNotIn(self.attachment.attachment.url, html)

    def test_infected_file_is_refused_by_url(self):
        clean = self.make_attachment('Other File')
        self.set_scan('infected', True)
        superadmin = User.objects.create_superuser(
            username='scan_admin', password='testpass123', mobile_primary='0771230061',
        )
        for user in (self.user, superadmin):
            self.client.force_login(user)
            for mode in ('django', 'x-accel'):
                with self.subTest(user=user.username, mode=mode), override_settings(MEDIA_SERVE_MODE=mode):
                    response = self.client.get(self.attachment.attachment.url)
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn('X-Accel-Redirect', response)
                    other = self.client.get(clean.attachment.url)
                    other.getvalue()  # reads to the end, which closes the file
                    self.assertEqual(other.status_code, 200)

    def test_revalidated_pdf_may_still_be_framed(self):
        """A 304 replaces the cached headers, so it must repeat SAMEORIGIN."""
        url = self.attachment.attachment.url
        first = self.client.get(url)
        first.getvalue()
        response = self.client.get(url, headers={'If-None-Match': first['ETag']})
        self.assertEqual(response.status_code, 304)
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')

    def test_infected_file_is_not_revalidated(self):
        url = self.attachment.attachment.url
        first = self.client.get(url)
        first.getvalue()
        self.set_scan('infected', True)
        response = self.client.get(url, headers={'If-None-Match': first['ETag']})
        self.assertEqual(response.status_code, 403)

    def test_missing_file_is_not_safe_to_view(self):
        self.attachment.attachment.storage.delete(self.attachment.attachment.name)
        self.assertFalse(self.attachment.is_safe_to_view)
        self.assertIn('physical file is not available', self.get_page('attachment-view'))

    def test_migration_resets_only_false_clean_rows(self):
        infected = self.make_attachment('Infected File')
        Attachment.objects.filter(pk=infected.pk).update(is_scanned=True, scan_result='infected')
        self.set_scan('clean', True)
        updated_at = self.attachment.updated_at

        migration = import_module('patients.migrations.0012_reset_false_scan_results')
        migration.reset_false_clean(apps, None)

        self.attachment.refresh_from_db()
        self.assertEqual((self.attachment.scan_result, self.attachment.is_scanned), ('pending', False))
        self.assertEqual(self.attachment.updated_at, updated_at)
        infected.refresh_from_db()
        self.assertEqual((infected.scan_result, infected.is_scanned), ('infected', True))
