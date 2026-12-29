"""
ndas/tests/test_deployment_docs.py -- CR-13 (F-180, F-182, F-184, F-209, F-211)

The settings templates and guides are followed by hand on real servers, so they
are checked against the code: a setting that nothing reads, or a command that
names a missing file, is a fault.
"""
import json
import os
import re
import subprocess
import sys

from django.conf import settings
from django.core.management.utils import get_random_secret_key
from django.test import SimpleTestCase

from patients.models import Patient

ROOT = settings.BASE_DIR
ENV_FILES_DIR = ROOT / 'env files'
TEMPLATES = sorted(ENV_FILES_DIR.glob('.env*.example'))
GUIDES = [ENV_FILES_DIR / '.env.README.md', ROOT / 'DEPLOYMENT.md', ROOT / 'CLAUDE.md']


def read(path):
    return path.read_text(encoding='utf-8')


def names_read_by_the_app():
    return set(re.findall(r"config\(\s*'(\w+)'", read(ROOT / 'ndas' / 'settings.py')))


def names_offered(path):
    """Settings in a template or guide, commented-out ones included."""
    return set(re.findall(r'(?m)^(?:# ?)?([A-Z][A-Z0-9_]+)=', read(path)))


class SettingNamesTest(SimpleTestCase):
    def test_every_offered_setting_is_read_by_the_app(self):
        self.assertEqual(len(TEMPLATES), 6)
        for path in TEMPLATES + GUIDES:
            with self.subTest(file=path.name):
                self.assertTrue(names_offered(path), 'no setting found')
                self.assertEqual(names_offered(path) - names_read_by_the_app(), set())

    def test_the_general_template_shows_every_setting(self):
        self.assertEqual(names_read_by_the_app() - names_offered(ENV_FILES_DIR / '.env.example'), set())

    def test_every_profile_shows_the_settings_that_were_missing(self):
        wanted = {'MULTI_INSTITUTION_ENABLED', 'DEFAULT_INSTITUTION_NAME', 'DEFAULT_INSTITUTION_SLUG',
                  'RESTORE_ARCHIVE_MAX_SIZE', 'CLIENT_IP_META_KEY'}
        for path in TEMPLATES:
            with self.subTest(file=path.name):
                self.assertEqual(wanted - names_offered(path), set())

    def test_no_database_is_offered_that_the_settings_cannot_open(self):
        for path in TEMPLATES + GUIDES:
            engines = set(re.findall(r'DB_ENGINE=(django\S+)', read(path)))
            with self.subTest(file=path.name):
                self.assertLessEqual(engines, {'django.db.backends.postgresql'})


class PostgresqlSettingsTest(SimpleTestCase):
    def test_no_server_options_are_sent(self):
        """The server splits `options` on spaces, so "read committed" refused every connection."""
        code = (
            'import json, decouple\n'
            'decouple.config = decouple.Config(decouple.RepositoryEmpty())\n'
            'from ndas import settings as s\n'
            'print(json.dumps(s.DATABASES["default"]["OPTIONS"]))\n'
        )
        env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'TEMP', 'HOME') if k in os.environ}
        env.update(SECRET_KEY=get_random_secret_key(), DB_ENGINE='django.db.backends.postgresql',
                   DB_NAME='n', DB_USER='u', DB_PASSWORD='p')
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'connect_timeout': 60})


class InstructionsTest(SimpleTestCase):
    def test_copy_commands_name_files_that_exist(self):
        found = 0
        for path in TEMPLATES + GUIDES + [ROOT / 'deploy.sh']:
            for source in re.findall(r'\bcp ("[^"]+"|\S+) \.env(?![\w.])', read(path)):
                if '<' in source:  # e.g. a time stamp to fill in
                    continue
                found += 1
                with self.subTest(file=path.name, source=source):
                    self.assertTrue((ROOT / source.strip('"')).is_file())
        self.assertTrue(found)

    def test_profiles_do_not_ask_for_an_interpreter_in_passenger_wsgi(self):
        for path in TEMPLATES:
            with self.subTest(file=path.name):
                self.assertNotRegex(read(path), r"INTERP|passenger_wsgi\.py[^\n]*venv")

    def test_every_nginx_proxy_sends_the_scheme(self):
        """Without it a request over HTTPS looks like HTTP and is redirected to itself for ever."""
        found = 0
        for path in TEMPLATES + GUIDES:
            for block in re.findall(r'location [^{]*\{([^}]*)\}', read(path)):
                if 'proxy_pass' in block:
                    found += 1
                    with self.subTest(file=path.name):
                        self.assertIn('proxy_set_header X-Forwarded-Proto $scheme;', block)
        self.assertTrue(found)

    def test_patient_fields_in_the_agent_guide_exist(self):
        names = set(re.findall(r'(?m)^patient\.(\w+)', read(ROOT / 'CLAUDE.md')))
        self.assertTrue(names)
        self.assertEqual(names - {field.name for field in Patient._meta.get_fields()}, set())
