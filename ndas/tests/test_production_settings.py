"""
ndas/tests/test_production_settings.py -- CR-01 (F-026 to F-029, F-076, F-212)

Settings are read once at import time, so each case imports ndas.settings in a
fresh process. The process gets a minimal environment and an empty decouple
repository, so neither the real .env nor the developer's shell can change a
result.

No assertion message here may contain a key or a password: test output is
often pasted into tickets.
"""
import json
import os
import re
import subprocess
import sys

from decouple import RepositoryEnv
from django.conf import settings
from django.core.management.utils import get_random_secret_key
from django.test import SimpleTestCase

ENV_FILES_DIR = settings.BASE_DIR / 'env files'
PRODUCTION_PROFILES = (
    '.env.production.example',
    '.env.production.demo.example',
    '.env.production.live.example',
    '.env.production.postgresql.example',
)
CPANEL_PROFILES = PRODUCTION_PROFILES[:3]
DOCS_WITH_SAMPLES = (
    ENV_FILES_DIR / '.env.example',
    ENV_FILES_DIR / '.env.README.md',
    settings.BASE_DIR / 'DEPLOYMENT.md',
    settings.BASE_DIR / 'CLAUDE.md',
)

_IMPORT_SETTINGS = """
import json, decouple
decouple.config = decouple.Config(decouple.RepositoryEmpty())
from ndas import settings as s
print(json.dumps([s.SECURE_HSTS_SECONDS, s.SECURE_HSTS_INCLUDE_SUBDOMAINS, s.SECURE_HSTS_PRELOAD]))
"""


def import_settings(**env):
    """Import ndas.settings in a new process with only these settings."""
    base = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'TEMP', 'HOME') if k in os.environ}
    return subprocess.run(
        [sys.executable, '-c', _IMPORT_SETTINGS],
        cwd=settings.BASE_DIR, env={**base, **env},
        capture_output=True, text=True, timeout=60,
    )


def profile(name):
    return RepositoryEnv(ENV_FILES_DIR / name).data


class SecretKeyTest(SimpleTestCase):
    def assertRefused(self, key):
        result = import_settings(SECRET_KEY=key, DEBUG='False')
        self.assertTrue(result.returncode != 0, 'the app started with a public key')
        self.assertTrue('ImproperlyConfigured' in result.stderr, 'wrong error')
        self.assertTrue('get_random_secret_key' in result.stderr, 'no advice on how to make a key')
        self.assertFalse(key in result.stderr + result.stdout, 'the error shows the key')

    def test_production_profile_keys_are_refused(self):
        for name in PRODUCTION_PROFILES:
            with self.subTest(profile=name):
                self.assertRefused(profile(name)['SECRET_KEY'])

    def test_document_sample_keys_are_refused(self):
        for path in DOCS_WITH_SAMPLES:
            samples = set(re.findall(r'(?m)^SECRET_KEY=(\S+)', path.read_text(encoding='utf-8')))
            self.assertTrue(samples, f'no sample found in {path.name}')
            for number, sample in enumerate(sorted(samples)):
                with self.subTest(file=path.name, sample=number):
                    self.assertRefused(sample)

    def test_letter_case_does_not_matter(self):
        key = profile('.env.production.example')['SECRET_KEY']
        self.assertRefused(key.lower())
        self.assertRefused(key.title())

    def test_development_key_is_refused(self):
        self.assertRefused(profile('.env.development.example')['SECRET_KEY'])

    def test_random_key_starts(self):
        result = import_settings(SECRET_KEY=get_random_secret_key(), DEBUG='False')
        self.assertTrue(result.returncode == 0, 'the app refused a random key')

    def test_public_keys_are_allowed_in_development(self):
        for name in ('.env.development.example', '.env.production.example'):
            with self.subTest(profile=name):
                result = import_settings(SECRET_KEY=profile(name)['SECRET_KEY'], DEBUG='True')
                self.assertTrue(result.returncode == 0, 'the app refused a key in development')


class HstsTest(SimpleTestCase):
    def hsts(self, **env):
        result = import_settings(SECRET_KEY=get_random_secret_key(), **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_production_default_is_one_hour_for_this_host_only(self):
        self.assertEqual(self.hsts(DEBUG='False'), [3600, False, False])

    def test_production_reads_the_setting(self):
        self.assertEqual(self.hsts(DEBUG='False', SECURE_HSTS_SECONDS='604800'), [604800, False, False])

    def test_development_is_always_off(self):
        self.assertEqual(self.hsts(DEBUG='True')[0], 0)
        self.assertEqual(self.hsts(DEBUG='True', SECURE_HSTS_SECONDS='604800')[0], 0)


class ProductionProfileTest(SimpleTestCase):
    def test_passwords_are_placeholders(self):
        for name in PRODUCTION_PROFILES:
            for key, value in profile(name).items():
                if key.endswith('PASSWORD'):
                    with self.subTest(profile=name, key=key):
                        is_placeholder = value == 'CHANGE-THIS' or value.startswith('your-')
                        self.assertTrue(is_placeholder, 'not a placeholder')

    def test_debug_is_off(self):
        for name in PRODUCTION_PROFILES:
            with self.subTest(profile=name):
                self.assertEqual(profile(name)['DEBUG'], 'False')

    def test_media_is_outside_the_public_web_folder(self):
        for name in PRODUCTION_PROFILES:
            with self.subTest(profile=name):
                self.assertNotIn('public_html', profile(name)['MEDIA_ROOT'])
        for name in CPANEL_PROFILES:
            with self.subTest(profile=name):
                self.assertRegex(profile(name)['MEDIA_ROOT'], r'^/home/[^/]+/[^/]+/media/$')

    def test_document_samples_keep_media_outside_the_public_web_folder(self):
        for path in DOCS_WITH_SAMPLES:
            with self.subTest(file=path.name):
                self.assertNotRegex(path.read_text(encoding='utf-8'), r'MEDIA_ROOT=\S*public_html')

    def test_hsts_starts_small(self):
        for name in PRODUCTION_PROFILES:
            with self.subTest(profile=name):
                data = profile(name)
                self.assertEqual(data['SECURE_HSTS_SECONDS'], '3600')
                self.assertEqual(data['SECURE_HSTS_INCLUDE_SUBDOMAINS'], 'False')
                self.assertEqual(data['SECURE_HSTS_PRELOAD'], 'False')
