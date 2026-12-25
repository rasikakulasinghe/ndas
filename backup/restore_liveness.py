"""
Liveness and commit markers for a running restore (EDGE-50).

The stale-job sweep judges a job by `updated_at`, which only moves when the
progress percent changes. A restore with a long silent stage (a big apply
transaction, which on SQLite also blocks every other DB writer) looks dead
while alive. Two small files in the upload's own directory fix that without a
migration or a DB write:

- heartbeat: a thread in the `run_restore` process touches it every
  `HEARTBEAT_INTERVAL` seconds. It dies with the process, so a killed restore
  still goes stale. The sweep skips a job whose heartbeat is fresh.
- committed marker: written once the additive import has committed its first
  patient, or a full restore its one transaction. After that the upload must
  never go back to `confirmed` (a retry would import the committed patients
  again, or replace newer work), so the sweep marks it applied.
"""
import logging
import os
import threading
from datetime import timedelta

from backup import restore_validation

logger = logging.getLogger(__name__)

# A pending or running job with no sign of life for this long is taken for dead.
STALE_JOB_AFTER = timedelta(minutes=30)
HEARTBEAT_INTERVAL = 60  # seconds
HEARTBEAT_NAME = 'restore.heartbeat'


def _marker(upload, name):
    return restore_validation.get_upload_dir(upload) / name


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a'):
        pass
    os.utime(path, None)


def committed_name(job_id):
    return f'restore-{job_id}.committed'


def mark_committed(upload, job_id):
    """Best-effort: a failure here must never undo or abort committed data."""
    try:
        _touch(_marker(upload, committed_name(job_id)))
    except OSError:
        logger.exception("RestoreUpload %s: could not write the committed marker.", upload.id)


def has_committed(upload, job_id):
    return os.path.exists(_marker(upload, committed_name(job_id)))


def heartbeat_is_fresh(upload, cutoff):
    """True when the running restore touched its heartbeat after `cutoff` (aware datetime)."""
    try:
        return os.path.getmtime(_marker(upload, HEARTBEAT_NAME)) >= cutoff.timestamp()
    except OSError:
        return False


class Heartbeat:
    """Context manager: touch the upload's heartbeat file every `interval` seconds."""

    def __init__(self, upload, interval=None):
        self._path = _marker(upload, HEARTBEAT_NAME) if upload is not None else None
        self._interval = interval or HEARTBEAT_INTERVAL
        self._stop = threading.Event()
        self._thread = None

    def _beat(self):
        try:
            _touch(self._path)
        except OSError:
            logger.exception("Restore heartbeat could not be written.")

    def _run(self):
        while not self._stop.wait(self._interval):
            self._beat()

    def __enter__(self):
        if self._path is not None:
            self._beat()
            self._thread = threading.Thread(target=self._run, name='restore-heartbeat', daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        return False
