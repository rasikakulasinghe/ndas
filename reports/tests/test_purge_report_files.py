import os
import tempfile
import time
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings


class PurgeReportFilesTests(SimpleTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        override = override_settings(PRIVATE_REPORTS_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)

    def _make(self, rel, age_hours):
        path = os.path.join(self.root, *rel.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write('x')
        stamp = time.time() - age_hours * 3600
        os.utime(path, (stamp, stamp))
        return path

    def _run(self, *args):
        out = StringIO()
        call_command('purge_report_files', *args, stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_deletes_old_files_in_all_subfolders_and_keeps_fresh(self):
        old_temp = self._make('temp/a.pdf', 30)
        old_net = self._make('network/b.xlsx', 48)
        fresh = self._make('institution/c.xlsx', 1)
        self._run()
        self.assertFalse(os.path.exists(old_temp))
        self.assertFalse(os.path.exists(old_net))
        self.assertTrue(os.path.exists(fresh))

    def test_hours_option_overrides_default(self):
        path = self._make('temp/a.pdf', 3)
        self._run('--hours', '2')
        self.assertFalse(os.path.exists(path))

    @override_settings(REPORT_FILE_RETENTION_HOURS=100)
    def test_setting_sets_default_retention(self):
        path = self._make('temp/a.pdf', 30)
        self._run()
        self.assertTrue(os.path.exists(path))

    def test_dry_run_deletes_nothing(self):
        path = self._make('temp/a.pdf', 30)
        self.assertIn('Would delete 1', self._run('--dry-run'))
        self.assertTrue(os.path.exists(path))

    def test_missing_root_is_not_an_error(self):
        with override_settings(PRIVATE_REPORTS_ROOT=os.path.join(self.root, 'nope')):
            self.assertIn('nothing to purge', self._run())

    def test_non_positive_retention_rejected(self):
        with self.assertRaises(CommandError):
            self._run('--hours', '0')
