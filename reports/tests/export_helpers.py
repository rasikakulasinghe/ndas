"""Helpers for tests of the background Excel exports (ADV-33)."""
import json
from unittest.mock import patch

from django.core.management import call_command


def run_inline():
    """Patch the detached launch so the export command runs in the test process."""
    return patch(
        'reports.utils.export_jobs.launch',
        side_effect=lambda job_id: call_command('run_report_export', job_id),
    )


def fetch_export(test, client, response):
    """Follow a queued export to its file: POST response -> status page -> poll -> download."""
    test.assertEqual(response.status_code, 302, getattr(response, 'content', b'')[:300])
    status_url = response['Location']
    test.assertEqual(client.get(status_url).status_code, 200)
    polled = client.get(status_url, {'json': 1})
    data = json.loads(polled.content)
    test.assertEqual(data['state'], 'done', data)
    return client.get(data['download_url'])
