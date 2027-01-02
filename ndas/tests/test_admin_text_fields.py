"""
Long text fields in Django admin (code review finding F-217).
"""
import re

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase, override_settings
from django.urls import reverse

from patients.models import Help
from reports.models import ReportTemplate

MARKUP = '<p>Keep <strong>still</strong></p>'


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class AdminTextFieldTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username='text_su', password='x', mobile_primary='0770000898'))

    def test_forms_load_only_scripts_that_exist(self):
        for name, fields in (
            ('admin:patients_help_add', ['description']),
            ('admin:reports_reporttemplate_add', ['header_text', 'footer_text']),
        ):
            html = self.client.get(reverse(name)).content.decode()
            for field in fields:
                self.assertRegex(html, rf'<textarea name="{field}"')
            scripts = re.findall(r'<script[^>]* src="([^"]+)"', html)
            self.assertTrue(scripts)
            for src in scripts:
                if src == reverse('admin:jsi18n'):  # a Django view, not a file
                    continue
                with self.subTest(page=name, script=src):
                    self.assertTrue(src.startswith('/static/'))
                    self.assertIsNotNone(finders.find(src.removeprefix('/static/')))

    def test_markup_is_saved_as_typed(self):
        self.client.post(reverse('admin:patients_help_add'), {
            'title': 'Filming', 'description': MARKUP, 'is_active': 'on', 'display_order': '0'})
        self.assertEqual(Help.objects.get(title='Filming').description, MARKUP)
        self.client.post(reverse('admin:reports_reporttemplate_add'), {
            'name': 'T1', 'description': '', 'header_text': MARKUP, 'footer_text': MARKUP, 'is_active': 'on'})
        template = ReportTemplate.objects.get(name='T1')
        self.assertEqual((template.header_text, template.footer_text), (MARKUP, MARKUP))
