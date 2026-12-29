"""
Tests for scripts/deploy_backup.py and the way deploy.sh uses it.

Stdlib only. Everything runs in throwaway folders with a stand-in
ndas/settings.py, so the real .env, database and media are never touched.

    python -m unittest scripts.tests.test_deploy_backup -v
"""
import contextlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))

import deploy_backup  # noqa: E402

BASH = shutil.which('bash')
if BASH and 'system32' in BASH.lower():  # WSL, which cannot use these paths
    BASH = None


class TempFolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='ndas_deploy_')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.backups = self.root / 'backups'

    def names(self):
        return sorted(path.name for path in self.backups.iterdir())


class DatabaseTests(TempFolderCase):
    def setUp(self):
        super().setUp()
        self.backups.mkdir()
        self.postgres = {
            'ENGINE': 'django.db.backends.postgresql', 'NAME': 'ndas', 'USER': 'u',
            'PASSWORD': 'hidden-value', 'HOST': 'dbhost', 'PORT': 5433,
        }

    def test_sqlite_copy_has_the_rows_that_are_still_in_the_wal_file(self):
        source = self.root / 'live.sqlite3'
        with contextlib.closing(sqlite3.connect(source)) as live:
            live.execute('PRAGMA journal_mode=WAL')
            live.execute('CREATE TABLE t (n)')
            live.execute('INSERT INTO t VALUES (7)')
            live.commit()
            made = deploy_backup.backup_database(
                {'ENGINE': 'django.db.backends.sqlite3', 'NAME': source}, self.backups, 'S')
        with contextlib.closing(sqlite3.connect(made)) as copy:
            self.assertEqual(copy.execute('SELECT n FROM t').fetchall(), [(7,)])
        self.assertEqual(self.names(), ['db_S.sqlite3'])

    def test_missing_sqlite_database_is_an_error_and_is_not_created(self):
        source = self.root / 'none.sqlite3'
        with self.assertRaises(deploy_backup.BackupError):
            deploy_backup.backup_database(
                {'ENGINE': 'django.db.backends.sqlite3', 'NAME': source}, self.backups, 'S')
        self.assertFalse(source.exists())

    def pg_dump(self, code=0, text='dump'):
        def run(command, env):
            self.command, self.env = command, env
            target = next(part[7:] for part in command if part.startswith('--file='))
            Path(target).write_text(text)
            return subprocess.CompletedProcess(command, code)
        return mock.patch.object(deploy_backup.subprocess, 'run', run)

    def test_postgresql_is_dumped_without_showing_the_password(self):
        with self.pg_dump():
            made = deploy_backup.backup_database(self.postgres, self.backups, 'S')
        self.assertEqual(made.read_text(), 'dump')
        for part in ('--host=dbhost', '--port=5433', '--username=u', '--dbname=ndas'):
            self.assertIn(part, self.command)
        self.assertNotIn('hidden-value', ' '.join(self.command))
        self.assertEqual(self.env['PGPASSWORD'], 'hidden-value')

    def test_failed_or_empty_dump_is_an_error_and_leaves_no_file(self):
        for code, text in ((1, 'half'), (0, '')):
            with self.subTest(code=code), self.pg_dump(code, text):
                with self.assertRaises(deploy_backup.BackupError):
                    deploy_backup.backup_database(self.postgres, self.backups, 'S')
                self.assertEqual(self.names(), [])

    def test_missing_pg_dump_and_unknown_engine_are_errors(self):
        with mock.patch.object(deploy_backup.subprocess, 'run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(deploy_backup.BackupError, 'pg_dump was not found'):
                deploy_backup.backup_database(self.postgres, self.backups, 'S')
        with self.assertRaisesRegex(deploy_backup.BackupError, 'No backup method'):
            deploy_backup.backup_database(
                {'ENGINE': 'django.db.backends.mysql', 'NAME': 'x'}, self.backups, 'S')


class ScriptTests(TempFolderCase):
    """The whole script, in a copy of the app root with its own settings."""

    def setUp(self):
        super().setUp()
        self.app = self.root / 'app'
        self.media = self.root / 'elsewhere' / 'files'
        self.backups = self.app / 'backups'
        (self.app / 'scripts').mkdir(parents=True)
        (self.app / 'ndas').mkdir()
        (self.media / 'videos').mkdir(parents=True)
        (self.media / 'videos' / 'a.mp4').write_text('clip')
        shutil.copy(ROOT / 'scripts' / 'deploy_backup.py', self.app / 'scripts')
        (self.app / 'ndas' / '__init__.py').touch()
        self.settings(self.app / 'db.sqlite3')
        with contextlib.closing(sqlite3.connect(self.app / 'db.sqlite3')) as db:
            db.execute('CREATE TABLE t (n)')
            db.commit()

    def settings(self, name, engine='django.db.backends.sqlite3'):
        (self.app / 'ndas' / 'settings.py').write_text(
            f"DATABASES = {{'default': {{'ENGINE': {engine!r}, 'NAME': {str(name)!r}}}}}\n"
            f'MEDIA_ROOT = {str(self.media)!r}\n')

    def run_script(self):
        env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'ndas.settings'}
        return subprocess.run([sys.executable, str(self.app / 'scripts' / 'deploy_backup.py')],
                              cwd=self.root, env=env, capture_output=True, text=True)

    def test_media_outside_the_app_root_is_saved(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        database, media = self.names()
        self.assertRegex(database, r'^db_\d{8}_\d{6}\.sqlite3$')
        with tarfile.open(self.backups / media) as tar:
            self.assertIn('media/videos/a.mp4', tar.getnames())

    def test_leftover_sqlite_file_is_not_used_for_another_engine(self):
        self.settings('ndas', 'django.db.backends.mysql')
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn('BACKUP FAILED', result.stderr)
        self.assertEqual(self.names(), [])

    def test_missing_media_folder_fails(self):
        shutil.rmtree(self.media)
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn('MEDIA_ROOT', result.stderr)

    def test_empty_media_folder_is_not_an_error(self):
        shutil.rmtree(self.media / 'videos')
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('No media files', result.stdout)


@unittest.skipUnless(BASH, 'needs bash')
class DeployShellTests(TempFolderCase):
    """deploy.sh with stand-in python and pip that only write down their arguments."""

    def setUp(self):
        super().setUp()
        shutil.copy(ROOT / 'deploy.sh', self.root)
        (self.root / '.env').touch()
        tools = self.root / 'venv' / 'bin'
        tools.mkdir(parents=True)
        self.write(tools / 'python', '#!/bin/bash\necho "$*" >> calls.txt\n'
                   'if [ "$1" = scripts/deploy_backup.py ]; then exit "$BACKUP_EXIT"; fi\n')
        self.write(tools / 'python3', '#!/bin/bash\necho 3\n')
        self.write(tools / 'pip', '#!/bin/bash\necho "pip $*" >> calls.txt\n')
        self.write(tools / 'activate',
                   'VIRTUAL_ENV="$PWD/venv"; export VIRTUAL_ENV; PATH="$PWD/venv/bin:$PATH"\n')

    @staticmethod
    def write(path, text):
        path.write_text(text, newline='\n')
        path.chmod(0o755)

    def deploy(self, command, backup_exit):
        env = {key: value for key, value in os.environ.items() if key != 'VIRTUAL_ENV'}
        env['BACKUP_EXIT'] = str(backup_exit)
        result = subprocess.run(
            [BASH, '-c', 'PATH="$PWD/venv/bin:$PATH"; . ./deploy.sh "$0"', command],
            cwd=self.root, env=env, input=b'y\nn\n', capture_output=True)  # bytes: no CRLF on Windows
        result.stdout, result.stderr = result.stdout.decode(), result.stderr.decode()
        calls = self.root / 'calls.txt'
        return result, calls.read_text().splitlines() if calls.exists() else []

    def test_update_does_not_migrate_after_a_failed_backup(self):
        result, calls = self.deploy('update', 1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Backup failed', result.stdout)
        self.assertIn('scripts/deploy_backup.py', calls)
        self.assertNotIn('manage.py migrate', calls)

    def test_update_backs_up_before_it_migrates(self):
        result, calls = self.deploy('update', 0)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(calls.index('scripts/deploy_backup.py'), calls.index('manage.py migrate'))

    def test_backup_reports_success_only_after_a_backup(self):
        result, _ = self.deploy('backup', 1)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('Backup Complete', result.stdout)
        result, _ = self.deploy('backup', 0)
        self.assertEqual(result.returncode, 0)
        self.assertIn('Backup Complete', result.stdout)

    def test_no_virtual_environment_stops_the_backup(self):
        (self.root / 'venv' / 'bin' / 'python').unlink()
        result, _ = self.deploy('backup', 0)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('no virtual environment', result.stdout)


if __name__ == '__main__':
    unittest.main()
