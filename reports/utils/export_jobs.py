"""
Excel exports that run outside the request (ADV-33).

Building a workbook can outlast a worker's timeout, so the view only records
the request, starts `manage.py run_report_export <job_id>` as a detached
process (the pattern `backup` uses) and sends the user to a status page that
polls. Job state lives in small JSON files under PRIVATE_REPORTS_ROOT/jobs:
no migration, and `purge_report_files` removes them with the rest.

`<job_id>.json`         the request: kind, owning user and session, parameters
`<job_id>.status.json`  pending | running | done | failed, plus the output file

Files hold only request parameters and the output's path, never patient data.
"""
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid

from django.conf import settings

from reports.utils.storage import get_reports_dir

logger = logging.getLogger(__name__)

KIND_BUILDER = 'builder'
KIND_PER_INSTITUTION = 'per_institution'
KIND_CROSS_INSTITUTION = 'cross_institution'
KINDS = (KIND_BUILDER, KIND_PER_INSTITUTION, KIND_CROSS_INSTITUTION)

PENDING, RUNNING, DONE, FAILED = 'pending', 'running', 'done', 'failed'
ACTIVE = (PENDING, RUNNING)

# A job whose process died leaves 'pending'/'running' behind; past this it is
# reported as failed so the page stops polling.
STALE_AFTER_SECONDS = 60 * 60

JOB_ID_RE = re.compile(r'^[0-9a-f]{32}$')


def is_valid_job_id(job_id):
    return bool(job_id) and bool(JOB_ID_RE.match(job_id))


def _path(job_id, suffix):
    return os.path.join(get_reports_dir('jobs'), f'{job_id}{suffix}')


def _write_json(path, data):
    tmp = f'{path}.{uuid.uuid4().hex}.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def create_job(kind, user_id, session_key, params):
    if kind not in KINDS:
        raise ValueError(f'unknown export kind {kind!r}')
    job_id = uuid.uuid4().hex
    _write_json(_path(job_id, '.json'), {
        'kind': kind, 'user_id': user_id, 'session_key': session_key, 'params': params,
    })
    write_status(job_id, PENDING)
    return job_id


def read_spec(job_id):
    return _read_json(_path(job_id, '.json')) if is_valid_job_id(job_id) else None


def write_status(job_id, state, **extra):
    _write_json(_path(job_id, '.status.json'), {'state': state, **extra})


def read_status(job_id):
    """The job's status dict, or None. A pending/running job nothing has touched
    for `STALE_AFTER_SECONDS` is reported as failed."""
    if not is_valid_job_id(job_id):
        return None
    path = _path(job_id, '.status.json')
    status = _read_json(path)
    if status is None:
        return None
    if status.get('state') in ACTIVE:
        try:
            age = time.time() - os.path.getmtime(path)
        except OSError:
            age = 0
        if age > STALE_AFTER_SECONDS:
            return {'state': FAILED, 'message': 'The export stopped before it finished. Please try again.'}
    return status


def output_path(status):
    """Absolute path of a done job's file, only if it really is under the reports root."""
    rel = (status or {}).get('file')
    if not rel:
        return None
    root = os.path.realpath(str(settings.PRIVATE_REPORTS_ROOT))
    path = os.path.realpath(os.path.join(root, rel))
    if os.path.commonpath([path, root]) != root or not os.path.isfile(path):
        return None
    return path


def launch(job_id):
    """Start `run_report_export <job_id>` detached from this worker. Marks the
    job failed (and re-raises) when the process cannot be started."""
    manage_py = str(settings.BASE_DIR / 'manage.py')
    kwargs = {'cwd': str(settings.BASE_DIR)}
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs['start_new_session'] = True
    try:
        with open(_path(job_id, '.log'), 'ab') as log_file:
            subprocess.Popen(
                [sys.executable, manage_py, 'run_report_export', job_id],
                stdout=log_file, stderr=log_file, stdin=subprocess.DEVNULL, **kwargs,
            )
    except OSError:
        logger.exception('Could not start the export process for job %s.', job_id)
        write_status(job_id, FAILED, message='The export could not be started. Please try again.')
        raise
