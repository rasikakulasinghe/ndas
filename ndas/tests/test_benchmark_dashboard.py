"""CR-01 (F-075): the dashboard benchmark must never leave data behind."""
import contextlib
import io
import logging
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from patients.models import GMAssessment, Patient
from scripts import benchmark_dashboard
from video.models import Video


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class BenchmarkDashboardTest(TestCase):
    def setUp(self):
        # DEBUG=True logs every query
        logging.disable(logging.INFO)
        self.addCleanup(logging.disable, logging.NOTSET)

    def assertNothingLeft(self):
        for model in (get_user_model(), Patient, Video, GMAssessment):
            self.assertEqual(model.objects.count(), 0, model.__name__)

    def run_main(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return benchmark_dashboard.main()

    @override_settings(DEBUG=False)
    def test_refuses_in_production_before_any_write(self):
        with mock.patch.object(benchmark_dashboard, 'create_test_data') as create:
            with self.assertRaises(SystemExit) as caught:
                self.run_main()
        self.assertIn('DEBUG=False', str(caught.exception))
        create.assert_not_called()

    @override_settings(DEBUG=True)
    def test_success_leaves_nothing(self):
        results = self.run_main()
        self.assertEqual(results['num_runs'], 5)
        self.assertNothingLeft()

    @override_settings(DEBUG=True)
    def test_failure_leaves_nothing(self):
        with mock.patch.object(benchmark_dashboard, 'benchmark_dashboard', side_effect=RuntimeError('boom')):
            with self.assertRaisesMessage(RuntimeError, 'boom'):
                self.run_main()
        self.assertNothingLeft()
