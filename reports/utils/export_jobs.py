"""
Excel exports that run outside the request (ADV-33).

Building a workbook can outlast a worker's timeout, so the view only records
the request, starts `manage.py run_report_export <job_id>` as a detached
process (the pattern `backup` uses) and sends the user to a status page that
polls. Job state lives in small JSON files under PRIVATE_REPORTS_ROOT/jobs:
no migration, and `purge_report_files` removes them with the rest.

`<job_id>.json`         the request: kind, owning user, hash of the session key, parameters
`<job_id>.status.json`  pending | running | done | failed, plus the output file

Files hold only request parameters and the output's path, never patient data.
"""
import json
import logging
import os
import re
import time
import uuid

from django.conf import settings
from django.utils.crypto import constant_time_compare, salted_hmac

from ndas.custom_codes.detached import launch_manage_command
from reports.utils.storage import get_reports_dir

logger = logging.getLogger(__name__)

KIND_BUILDER = 'builder'
KIND_PER_INSTITUTION = 'per_institution'
KIND_CROSS_INSTITUTION = 'cross_institution'
KIND_LABELS = {
    KIND_BUILDER: 'Research export',
    KIND_PER_INSTITUTION: 'Institution report',
    KIND_CROSS_INSTITUTION: 'Network report',
}
KINDS = tuple(KIND_LABELS)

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


def _session_hash(session_key):
    """The key itself would let a reader of the job files take over the session."""
    return salted_hmac('reports.export_jobs', session_key, algorithm='sha256').hexdigest()


def create_job(kind, user_id, session_key, params):
    if kind not in KINDS:
        raise ValueError(f'unknown export kind {kind!r}')
    job_id = uuid.uuid4().hex
    _write_json(_path(job_id, '.json'), {
        'kind': kind, 'user_id': user_id,
        'session': _session_hash(session_key), 'params': params,
    })
    write_status(job_id, PENDING)
    return job_id


def read_spec(job_id):
    return _read_json(_path(job_id, '.json')) if is_valid_job_id(job_id) else None


def is_owner(spec, user_id, session_key):
    """Whether this user started the job in this session."""
    return bool(
        spec and session_key and spec.get('user_id') == user_id
        and constant_time_compare(spec.get('session') or '', _session_hash(session_key))
    )


def list_jobs(user_id, session_key):
    """[(job id, spec, status, creation time)] of this user and session, newest first."""
    jobs = []
    for name in os.listdir(get_reports_dir('jobs')):
        job_id, extension = os.path.splitext(name)
        if extension != '.json' or not is_valid_job_id(job_id):
            continue
        spec, status = read_spec(job_id), read_status(job_id)
        if status is None or not is_owner(spec, user_id, session_key):
            continue
        try:
            created = os.path.getmtime(_path(job_id, '.json'))
        except OSError:
            continue  # purged a moment ago
        jobs.append((job_id, spec, status, created))
    return sorted(jobs, key=lambda job: job[3], reverse=True)


def delete_job(job_id):
    """Remove a job that has ended, its workbook first. Raises OSError if the
    workbook cannot be removed; the job is then still listed."""
    path = output_path(read_status(job_id))
    if path:
        os.remove(path)
    for suffix in ('.status.json', '.log', '.json'):
        try:
            os.remove(_path(job_id, suffix))
        except OSError:
            pass  # holds no patient data; purge_report_files removes it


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
    try:
        launch_manage_command(['run_report_export', job_id], _path(job_id, '.log'))
    except OSError:
        logger.exception('Could not start the export process for job %s.', job_id)
        write_status(job_id, FAILED, message='The export could not be started. Please try again.')
        raise
