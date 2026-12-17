"""Start a `manage.py` command as a detached process (survives the worker).

Shared by the report exports (`reports.utils.export_jobs`) and the video
metadata extraction (`video.metadata_jobs`); `backup.views` has its own older
copy. stdout/stderr are appended to `log_path`, stdin is closed.
"""
import os
import subprocess
import sys

from django.conf import settings


def launch_manage_command(args, log_path):
    """Raises `OSError` when the log cannot be opened or the process cannot start."""
    kwargs = {'cwd': str(settings.BASE_DIR)}
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs['start_new_session'] = True
    os.makedirs(os.path.dirname(str(log_path)), exist_ok=True)
    with open(log_path, 'ab') as log_file:
        subprocess.Popen(
            [sys.executable, str(settings.BASE_DIR / 'manage.py'), *[str(a) for a in args]],
            stdout=log_file, stderr=log_file, stdin=subprocess.DEVNULL, **kwargs,
        )
