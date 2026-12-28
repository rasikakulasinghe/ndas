"""
GAP-08: report_builder -> download end to end, institution scoped.
GAP-10: per_institution_aggregate() only exports that institution's patients.
"""
import shutil
import tempfile
from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from institution.models import Institution
from patients.models import Patient
from reports.tests.export_helpers import fetch_export, run_inline
from reports.utils.excel_generator import ExcelReportGenerator

User = get_user_model()

STATIC_OVERRIDE = override_settings(
    STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
    RATELIMIT_ENABLE=False,
)


def _patient(inst, bht, user):
    return Patient.objects.create(
        institution=inst, bht=bht, baby_name=f'Baby {bht}', mother_name='Mother', gender='Male',
        dob_tob=timezone.now() - timezone.timedelta(days=60),
        mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
        birth_weight=3000, ofc=34, tp_mobile='0771234567', added_by=user,
    )


class ReportFlowBase(TestCase):
    def setUp(self):
        root = tempfile.mkdtemp(prefix='ndas_flow_test_')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        override = override_settings(PRIVATE_REPORTS_ROOT=root)
        override.enable()
        self.addCleanup(override.disable)

        self.inst_a = Institution.objects.create(name='Flow A', slug='flow-a')
        self.inst_b = Institution.objects.create(name='Flow B', slug='flow-b')
        self.staff_a = User.objects.create_user(
            username='flow_a', password='x', is_staff=True,
            mobile_primary='0770000901', institution=self.inst_a,
        )
        self.staff_b = User.objects.create_user(
            username='flow_b', password='x', is_staff=True,
            mobile_primary='0770000902', institution=self.inst_b,
        )
        _patient(self.inst_a, 'FLOW-A-1', self.staff_a)
        _patient(self.inst_b, 'FLOW-B-1', self.staff_b)


@STATIC_OVERRIDE
class ReportBuilderToDownloadTest(ReportFlowBase):

    def test_generated_export_holds_only_own_institution_and_is_owner_only(self):
        self.enterContext(run_inline())
        client = Client()
        client.force_login(self.staff_a)
        response = client.post(reverse('reports:generate'), {
            'format': 'excel', 'patients': 'on',
            'patient_fields': ['id', 'bht'],
        })
        download = fetch_export(self, client, response)
        self.assertEqual(download.status_code, 200)
        status_url = response['Location']
        download_url = reverse('reports:export-download', args=[status_url.rstrip('/').rsplit('/', 1)[1]])
        content = b''.join(download.streaming_content) if download.streaming else download.content
        sheet = load_workbook(BytesIO(content))['Patients']
        cells = {str(c.value) for row in sheet.iter_rows() for c in row if c.value}
        self.assertTrue(any('FLOW-A-1' in v for v in cells))
        self.assertFalse(any('FLOW-B-1' in v for v in cells))

        other = Client()
        other.force_login(self.staff_b)
        # Another user cannot even see the job.
        self.assertEqual(other.get(download_url).status_code, 404)
        self.assertEqual(other.get(status_url).status_code, 404)


class PerInstitutionIsolationTest(ReportFlowBase):

    def test_only_the_requested_institutions_patients_are_exported(self):
        path, _ = ExcelReportGenerator().per_institution_aggregate(self.inst_a)
        sheet = load_workbook(path)['Patients']
        cells = {str(c.value) for row in sheet.iter_rows() for c in row if c.value}
        self.assertTrue(any('FLOW-A-1' in v for v in cells))
        self.assertFalse(any('FLOW-B-1' in v for v in cells))


@STATIC_OVERRIDE
class ExportJobTest(ReportFlowBase):
    """ADV-33: the export runs outside the request."""

    def test_post_only_queues_the_job(self):
        from unittest.mock import patch
        client = Client()
        client.force_login(self.staff_a)
        with patch('reports.utils.export_jobs.launch') as launch:
            response = client.post(reverse('reports:generate'), {'patients': 'on', 'patient_fields': ['id', 'bht']})
        self.assertEqual(response.status_code, 302)
        launch.assert_called_once()
        job_id = launch.call_args.args[0]
        data = client.get(response['Location'], {'json': 1}).json()
        self.assertEqual(data['state'], 'pending')
        self.assertNotIn('download_url', data)
        self.assertEqual(client.get(reverse('reports:export-download', args=[job_id])).status_code, 404)

    def test_failed_export_shows_generic_message(self):
        from unittest.mock import patch
        self.enterContext(run_inline())
        client = Client()
        client.force_login(self.staff_a)
        with patch('reports.management.commands.run_report_export.ExcelReportGenerator.generate',
                   side_effect=Exception('zq7leak C:/secret/path')):
            response = client.post(reverse('reports:generate'), {'patients': 'on', 'patient_fields': ['id', 'bht']})
        data = client.get(response['Location'], {'json': 1}).json()
        self.assertEqual(data['state'], 'failed')
        self.assertNotIn('zq7leak', data['message'])

    def test_job_that_never_finishes_reports_failed(self):
        import os
        import time
        from unittest.mock import patch
        from reports.utils import export_jobs
        client = Client()
        client.force_login(self.staff_a)
        with patch('reports.utils.export_jobs.launch'):
            response = client.post(reverse('reports:generate'), {'patients': 'on', 'patient_fields': ['id', 'bht']})
        job_id = response['Location'].rstrip('/').rsplit('/', 1)[1]
        path = export_jobs._path(job_id, '.status.json')
        old = time.time() - export_jobs.STALE_AFTER_SECONDS - 60
        os.utime(path, (old, old))
        self.assertEqual(client.get(response['Location'], {'json': 1}).json()['state'], 'failed')

    def test_malformed_job_id_is_404(self):
        client = Client()
        client.force_login(self.staff_a)
        for bad in ('..', 'not-a-job', 'A' * 32):
            self.assertEqual(client.get(reverse('reports:export-status', args=[bad])).status_code, 404)

    def test_launch_failure_shows_builder_error(self):
        from unittest.mock import patch
        client = Client()
        client.force_login(self.staff_a)
        with patch('ndas.custom_codes.detached.subprocess.Popen', side_effect=OSError('nope')):
            response = client.post(reverse('reports:generate'), {'patients': 'on', 'patient_fields': ['id', 'bht']})
        self.assertEqual(response.status_code, 200)
        self.assertIn('Error generating report', response.content.decode())
