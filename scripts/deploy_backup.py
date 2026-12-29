#!/usr/bin/env python3
"""
Back up the database and the media folder that the app really uses.

deploy.sh runs this before it migrates. Database and MEDIA_ROOT come from the
Django settings, so .env decides, not the files that happen to be in the app
root. Everything goes to backups/ (owner only).

Exit code 0 means that every backup was made and checked. Any problem gives a
message and exit code 1, and leaves no half-written file under a final name.

    python scripts/deploy_backup.py
"""
import os
import sqlite3
import subprocess
import sys
import tarfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class BackupError(Exception):
    pass


def _write(target, make):
    """Let make(path) write a partial file; it gets its real name only when complete."""
    partial = target.with_name(target.name + '.partial')
    try:
        make(partial)
        if not partial.is_file() or partial.stat().st_size == 0:
            raise BackupError(f'{target.name} is empty.')
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def _copy_sqlite(source, target):
    # Not a file copy: the app may be writing, and recent data may still be in the -wal file.
    # mode=rw, because plain connect() would create a missing database.
    with closing(sqlite3.connect(f'{source.as_uri()}?mode=rw', uri=True, timeout=120)) as live, \
            closing(sqlite3.connect(target)) as copy:
        live.backup(copy)
        result = copy.execute('PRAGMA integrity_check').fetchone()[0]
    if result != 'ok':
        raise BackupError(f'The database copy is damaged: {result}')


def _dump_postgresql(db, target):
    command = ['pg_dump', '--no-password', f'--file={target}']
    for option, key in (('--host', 'HOST'), ('--port', 'PORT'), ('--username', 'USER')):
        if db.get(key):
            command.append(f'{option}={db[key]}')
    command.append(f"--dbname={db['NAME']}")
    # The password must not be an argument: other accounts can see those
    env = {**os.environ, 'PGPASSWORD': str(db.get('PASSWORD') or '')}
    try:
        result = subprocess.run(command, env=env)
    except FileNotFoundError:
        raise BackupError('pg_dump was not found. Install the PostgreSQL client tools.') from None
    if result.returncode:
        raise BackupError(f'pg_dump failed with exit code {result.returncode}.')


def backup_database(db, folder, stamp):
    engine = db['ENGINE']
    if engine.endswith('.sqlite3'):
        source = Path(db['NAME']).resolve()
        if not source.is_file():
            raise BackupError(f'The database {source} does not exist.')
        return _write(folder / f'db_{stamp}.sqlite3', lambda path: _copy_sqlite(source, path))
    if 'postgresql' in engine:
        return _write(folder / f'db_{stamp}.sql', lambda path: _dump_postgresql(db, path))
    raise BackupError(f'No backup method for the database engine {engine}.')


def backup_media(media_root, folder, stamp):
    """Archive the media folder as media/. Returns None if it has no files."""
    media = Path(media_root).resolve()
    if not media.is_dir():
        raise BackupError(f'The media folder {media} does not exist. Check MEDIA_ROOT in .env.')
    if folder.resolve().is_relative_to(media):
        raise BackupError(f'The backup folder is inside the media folder {media}.')
    if not any(media.iterdir()):
        return None

    def archive(path):
        # Level 1: videos and images are compressed already
        with tarfile.open(path, 'w:gz', compresslevel=1) as tar:
            tar.add(media, arcname='media')

    return _write(folder / f'media_{stamp}.tar.gz', archive)


def main():
    os.umask(0o077)
    # Relative paths in .env start at the app root, as they do for the app
    os.chdir(BASE_DIR)
    sys.path.insert(0, str(BASE_DIR))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ndas.settings')
    folder = BASE_DIR / 'backups'
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    try:
        from django.conf import settings
        db, media_root = settings.DATABASES['default'], settings.MEDIA_ROOT
        folder.mkdir(mode=0o700, exist_ok=True)
        print(f"Database backed up to: {backup_database(db, folder, stamp)}", flush=True)
        media = backup_media(media_root, folder, stamp)
        print(f'Media backed up to: {media}' if media else f'No media files in {media_root}')
    except Exception as error:  # any problem must stop deploy.sh
        print(f'BACKUP FAILED: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
