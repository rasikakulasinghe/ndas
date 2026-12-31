"""Regression tests for CR-10: shared code (text cleaning, errors, logging)."""
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timezone as dt_timezone
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.http import Http404
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_ratelimit.exceptions import Ratelimited

from institution.models import Institution
from ndas import checks
from ndas.custom_codes.custom_methods import calculate_age_string
from ndas.custom_codes.delete_helpers import (
    get_entity_detail_items, get_entity_warning_items, get_redirect_url,
)
from ndas.custom_codes.error_handlers import handle_view_errors
from ndas.custom_codes.sanitization import sanitize_plain_text
from ndas.custom_codes.text_repair import unescape_stored_text
from ndas.custom_codes.validators import sanitize_text_input
from ndas.views import handler500
from patients.forms import AttachmentkForm, PatientForm
from patients.models import Attachment, Bookmark, CDICRecord, GMAssessment, HINEAssessment, Patient
from users.models import CustomUser
from video.forms import VideoForm
from video.models import Video

TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


def make_patient(bht, **fields):
    return Patient.objects.create(**{
        'bht': bht, 'baby_name': 'Baby', 'mother_name': 'Mother', 'gender': 'Male',
        'dob_tob': datetime(2026, 1, 1, 20, 0, tzinfo=dt_timezone.utc),  # 2 January in Colombo
        'pog_wks': 40, 'pog_days': 0, 'birth_weight': 3000, 'ofc': 34, 'tp_mobile': '0711234567', **fields,
    })


def make_attachment(patient):
    return Attachment.objects.create(
        patient=patient, title='Scan',
        attachment=SimpleUploadedFile('scan.pdf', b'%PDF-1.4\n%%EOF\n', content_type='application/pdf'),
    )


class PlainTextTest(SimpleTestCase):
    """F-069, F-159: clinical text is stored as typed."""

    CLINICAL = (
        'CRP <ULN, WBC >11',
        'Hb <LLN and Plt >150',
        'Smith & Sons',
        'SpO2 <92% & HR >160',
        'Weight <p10, length >p50',
        'Fed at <time>, urine <output>',
        'a<b and c>d',
        'Lab data:pending, blood data:N/A',
    )

    def test_clinical_text_is_unchanged(self):
        for clean in (sanitize_text_input, sanitize_plain_text):
            for text in self.CLINICAL:
                with self.subTest(clean=clean.__name__, text=text):
                    self.assertEqual(clean(text), text)

    def test_html_tags_are_removed(self):
        for text, expected in (
            ('<b>Stable</b>', 'Stable'),
            ('<p class="x">Stable</p>', 'Stable'),
            ('Stable<br/>today', 'Stabletoday'),
            ('<a href="https://x.test/?a>b" title=t>Stable</a>', 'Stable'),
            ('<img src=x onerror=alert(1)>Stable', 'Stable'),
            ('<script src="x">alert(1)</script>Stable', 'Stable'),
        ):
            with self.subTest(text=text):
                self.assertEqual(sanitize_text_input(text), expected)
                self.assertEqual(sanitize_plain_text(text), expected)

    def test_long_unclosed_tag_is_fast(self):
        started = time.monotonic()
        sanitize_text_input('<a ' + 'x=1 ' * 20000)
        self.assertLess(time.monotonic() - started, 5)

    def test_plain_text_is_one_line_and_limited(self):
        self.assertEqual(sanitize_plain_text('  a \n b  '), 'a b')
        self.assertEqual(sanitize_plain_text('aaaa bbbb cccc', max_length=10), 'aaaa bbbb...')

    def test_forms_keep_clinical_text(self):
        text = 'CRP <ULN & WBC >11'
        for form_class, field in (
            (PatientForm, 'resustn_note'),
            (VideoForm, 'title'),
            (VideoForm, 'description'),
            (AttachmentkForm, 'title'),
            (AttachmentkForm, 'description'),
        ):
            with self.subTest(form=form_class.__name__, field=field):
                form = form_class.__new__(form_class)
                form.cleaned_data = {field: text}
                self.assertEqual(getattr(form, f'clean_{field}')(), text)


@override_settings(STORAGES=TEST_STORAGES)
class RepairStoredTextTest(TestCase):
    """F-159: the migrations repair rows that older forms stored escaped."""

    def test_unescape_one_level(self):
        for stored, expected in (
            ('SpO2 &lt;92% &amp; HR &gt;160', 'SpO2 <92% & HR >160'),
            ('&amp;lt;', '&lt;'),
            ('<a href="http://x.test" rel="nofollow">x.test</a> seen', 'x.test seen'),
            ('CRP <ULN, WBC >11', 'CRP <ULN, WBC >11'),
        ):
            with self.subTest(stored=stored):
                self.assertEqual(unescape_stored_text(stored), expected)

    def test_migrations_repair_the_rows(self):
        patient = make_patient('REP-1', resustn_note='SpO2 &lt;92%')
        other = make_patient('REP-2', resustn_note='Stable')
        attachment = make_attachment(patient)
        # update(): the validators of today refuse "&" in a title
        Attachment.objects.filter(pk=attachment.pk).update(title='A &amp; B', description='x &gt;2')
        video = Video.objects.create(
            patient=patient, title='C &amp; D', description='y &lt;3', recorded_on=timezone.now(),
        )
        user = CustomUser.objects.create_user('rep', password='x', home_address='1 &amp; 2 Road')
        before = Patient.objects.get(pk=patient.pk).updated_at

        for module in (
            'patients.migrations.0015_repair_escaped_text',
            'users.migrations.0012_repair_escaped_text',
            'video.migrations.0008_repair_escaped_text',
        ):
            import_module(module).repair(apps, None)

        for obj in (patient, other, attachment, video, user):
            obj.refresh_from_db()
        self.assertEqual(patient.resustn_note, 'SpO2 <92%')
        self.assertEqual(patient.updated_at, before)
        self.assertEqual(other.resustn_note, 'Stable')
        self.assertEqual((attachment.title, attachment.description), ('A & B', 'x >2'))
        self.assertEqual((video.title, video.description), ('C & D', 'y <3'))
        self.assertEqual(user.home_address, '1 & 2 Road')


class AgeStringTest(SimpleTestCase):
    """F-160: whole weeks are part of the age."""

    def test_months_weeks_and_days(self):
        for end, expected in (
            (date(2023, 2, 18), '1 month, 2 weeks and 3 days'),
            (date(2023, 2, 4), '1 month and 3 days'),
            (date(2023, 2, 15), '1 month and 2 weeks'),
            (date(2023, 12, 31), '11 months, 4 weeks and 2 days'),
        ):
            with self.subTest(end=end):
                self.assertEqual(calculate_age_string(date(2023, 1, 1), end, 'medical'), expected)


class HandleViewErrorsTest(SimpleTestCase):
    """F-161: 404, 403 and 429 answers are not turned into redirects."""

    def test_answers_with_their_own_page_pass_through(self):
        for error in (Http404, PermissionDenied, Ratelimited):
            @handle_view_errors(redirect_url='home')
            def view(request):
                raise error()

            with self.subTest(error=error.__name__), self.assertRaises(error):
                view(RequestFactory().get('/'))


@override_settings(STORAGES=TEST_STORAGES)
class ErrorPagesTest(TestCase):
    def test_500_page_needs_no_user_and_no_database(self):
        """F-165"""
        request = RequestFactory().get('/')  # no request.user
        with mock.patch('django.db.backends.utils.CursorWrapper.execute', side_effect=DatabaseError):
            response = handler500(request)
        self.assertContains(response, 'Internal Server Error', status_code=500)

    def test_403_and_429_pages_show_their_text(self):
        self.assertIn('You do not have permission', render_to_string('403.html'))
        self.assertIn('too many requests', render_to_string('errors/rate_limited.html'))


@override_settings(STORAGES=TEST_STORAGES, SECURE_SSL_REDIRECT=False)
class SharedViewsTest(TestCase):
    def setUp(self):
        self.institution = Institution.objects.create(name='Shared', slug='shared')
        self.user = CustomUser.objects.create_user(
            'shared', password='testpass123', institution=self.institution,
        )
        self.patient = make_patient('SH-1', institution=self.institution, added_by=self.user)
        self.video = Video.objects.create(
            patient=self.patient, title='Shared video', recorded_on=timezone.now(), added_by=self.user,
        )
        self.client.force_login(self.user)

    def _records(self):
        now = timezone.now()
        gma = GMAssessment.objects.create(
            patient=self.patient, video_file=self.video, date_of_assessment=now, diagnosis_conclusion='NORMAL',
        )
        hine = HINEAssessment.objects.create(patient=self.patient, date_of_assessment=now, score=70, assessment_done_by='A')
        cdic = CDICRecord.objects.create(patient=self.patient, assessment_date=now)
        return gma, hine, cdic

    def test_security_headers_are_sent(self):
        """F-164, F-205: this test replaces the middleware that checked them."""
        with override_settings(SECURE_HSTS_SECONDS=3600):
            response = self.client.get(reverse('manage-patients'), secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertIn('max-age=3600', response['Strict-Transport-Security'])
        self.assertIn("script-src 'self' 'nonce-", response['Content-Security-Policy'])
        self.assertIn('camera=()', response['Permissions-Policy'])
        self.assertIn('fullscreen=(self)', response['Permissions-Policy'])

    def test_missing_institution_is_a_403(self):
        """F-161, F-204: the views do not hide it behind an empty list or a redirect."""
        for name, args in (
            ('edit-patient', [self.patient.pk]),
            ('assessment-view', [1]),
            ('cdic-assessment-manager', []),
            ('hine-assessment-manager', []),
            ('da-assessment-manager', []),
        ):
            with self.subTest(view=name), \
                    mock.patch('patients.views.get_scoped_institution', side_effect=PermissionDenied), \
                    mock.patch('patients.views.institution_scope', side_effect=PermissionDenied):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 403)

    def test_patient_warnings_count_the_assessments(self):
        """F-162"""
        self._records()
        warnings = get_entity_warning_items(self.patient)
        self.assertIn('3 assessment record(s) will be deleted', warnings)
        self.assertIn('All bookmarks of this patient and its records will be deleted', warnings)

    def test_deleting_a_patient_deletes_its_bookmarks(self):
        """F-162"""
        gma, _, _ = self._records()
        other = make_patient('SH-2', institution=self.institution)
        for bookmark_type, pk in (
            ('Patient', self.patient.pk), ('Video', self.video.pk), ('GMA', gma.pk), ('Patient', other.pk),
        ):
            Bookmark.objects.create(title='b', bookmark_type=bookmark_type, object_id=pk, owner=self.user)
        response = self.client.delete(
            reverse('delete-patient', args=[self.patient.pk]),
            data=json.dumps({'password': 'testpass123'}), content_type='application/json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(Patient.objects.filter(pk=self.patient.pk).exists())
        self.assertEqual(
            list(Bookmark.objects.values_list('bookmark_type', 'object_id')), [('Patient', other.pk)],
        )

    def test_delete_dialog_details(self):
        """F-162: the file name and the local date."""
        attachment = make_attachment(self.patient)
        file_name = get_entity_detail_items(attachment)['File']
        self.assertIn('scan', file_name)
        self.assertNotIn('/', file_name)
        cdic = self._records()[2]
        cdic.created_at = datetime(2026, 1, 1, 20, 0, tzinfo=dt_timezone.utc)
        self.assertEqual(get_entity_detail_items(cdic)['Date'], '2026-01-02')
        self.assertEqual(get_redirect_url('GeneralPaediatricAssessment'), '/manager/patient/')
        response = self.client.get(reverse('view-patient', args=[self.patient.pk]))
        self.assertEqual(response.context['patient_details']['Date of Birth'], 'Jan 02, 2026')


class LibmagicCheckTest(SimpleTestCase):
    """F-163"""

    def test_working_library_passes(self):
        self.assertEqual(checks.check_libmagic(None), [])

    def test_missing_library_is_an_error(self):
        with mock.patch.dict(sys.modules, {'magic': None}):
            errors = checks.check_libmagic(None)
        self.assertEqual([error.id for error in errors], ['ndas.E001'])

    def test_check_runs_for_a_deployment_only(self):
        from django.core.checks.registry import registry
        self.assertIn(checks.check_libmagic, registry.deployment_checks)
        self.assertNotIn(checks.check_libmagic, registry.registered_checks)


class LoggingTest(SimpleTestCase):
    """F-166: production logging, in a fresh process that writes to a buffer."""

    SCRIPT = """
import io, json, logging, logging.config, decouple
decouple.config = decouple.Config(decouple.RepositoryEmpty())
from ndas import settings as s
classes = {name: s.LOGGING['handlers'][name]['class'] for name in ('file', 'security_file')}
out = io.StringIO()
for name in classes:
    s.LOGGING['handlers'][name] = {
        'class': 'logging.StreamHandler', 'stream': out, 'level': s.LOGGING['handlers'][name]['level'],
    }
logging.config.dictConfig(s.LOGGING)
logging.getLogger('django.request').warning('django-line')
logging.getLogger('patients.views').info('app-info')
logging.getLogger('patients.views').debug('app-debug')
logging.getLogger('somepackage').info('package-info')
print(json.dumps([classes, out.getvalue().split()]))
"""

    def run_with(self, **env):
        base = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'TEMP', 'HOME') if k in os.environ}
        result = subprocess.run(
            [sys.executable, '-c', self.SCRIPT], cwd=settings.BASE_DIR,
            env={**base, 'SECRET_KEY': 'k' * 60, **env}, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_production(self):
        classes, lines = self.run_with(DEBUG='False', LOG_LEVEL='INFO')
        self.assertEqual(set(classes.values()), {'logging.handlers.WatchedFileHandler'})
        self.assertEqual(lines, ['django-line', 'app-info'])

    def test_log_level_applies_to_the_apps(self):
        self.assertEqual(
            self.run_with(DEBUG='False', LOG_LEVEL='DEBUG')[1], ['django-line', 'app-info', 'app-debug'],
        )
        self.assertEqual(self.run_with(DEBUG='False', LOG_LEVEL='ERROR')[1], [])

    def test_every_project_app_has_the_level(self):
        for app in apps.get_app_configs():
            if 'site-packages' not in app.path:
                with self.subTest(app=app.name):
                    self.assertIn(app.name, settings.LOGGING['loggers'])
