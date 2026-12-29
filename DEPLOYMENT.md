# NDAS Deployment Guide

Complete deployment guide for the Neurodevelopmental Assessment System (NDAS).

## Table of Contents

- [Prerequisites](#prerequisites)
- [Local Development](#local-development)
- [Deployment Options](#deployment-options)
- [Option 1: cPanel/Shared Hosting (SQLite)](#option-1-cpanelshared-hosting-sqlite)
- [Option 2: VPS with PostgreSQL](#option-2-vps-with-postgresql)
- [Post-Deployment](#post-deployment)
- [Troubleshooting](#troubleshooting)
- [Maintenance](#maintenance)

---

## Prerequisites

### System Requirements

- **Python**: 3.11 or higher (`numpy` in `requirements.txt` does not install on 3.10). `requirements.txt` pins `Django~=5.2.0` specifically because the demo.ndas.lk/ndas.lk cPanel accounts top out at Python 3.11.15 (no 3.12+ offered as of 2026-09-06) -- Django 6.0 needs Python >=3.12 and will refuse to install on this host. If the host later adds 3.12+, Django can be upgraded and this constraint revisited.
- **Database**: SQLite (default) or PostgreSQL 12+
- **Memory**: Minimum 512MB RAM (2GB+ recommended)
- **Storage**: 10GB+ (depending on video storage needs)
- **External Dependencies**:
  - FFmpeg: optional fallback only. `ndas/custom_codes/custom_methods.py`'s
    `extract_video_metadata()` tries `moviepy` first, which resolves its own
    ffmpeg binary via `imageio-ffmpeg` (already pinned in `requirements.txt` --
    no system install needed for this path). It only shells out to a system
    `ffprobe` if `moviepy` fails, logging a warning if that binary isn't
    found. Install system FFmpeg only if you want that fallback to work too.
  - Redis (optional, for caching) -- **its Python client is only in
    `requirements-vps.txt`**, not in `requirements.txt`. When `REDIS_URL` is set,
    `ndas/settings.py` uses Django's built-in
    `django.core.cache.backends.redis.RedisCache`, which needs `redis` (not
    `django-redis`). Without it, the first cache access raises
    `ModuleNotFoundError`. See [1.9](#19-caching-sessions-and-rate-limiting-without-redis).

### Required Packages

| File | Install it on |
|------|---------------|
| `requirements.txt` | Every machine. Enough for cPanel |
| `requirements-vps.txt` | A VPS: adds Gunicorn, the PostgreSQL driver and the Redis client |
| `requirements-dev.txt` | A developer's computer only: adds formatters and Playwright |

`pip install -r` does not remove packages that an older version of these files had. To
remove them, create the virtual environment again.

---

## Local Development

### Quick Start

```bash
# 1. Activate the virtual environment
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS/Linux

# 2. Point .env at the development profile (copies env files/.env.development.example -> .env)
python scripts\switch_env.py development

# 3. Install dependencies, migrate, run
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Open http://127.0.0.1:8000/ -- it should 302-redirect to `/users/login/` (200). If you see a Django
error page instead, or the browser can't connect at all, see the dedicated troubleshooting section below.

### Development `.env` Profile

`env files/.env.development.example` sets, among others:

- `DEBUG=True`
- `ALLOWED_HOSTS=127.0.0.1,localhost`
- `SECURE_SSL_REDIRECT=False`, `SESSION_COOKIE_SECURE=False`, `CSRF_COOKIE_SECURE=False` (no HTTPS locally)
- `RATELIMIT_ENABLE=False`
- SQLite (no `DB_ENGINE` set -- `ndas/settings.py` defaults to `db.sqlite3` in `BASE_DIR`)
- `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend`

### Troubleshooting: dev server won't load in the browser

**Port already in use.** A previous `runserver` that was never stopped keeps the port bound:

```powershell
netstat -ano | findstr :8000          # find the PID bound to 8000
Get-Process -Id <pid>                 # confirm it's an old python.exe manage.py runserver
Stop-Process -Id <pid> -Force         # free the port, then re-run step 3 above
```

**Browser shows a Django `DisallowedHost` page (or a bare 400), or redirects to
`https://127.0.0.1:8000/` and then fails to connect.** This is not a code bug -- it means a real OS
environment variable is overriding `.env`. Every setting in `ndas/settings.py` is read via
`decouple.config(...)`, and **python-decouple always checks real OS environment variables before
falling back to the `.env` file** -- silently, with no warning if they disagree. If `ALLOWED_HOSTS`,
`SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, or `SECRET_KEY` is exported in
the shell you launched `runserver` from, its value wins over whatever `.env` says -- even a correct,
freshly-switched development `.env`.

This typically happens after copying/pasting values from one of the `env files/.env.production.*.example`
templates into a terminal (e.g. while preparing a demo/live deployment) -- those exports outlive the
work they were made for and silently poison every `manage.py` command run from that same terminal
afterward, including ones started much later in the session.

Diagnose:

```powershell
# PowerShell
Get-ChildItem Env: | Where-Object { $_.Name -match 'ALLOWED_HOSTS|SECURE_|SECRET_KEY|SESSION_COOKIE|CSRF_COOKIE|^DEBUG$' }
```

```bash
# Git Bash / WSL
env | grep -iE 'allowed_hosts|secure_|secret_key|session_cookie|csrf_cookie|^debug='
```

If any of these print production-looking values (a real domain in `ALLOWED_HOSTS`, `True` for the
`SECURE_*`/`*_COOKIE_SECURE` flags, a non-dev `SECRET_KEY`), that is the problem. Fix by clearing them
in the current session:

```powershell
Remove-Item Env:ALLOWED_HOSTS, Env:SECURE_SSL_REDIRECT, Env:SESSION_COOKIE_SECURE, Env:CSRF_COOKIE_SECURE, Env:SECURE_HSTS_INCLUDE_SUBDOMAINS, Env:SECURE_HSTS_PRELOAD, Env:SECURE_PROXY_SSL_HEADER, Env:SECRET_KEY -ErrorAction SilentlyContinue
```

or, more reliably, close the terminal and open a brand new one before running `manage.py runserver`
again -- exported variables don't survive a fresh shell unless a startup script (PowerShell profile,
`.bashrc`, a VS Code `terminal.integrated.env.*` setting, etc.) re-sets them, which is worth checking
if the problem keeps recurring in every new terminal.

A server process already holds whatever environment it was started with for its entire lifetime --
fixing the environment in your *current* terminal does nothing for an old `runserver` still running
from a contaminated one. Always free the port (see above) and start a fresh process after fixing the
environment.

---

## Deployment Options

Choose the deployment option that best fits your infrastructure:

1. **cPanel/Shared Hosting** - Best for small to medium deployments with limited video storage
2. **VPS/Cloud Server** - Best for large deployments with PostgreSQL and high traffic

---

## Option 1: cPanel/Shared Hosting (SQLite)

### 1.0 Two Domains, One Hosting Account (demo.ndas.lk + ndas.lk)

When both a demo and a live site share one cPanel account, give each domain
its own **application root** (its own code checkout, its own cPanel "Python
App", its own venv) rather than pointing both domains at one checkout:

```
/home/rasikakulasinghe/
  |-- ndas-demo/            # cPanel Python App root for demo.ndas.lk
  |   |-- .env               (from env files/.env.production.demo.example)
  |   |-- passenger_wsgi.py  (from passenger_wsgi.py.example)
  |   |-- media/             (uploaded patient files -- private)
  |   `-- db.sqlite3
  |-- ndas-live/            # cPanel Python App root for ndas.lk
  |   |-- .env               (from env files/.env.production.live.example)
  |   |-- passenger_wsgi.py  (from passenger_wsgi.py.example)
  |   |-- media/             (uploaded patient files -- private)
  |   `-- db.sqlite3
  `-- public_html/           # static files only, never media
      |-- demo.ndas.lk/static/
      `-- ndas.lk/static/
```

> **Never put `media/` inside `public_html`.** Apache serves files there itself,
> before the app runs, so patient videos and documents would open without a
> login. If a site already has them there, follow
> [1.6.3](#163-existing-sites-move-patient-files-out-of-public_html) now.

Each app root is a full copy of this repo. Inside each one:

```bash
python scripts/switch_env.py production-demo   # inside ndas-demo/
python scripts/switch_env.py production-live   # inside ndas-live/
```

This copies the matching template (`env files/.env.production.demo.example`
or `.env.production.live.example`) over that app root's own `.env`, backing
up whatever was there first. Because the two app roots are separate
directories, their `.env` and `db.sqlite3` files never collide on disk --
switching one never touches the other's data. Give each domain its own
`SECRET_KEY` and email account (the templates leave these as placeholders on
purpose; the script never fills them in).

> **`git pull` does not touch local data.** `db.sqlite3`, `.env` and
> `passenger_wsgi.py` are no longer in the repository, and `.gitignore` keeps
> them out. Older commits still contain them, so the history holds patient data
> and old secrets: keep the repository private, replace every password or key
> that was ever in a committed `.env`, and do not share a full clone until the
> history is cleaned. Before the first `git pull` in a checkout made while these
> files were still tracked, copy them to a folder outside it: that pull can
> delete them.

### 1.1 Prepare Environment

```bash
# 1. Upload code to server
# Upload entire project directory to: /home/username/ndas/
# Keep it OUTSIDE public_html for security

# 2. Create virtual environment via cPanel Python App
# - Python Version: highest 3.11+ your cPanel account offers (3.11.x is
#   confirmed working for demo/live -- see 1.6). Django is pinned to
#   ~=5.2.0 to match; only move to Django 6.0 once the host offers 3.12+.
# - Application Root: /home/username/ndas
# - Application URL: yourdomain.com
```

### 1.2 Configure Environment

```bash
# 1. Copy the settings template to .env (demo.ndas.lk and ndas.lk: see 1.0)
python scripts/switch_env.py production

# 2. Edit .env file
nano .env

# Update these critical settings:
# - SECRET_KEY (generate new one -- the app refuses to start in production
#   with a sample key from this repository)
# - ALLOWED_HOSTS (your domain)
# - EMAIL settings
# - STATIC_ROOT (in public_html) and MEDIA_ROOT (in the app root, NOT public_html)
```

**Example .env for cPanel:**

```env
SECRET_KEY=your-generated-secret-key-here
DEBUG=False
ALLOWED_HOSTS=yourdomain.com,www.yourdomain.com

STATIC_ROOT=/home/username/public_html/yourdomain.com/static/
MEDIA_ROOT=/home/username/ndas/media/

EMAIL_HOST=mail.yourdomain.com
EMAIL_HOST_USER=noreply@yourdomain.com
EMAIL_HOST_PASSWORD=your-password

SECURE_SSL_REDIRECT=True
SECURE_HSTS_SECONDS=3600
SESSION_COOKIE_SECURE=True
CSRF_COOKIE_SECURE=True
```

### 1.3 Install Dependencies

```bash
# Activate virtual environment (path/version come from cPanel's
# "Setup Python App" page for this app root -- 3.11 is confirmed working
# for demo/live on this host)
source /home/username/virtualenv/ndas/3.11/bin/activate

# Install requirements
pip install -r requirements.txt

# Must not report ndas.E001: without the system library libmagic, the content
# checks of uploads pass every file. If it does, ask the host to install libmagic.
python manage.py check --deploy
```

### 1.4 Setup Database and Static Files

```bash
# Create necessary directories
mkdir -p /home/username/public_html/yourdomain.com/static

# Private folders, in the app root -- never in public_html
mkdir -p /home/username/ndas/media /home/username/ndas/logs /home/username/ndas/backups
chmod 700 /home/username/ndas/media /home/username/ndas/logs /home/username/ndas/backups

# Run migrations
python manage.py migrate

# Collect static files
python manage.py collectstatic --noinput

# Create superuser
python manage.py createsuperuser
```

### 1.5 Configure File Permissions

```bash
# Code
chmod 755 /home/username/ndas
chmod 644 /home/username/ndas/*.py

# Private: secrets and patient data, readable only by your account
chmod 600 /home/username/ndas/.env /home/username/ndas/db.sqlite3
mkdir -p /home/username/ndas/private_reports   # generated patient reports, see 1.8.2
chmod 700 /home/username/ndas/media /home/username/ndas/logs /home/username/ndas/backups /home/username/ndas/private_reports
if [ -d /home/username/ndas/.env_backups ]; then   # old .env copies made by switch_env.py
  chmod 700 /home/username/ndas/.env_backups
  find /home/username/ndas/.env_backups -type f -exec chmod 600 {} +
fi
# Used by the cron jobs in 1.8, which fail if their folder is missing
mkdir -p /home/username/backups/ndas-demo /home/username/backups/ndas-live
chmod 700 /home/username/backups /home/username/backups/ndas-demo /home/username/backups/ndas-live

# Public: Apache must be able to read the static files
chmod -R u=rwX,go=rX /home/username/public_html/yourdomain.com/static
```

On a shared host, other accounts may be able to read any file that is not
private. `deploy.sh` (`setup`, `update` and `backup`) applies the private modes
to `.env`, `.env_backups/`, the SQLite database, `media/`, `logs/`, `backups/` and
`private_reports/` in the app root.

### 1.6 Create Passenger WSGI

Running `python scripts/switch_env.py production-demo` (or
`production-live`) now also (re)copies `passenger_wsgi.py` in this app root
from `passenger_wsgi.py.example` verbatim -- you no longer need to
hand-copy the `.example` file for these two domains. Both domains use the
identical file; there is nothing domain-specific left in it (see the
incident note below for why).

> **Incident note (resolved 2026-09-06): do not re-exec a specific
> interpreter from passenger_wsgi.py.** An earlier version of this file
> manually pinned and re-exec'd a specific venv's Python via `os.execl()`
> (to work around this cPanel account's "Setup Python App" selector topping
> out at Python 3.11.15, no 3.12+ offered -- which is also why
> `requirements.txt` is pinned to `Django~=5.2.0`, not 6.0). That re-exec
> fought Passenger's own interpreter selection: cPanel's "Setup Python App"
> already launches `passenger_wsgi.py` with the correct interpreter for
> that app's configured venv, so re-exec'ing a second time from inside the
> script broke the boot silently -- a 500 "could not be started" page, no
> traceback in `django.log`, and nothing in the Passenger log except a
> stray `tput: No value for $TERM and no -T specified` line for every spawn
> attempt. Removing the `os.execl()` and simply doing
> `from ndas.wsgi import application` fixed it. **Never add interpreter
> selection logic back into this file** -- if cPanel ever recreates an app
> under a different venv/Python version, that's set on the "Setup Python
> App" page itself, not in `passenger_wsgi.py`.

For any other app root (a new domain), still copy
`passenger_wsgi.py.example` to `passenger_wsgi.py` by hand -- no editing
needed. A missing `passenger_wsgi.py`, or one that merges two statements
onto one line during a hand-edit (as happened once on demo.ndas.lk), is one
of the most common causes of a 500 error with no application-level log
output on cPanel.

### 1.6.1 Media File Delivery (`MEDIA_SERVE_MODE`)

Every `/media/<path>` request goes through
`institution.views.protected_media_view`, which checks the login and the
institution before any file is opened. `MEDIA_SERVE_MODE` in `.env` then
decides who sends the bytes:

| Value | Who sends the file | Use it on |
|-------|--------------------|-----------|
| `django` (default) | Django, with Range support for video seeking | cPanel, and any server without the Nginx location below |
| `x-accel` | Nginx, through an `X-Accel-Redirect` header | A VPS set up as in [2.6](#26-configure-nginx) |

Any other value stops the app at startup with an `ImproperlyConfigured` error.

**On cPanel, keep `django`.** A web server that does not support
`X-Accel-Redirect` ignores the header, and every video, image and document
then arrives as an empty 200 response with no error in any log.

In `django` mode each transfer holds one Passenger worker until it ends, so
several people watching long videos at once can make the site slow. If that
happens, move to a server with Nginx and `x-accel`.

Under Gunicorn, `django` mode can also cut off long downloads: a sync worker
(the default type) is killed when one transfer runs longer than `--timeout`
(300 seconds in [2.5](#25-configure-gunicorn-service)). Use `x-accel` there.

After deploying, log in, then play and seek a known video and open a known
attachment, to confirm that the bytes arrive.

### 1.6.2 Attachment Scan Status

NDAS has no virus scanner. Every uploaded attachment is labelled "Not
Scanned" and can still be opened and downloaded, with a notice on its page.
An attachment whose status is `infected` cannot be opened through NDAS by
anyone, super admins included: its page has no links to the file, and
`/media/` answers 403 for it. It can still be replaced or deleted.

Earlier versions marked every attachment "Clean" without scanning it.
Migration `patients.0012` resets those to "Not Scanned". NDAS backup archives
made before that migration cannot be restored after it (see
[Update Procedure](#update-procedure)). Scan files on the staff computers if
you need that protection.

### 1.6.3 Existing Sites: Move Patient Files Out of `public_html`

Earlier versions of this guide and of the cPanel profiles put `MEDIA_ROOT` in
`public_html/<domain>/media/`. Do this once for each site, demo included.

**1. Check whether files are public.** Log in, open a known video or attachment
and copy its `/media/...` address. Open that address in a private browser window
where you are not logged in. The login page or a 403 is correct. If the file
opens, patient files are public: do the next steps at once, and tell the person
responsible for data protection. Move the files even if the check looks fine.

**2. Check `SECRET_KEY` before you deploy this version.** The new code does not
start with `DEBUG=False` and a sample key or the development key. In the app root,
before you pull or upload the new code, because Passenger may start a new worker
at any time (this does not print the key):

```bash
dev_key=$(grep '^SECRET_KEY=' "env files/.env.development.example" | tr -d '\r')
if grep -qiE '^[[:space:]]*SECRET_KEY[[:space:]]*=.*(change-this|change-in-production|your-secret-key|generated-secret-key|not-for-production)' .env \
   || grep -qF -- "${dev_key#SECRET_KEY=}" .env; then
  echo "REPLACE SECRET_KEY before deploying"
else
  echo "SECRET_KEY is fine"
fi
```

Also look at the environment variables on cPanel's "Setup Python App" page: a
`SECRET_KEY` there overrides `.env`. To replace the key, generate one with this
command and put it in `.env`:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

**Changing the key logs everyone out and voids open password-reset links**, so
pick a quiet time and tell the users.

**3. Stop the app** ("Setup Python App" → Stop) so that no upload is lost.
Then copy the database and archive the old media folder. The archive needs as much free
disk space as the media folder:

```bash
(
  umask 077
  mkdir -p /home/username/backups/before-media-move
  chmod 700 /home/username/backups /home/username/backups/before-media-move
  cd /home/username/backups/before-media-move
  sqlite3 /home/username/ndas/db.sqlite3 ".backup 'db.sqlite3'"
  tar -cf media.tar -C /home/username/public_html/yourdomain.com media
)
```

Check the backup before you go on. The first command must print `ok`, and the two
counts must be the same:

```bash
sqlite3 /home/username/backups/before-media-move/db.sqlite3 "PRAGMA integrity_check;"
tar -tf /home/username/backups/before-media-move/media.tar | wc -l
find /home/username/public_html/yourdomain.com/media | wc -l
```

**4. Move the files.** Both folders are normally on the same disk, so this is
immediate and needs no extra space:

```bash
mv -T /home/username/public_html/yourdomain.com/media /home/username/ndas/media
chmod 700 /home/username/ndas/media
```

If `mv` says "Directory not empty", the app root already has files in `media/`.
Merge instead, without overwriting anything:

```bash
cp -an /home/username/public_html/yourdomain.com/media/. /home/username/ndas/media/
chmod 700 /home/username/ndas/media
# Lists files that are missing or different; must print nothing about public_html
diff -rq /home/username/public_html/yourdomain.com/media /home/username/ndas/media
```

After a merge the old copy stays public until step 7, so do not stop halfway.

Do not leave a symbolic link to the new folder in `public_html`: Apache would
serve the files through it.

**5. Change `.env`:**

```env
MEDIA_ROOT=/home/username/ndas/media/
SECURE_HSTS_SECONDS=3600
SECURE_HSTS_INCLUDE_SUBDOMAINS=False
SECURE_HSTS_PRELOAD=False
```

If the site was set up from `env files/.env.production.example`, also change that
mailbox's password at the mail host and put the new one in `EMAIL_HOST_PASSWORD`.
The old password was in that file and is still in the git history.

On the demo site also set `DEBUG=False` and `LOG_LEVEL=INFO`. Then set the private
permissions from [1.5](#15-configure-file-permissions).

**6. Start the app and check again.** Logged in: play a video and open an
attachment. Logged out, in a private window: the address from step 1 must show
the login page or a 403.

**7. Remove the old folder**, only after step 6 works. After `mv` it is already
gone. After a merge, delete it, and look for other copies (old backups, zip
files) in `public_html`:

```bash
rm -rf /home/username/public_html/yourdomain.com/media
```

### 1.7 Setup SSL Certificate

1. Go to cPanel → SSL/TLS Status
2. Run AutoSSL or install Let's Encrypt certificate
3. Verify HTTPS works before enabling redirects

**Raise HSTS in steps.** `SECURE_HSTS_SECONDS` tells browsers to refuse plain
HTTP for this domain for that many seconds after each visit. Browsers remember
it, so a certificate problem locks visitors out until it runs out.

| Step | `SECURE_HSTS_SECONDS` | Move on when |
|------|-----------------------|--------------|
| 1 | `3600` (1 hour, the default) | HTTPS works on every page for a few days |
| 2 | `604800` (1 week) | A week without certificate problems |
| 3 | `31536000` (1 year) | The certificate has renewed itself at least once |

Restart the app after each change. Keep `SECURE_HSTS_INCLUDE_SUBDOMAINS=False`
unless every subdomain works over HTTPS (for `ndas.lk` that includes the demo and
mail hosts), and `SECURE_HSTS_PRELOAD=False`, because preloading is very hard to
undo. To back out, set `SECURE_HSTS_SECONDS=0`; each browser forgets the old value
on its next HTTPS visit. `check --deploy` warns about subdomains and preload
being off; that is expected.

### 1.8 Configure Cron Jobs

> **⚠ `python manage.py backup_database` does not exist in this codebase** --
> no such management command is defined anywhere in the project. A cron job
> that calls it will fail silently every run (cron does not surface errors
> unless mail is configured) and no backup is ever produced. Use a raw
> SQLite `.backup` copy instead, as below. No setting in `.env` makes a backup.

Set this up **once per app root** (`ndas-demo/` and `ndas-live/` each need
their own cron entries -- they do not share cPanel Cron Jobs automatically):

```bash
# Database backup - Daily at 2 AM (adjust the paths for this app root; each site
# has its own backup folder, see 1.5)
0 2 * * * sqlite3 /home/username/ndas-demo/db.sqlite3 ".backup '/home/username/backups/ndas-demo/db_$(date +\%Y\%m\%d).sqlite3'"

# Clean old backups - Weekly
0 3 * * 0 find /home/username/backups/ndas-demo/ -name "*.sqlite3" -mtime +30 -delete

# Clear expired sessions - Daily
0 4 * * * cd /home/username/ndas-demo && /home/username/virtualenv/www.demo.ndas.lk/3.11/bin/python manage.py clearsessions

# Delete login/activity logs older than 90 days and mark timed-out sessions inactive - Daily
30 4 * * * cd /home/username/ndas-demo && /home/username/virtualenv/www.demo.ndas.lk/3.11/bin/python manage.py purge_user_activity

# Recover stalled in-app backup/restore jobs - Every 15 minutes (see section 1.8.1 below)
*/15 * * * * cd /home/username/ndas-demo && /home/username/virtualenv/www.demo.ndas.lk/3.11/bin/python manage.py sweep_stale_jobs

# Purge generated report/export files older than REPORT_FILE_RETENTION_HOURS (default 24) - Hourly
0 * * * * cd /home/username/ndas-demo && /home/username/virtualenv/www.demo.ndas.lk/3.11/bin/python manage.py purge_report_files
```

Repeat with `ndas-live` / `www.ndas.lk` paths for the live site's own cron entries.

### 1.8.1 In-App Backup & Restore (the `backup` app)

Separately from the raw `sqlite3 .backup` cron job above, NDAS now ships a
web-UI-driven backup/restore feature (`backup/` app, added after this guide's
2026-09-05 baseline): institutional admins and superadmins can trigger an
export from the app itself, scoped to their own institution, an explicit set
of institutions, or (superadmin only) the whole system, optionally filtered
by date range. This does **not** replace the cron job above -- it's a
different tool for a different failure mode:

- The cron `.backup` job is infrastructure-level disaster recovery: it runs
  unattended, needs no running Django process, and is the only thing that
  can save you if the database itself is corrupted or the app won't boot.
- The in-app feature is self-service data export/restore for admins, and
  only works while the app is up and someone with the right role triggers
  it through the browser. `python manage.py run_backup <job_id>` and
  `run_restore <job_id>` exist, but **do not call them directly or from
  cron** -- per their own docstrings, they are invoked exclusively as a
  detached subprocess by `backup/views.py` against a `BackupJob` row that
  view already created; calling them with an arbitrary/nonexistent
  `job_id` just raises `CommandError`.
- Exports land at `<app root>/backups/<job_id>/<job_id>.zip` (inside
  `BASE_DIR`, already covered by this repo's `.gitignore`). Nothing in the
  codebase currently prunes old job directories here, so this app root's
  own disk usage should be watched over time the same way `logs/` is.
- `python manage.py sweep_stale_jobs` is the one exception to the rule
  above: unlike `run_backup`/`run_restore`, it **is** meant to run from
  cron (every 15 minutes, as set up above). `run_backup`/`run_restore`
  write their own terminal state when they finish; if that subprocess dies
  first (killed, OOM, server restart) the `BackupJob` row is left
  `pending`/`running` forever, which blocks the Story 1.2 overlap lock for
  its scope and, for a restore, leaves its `RestoreUpload` stuck `applying`.
  `sweep_stale_jobs` recovers both after 30 minutes of no progress --
  marking the job `failed`, removing its partial archive or temporary patient
  data, and returning any stuck restore upload to `confirmed` so it can be
  retried or cancelled. If the restore had already changed the data, the
  upload is closed instead, and the job's message says so.
- While a **full** restore runs, users of the hospitals it covers can read
  records but cannot save (they see "Restore in progress"). Do not run
  commands that change patient records at that time: the restore notices the
  change and stops without replacing anything.

### 1.8.2 Generated Reports (`private_reports/`)

Generated PDF reports and Excel exports contain patient data. They are written
to `<app root>/private_reports/` (`PRIVATE_REPORTS_ROOT` in `ndas/settings.py`,
covered by `.gitignore`), deliberately outside `MEDIA_ROOT`, so no URL maps to
them: they can only be fetched through the app's own download views.

- Create the folder yourself, readable only by the user the app runs as. If it
  is missing, the app creates it on first use with default permissions, which
  other accounts on a shared host may be able to read. On shared hosting (for a
  VPS, see [2.4](#24-setup-database-and-static-files)):

  ```bash
  mkdir -p /home/username/ndas/private_reports
  chmod 700 /home/username/ndas/private_reports
  ```

- Never put this folder under `MEDIA_ROOT` or `public_html`, and never add a
  web server alias for it.
- The app does not delete these files by itself. The hourly `purge_report_files`
  cron job does, for shared hosting in [1.8](#18-configure-cron-jobs) and
  for a VPS in [2.8](#28-setup-automated-backups). Without it, patient data
  stays on the disk.

**Upgrading from an older version:** earlier releases wrote these files to
`media/reports/temp/` and `media/exports/` under `MEDIA_ROOT`. The app no
longer reads or serves them, but they still hold patient data, and nothing
removes them. Delete both folders after upgrading, using this site's own
`MEDIA_ROOT` (keep `media/reports/logos/`, which is still in use):

```bash
rm -rf /home/username/ndas/media/reports/temp
rm -rf /home/username/ndas/media/exports
```

Old media backups may contain copies of them too.

### 1.8.3 Log Rotation

In production the app does not rotate `logs/django.log` and `logs/security.log`
itself, because several processes write them. Without this step they grow without
limit. Create `/home/username/logrotate-ndas.conf`, with one block per app root:

```
/home/username/ndas-demo/logs/*.log {
    daily
    missingok
    rotate 14
    compress
    delaycompress
    notifempty
    create 0600
}
```

Add a cron job. If `/usr/sbin/logrotate` does not exist, ask the host for its path:

```bash
15 0 * * * /usr/sbin/logrotate -s /home/username/logrotate-ndas.status /home/username/logrotate-ndas.conf
```

### 1.9 Caching, Sessions, and Rate Limiting Without Redis

When `REDIS_URL` is unset, `ndas/settings.py` falls back to Django's
**`LocMemCache`**, an in-memory cache private to each process. Rate-limit
counters (`RATELIMIT_USE_CACHE = 'default'`)
live only in that cache. Sessions use
`SESSION_ENGINE = 'django.contrib.sessions.backends.db'`: they are read from
the database on every request, so they survive a restart, work in every
worker, and end everywhere as soon as a user logs out or a session is
terminated. Do not switch this to `cached_db` without a shared cache: another
worker could keep running requests for a session that has already ended.

If cPanel's Passenger app for a domain ever runs more than one worker
process (common under load), `LocMemCache` is **not shared between them**:
- Rate limiting is enforced per-process instead of per-site, so the
  documented 10/min-create, 5/min-delete limits are effectively looser than
  configured.
- Report ownership keys are per-process too, so a report download can be
  refused by a worker other than the one that generated it.

If Redis is available on the hosting account, you cannot just set
`REDIS_URL` in each domain's `.env`: **`requirements.txt` has no `redis`
client**. Setting the variable alone makes requests fail with
`ModuleNotFoundError`. `pip install` the `redis` version that
`requirements-vps.txt` names, and smoke-test login and rate limiting before
relying on `REDIS_URL` in production. `django-redis` is not needed. With `REDIS_URL` set
and `DEBUG=False`, sessions are kept only in Redis
(`django.contrib.sessions.backends.cache`), so clearing Redis logs everyone
out. If Redis is not available, be aware of the per-worker `LocMemCache`
limits above.

---

## Option 2: VPS with PostgreSQL

Follow the sections in order. The app runs as `www-data`, so every
`manage.py` command below runs as `www-data` too. Run as another user, a command
cannot open the log files, or leaves files behind that the app cannot write.

### 2.1 Server Setup (Ubuntu/Debian)

Python must be 3.11 or later: Ubuntu 24.04, Debian 12, or newer. Check with
`python3 --version`.

```bash
# 1. Update system
sudo apt update && sudo apt upgrade -y

# 2. Install required packages
sudo apt install -y python3-pip python3-venv postgresql nginx redis-server ffmpeg git libmagic1 logrotate

# 3. Configure firewall
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

### 2.2 Setup PostgreSQL

```bash
sudo -u postgres createuser --pwprompt ndas_user
sudo -u postgres createdb --owner=ndas_user --encoding=UTF8 --template=template0 ndas_production

# Must ask for the password and then print "ndas_user"
psql -h localhost -U ndas_user -d ndas_production -c "SELECT current_user"
```

`ndas_user` must **own** the database. Since PostgreSQL 15,
`GRANT ALL PRIVILEGES ON DATABASE` no longer lets a user create tables, and `migrate`
stops with "permission denied for schema public". To correct an existing, empty
database: `sudo -u postgres psql -c "ALTER DATABASE ndas_production OWNER TO ndas_user"`.

### 2.3 Setup Application

```bash
# 1. Create application directory
sudo mkdir -p /opt/ndas
sudo chown $USER:$USER /opt/ndas
cd /opt/ndas

# 2. Clone repository
git clone <your-repository-url> .

# 3. Create virtual environment
python3 -m venv venv
source venv/bin/activate

# 4. Install dependencies
pip install -r requirements-vps.txt

# 5. Configure environment
python scripts/switch_env.py production-postgresql
nano .env

# 6. Let the service read .env, and nobody else
sudo chown $USER:www-data .env
chmod 640 .env
```

`switch_env.py` and `deploy.sh` set `.env` back to 600, readable only by you. Do step
6 again after either of them, or the app does not start.

**Example .env for VPS:**

```env
SECRET_KEY=your-generated-secret-key-here
DEBUG=False
ALLOWED_HOSTS=yourdomain.com,www.yourdomain.com

DB_ENGINE=django.db.backends.postgresql
DB_NAME=ndas_production
DB_USER=ndas_user
DB_PASSWORD=your-secure-password
DB_HOST=localhost
DB_PORT=5432

STATIC_ROOT=/var/www/yourdomain.com/static/
MEDIA_ROOT=/var/www/yourdomain.com/media/
MEDIA_SERVE_MODE=x-accel

REDIS_URL=redis://localhost:6379/0

EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your-email@gmail.com
EMAIL_HOST_PASSWORD=your-app-password

SECURE_SSL_REDIRECT=True
SECURE_PROXY_SSL_HEADER=True
SECURE_HSTS_SECONDS=3600
SESSION_COOKIE_SECURE=True
CSRF_COOKIE_SECURE=True

CLIENT_IP_META_KEY=HTTP_X_REAL_IP
```

`CLIENT_IP_META_KEY` names where the app reads the client IP for the audit
logs and rate limits. Gunicorn listens on a unix socket here, so `REMOTE_ADDR`
is empty and the address has to come from the `X-Real-IP` header that the
Nginx config in 2.6 sets. Without this setting every client is recorded as
`0.0.0.0` and shares one rate limit, so a few logins block everyone.

Name only a header that your proxy **overwrites** on every request
(`proxy_set_header X-Real-IP $remote_addr;`). Never use
`HTTP_X_FORWARDED_FOR`: Nginx appends to the value the client sent, so the
app ignores it when it holds a list. Leave the setting out if clients connect
to the app directly, with no proxy.

### 2.4 Setup Database and Static Files

```bash
cd /opt/ndas

# 1. Folders that the app writes to. All but static/ hold patient data.
#    backups/ and restore_uploads/ are for the in-app backup (1.8.1),
#    private_reports/ is for generated reports (1.8.2).
sudo mkdir -p /var/www/yourdomain.com/static /var/www/yourdomain.com/media
sudo mkdir -p logs private_reports backups restore_uploads
sudo chown -R www-data:www-data /var/www/yourdomain.com logs private_reports backups restore_uploads
sudo chmod 700 /var/www/yourdomain.com/media logs private_reports backups restore_uploads

# 2. Folder for the cron backups in 2.8, which run as root
sudo mkdir -p /var/backups/ndas
sudo chmod 700 /var/backups/ndas

# 3. Must not report ndas.E001 (libmagic is missing)
sudo -u www-data venv/bin/python manage.py check --deploy

# 4. Create the tables, collect the static files, make the first account
sudo -u www-data venv/bin/python manage.py migrate
sudo -u www-data venv/bin/python manage.py collectstatic --noinput
sudo -u www-data venv/bin/python manage.py createsuperuser
```

### 2.5 Configure Gunicorn Service

Create `/etc/systemd/system/ndas.service`:

```ini
[Unit]
Description=NDAS Gunicorn Daemon
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/ndas
# Creates /run/ndas for the socket: www-data may not write to /opt/ndas itself
RuntimeDirectory=ndas
Environment="PATH=/opt/ndas/venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=/opt/ndas/venv/bin/gunicorn \
          --workers 3 \
          --bind unix:/run/ndas/ndas.sock \
          --timeout 300 \
          --max-requests 1000 \
          --max-requests-jitter 50 \
          --no-control-socket \
          ndas.wsgi:application

[Install]
WantedBy=multi-user.target
```

Start and enable service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ndas
sudo systemctl status ndas

# Must print an HTTP status line (301 to https is correct here)
sudo curl -sI --unix-socket /run/ndas/ndas.sock -H "Host: yourdomain.com" http://localhost/ | head -1
```

### 2.6 Configure Nginx

Set `MEDIA_SERVE_MODE=x-accel` in `.env` so that Nginx, not a Gunicorn worker,
streams uploaded files through the `/x-accel-media/` location below (see
[1.6.1](#161-media-file-delivery-media_serve_mode)). The default is `django`,
which can cut off downloads that run longer than Gunicorn's `--timeout`.

Create `/etc/nginx/sites-available/ndas`:

```nginx
upstream ndas_app {
    server unix:/run/ndas/ndas.sock fail_timeout=0;
}

server {
    listen 80;
    server_name yourdomain.com www.yourdomain.com;

    client_max_body_size 2G;
    client_body_timeout 300s;

    location /static/ {
        alias /var/www/yourdomain.com/static/;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }

    # /media/ holds patient videos, clinical attachments, and profile
    # pictures. It MUST proxy to Django rather than being aliased straight
    # to disk — institution.views.protected_media_view is what enforces
    # that a clinician can only reach files belonging to their own
    # institution. Aliasing this path serves every patient's files to
    # anyone who can guess a URL, with no login and no isolation.
    location /media/ {
        proxy_pass http://ndas_app;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # Unreachable directly (no external request can specify this prefix) —
    # only reachable via the X-Accel-Redirect header that
    # protected_media_view sets after it has authorized the request above.
    # This is what lets Nginx stream the actual bytes (including Range
    # requests for video seeking) once Django has approved access.
    location /x-accel-media/ {
        internal;
        alias /var/www/yourdomain.com/media/;
        # Nginx drops most of Django's headers here, so copy these two back.
        add_header X-Frame-Options $upstream_http_x_frame_options always;
        add_header X-Content-Type-Options $upstream_http_x_content_type_options always;
    }

    location / {
        proxy_pass http://ndas_app;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 300s;
        proxy_read_timeout 300s;
    }
}
```

Enable site:

```bash
sudo ln -s /etc/nginx/sites-available/ndas /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```

### 2.7 Setup SSL with Let's Encrypt

```bash
# Install Certbot
sudo apt install certbot python3-certbot-nginx

# Obtain certificate
sudo certbot --nginx -d yourdomain.com -d www.yourdomain.com

# Verify auto-renewal
sudo certbot renew --dry-run
```

Then raise `SECURE_HSTS_SECONDS` in steps, as in [1.7](#17-setup-ssl-certificate).

### 2.8 Setup Automated Backups

Backups run as root, because only root may write to `/var/backups/ndas`. `pg_dump`
runs as `postgres`, which needs no password. Add to root's crontab
(`sudo crontab -e`):

```bash
# Database backup - Daily at 2 AM
0 2 * * * cd / && runuser -u postgres -- pg_dump ndas_production > /var/backups/ndas/db_$(date +\%Y\%m\%d).sql

# Media backup - Weekly on Sunday at 3 AM
0 3 * * 0 tar -czf /var/backups/ndas/media_$(date +\%Y\%m\%d).tar.gz /var/www/yourdomain.com/media/

# Clean old backups - Keep 30 days
0 4 * * * find /var/backups/ndas/ -name "db_*.sql" -mtime +30 -delete
0 4 * * * find /var/backups/ndas/ -name "media_*.tar.gz" -mtime +30 -delete
```

The next day, check that a database file is there and is not empty.

The app's own jobs run as `www-data`. Add them to its crontab
(`sudo crontab -u www-data -e`):

```bash
# Clear expired sessions - Daily at 5 AM
0 5 * * * cd /opt/ndas && /opt/ndas/venv/bin/python manage.py clearsessions

# Delete login/activity logs older than 90 days and mark timed-out sessions inactive - Daily
30 5 * * * cd /opt/ndas && /opt/ndas/venv/bin/python manage.py purge_user_activity

# Recover stalled in-app backup/restore jobs - Every 15 minutes (see 1.8.1)
*/15 * * * * cd /opt/ndas && /opt/ndas/venv/bin/python manage.py sweep_stale_jobs

# Delete generated reports and exports (patient data) older than REPORT_FILE_RETENTION_HOURS (default 24) - Hourly
0 * * * * cd /opt/ndas && /opt/ndas/venv/bin/python manage.py purge_report_files
```

---

## Post-Deployment

### Security Checklist

```bash
# On a VPS, run each manage.py command as the service user (2.4), for example:
#   sudo -u www-data venv/bin/python manage.py check --deploy

# Run Django deployment check
python manage.py check --deploy

# Verify settings
python manage.py diffsettings

# Test email configuration
python manage.py shell
>>> from django.core.mail import send_mail
>>> send_mail('Test', 'Test message', 'from@example.com', ['to@example.com'])

# Check SSL rating (after SSL setup)
# Visit: https://www.ssllabs.com/ssltest/analyze.html?d=yourdomain.com
```

### Performance Optimization

1. **Enable Redis caching** (if available)
2. **Configure CDN** for static files (optional)
3. **Setup log rotation**:

```bash
# /etc/logrotate.d/ndas
/opt/ndas/logs/*.log {
    daily
    missingok
    rotate 14
    compress
    delaycompress
    notifempty
    create 0640 www-data www-data
    su www-data www-data
}
```

   The app never rotates its logs in production, and it opens the new file by
   itself, so no reload is needed.

### Monitoring

```bash
# Monitor Gunicorn (VPS)
sudo journalctl -u ndas -f

# Monitor Nginx access logs
sudo tail -f /var/log/nginx/access.log

# Monitor application logs
sudo tail -f /opt/ndas/logs/django.log

# Check system resources
htop
```

---

## Troubleshooting

### Common Issues

**500 Internal Server Error**
```bash
# Check logs
tail -f logs/django.log
sudo journalctl -u ndas -n 50

# Check permissions
ls -la /opt/ndas
ls -la /var/www/yourdomain.com

# Restart service
sudo systemctl restart ndas
```

On cPanel Passenger hosting specifically, a 500 with nothing in
`logs/django.log` usually means the WSGI layer never reached Django at all.
Check, in order:
1. `passenger_wsgi.py` exists in this app root (see [1.6](#16-create-passenger-wsgi)) and matches `passenger_wsgi.py.example` verbatim -- it should contain nothing but `sys.path.insert(...)` and `from ndas.wsgi import application`. If it contains an `os.execl()`/`INTERP` re-exec, that's the 2026-09-06 incident recurring: delete it and re-copy from `passenger_wsgi.py.example` (or re-run `switch_env.py <mode>` in this app root).
2. Check the domain's dedicated Passenger log (the path in cPanel's "Setup Python App" → "Passenger log file" field, e.g. `~/logs/passenger-demo.log` -- separate from `django.log` and from the account's general Apache error log). If every spawn attempt logs a lone `tput: No value for $TERM and no -T specified` line and nothing else (no traceback), that confirms the WSGI script is dying before Python code runs -- see point 1.
3. `.env` exists in this app root and was switched to the right profile (`python scripts/switch_env.py production-demo` or `production-live`) -- settings.py has no fallback for a missing `SECRET_KEY`, and with `DEBUG=False` it refuses a sample or development key (`ImproperlyConfigured: SECRET_KEY is a placeholder...`): generate a new one.
4. `ALLOWED_HOSTS` in `.env` exactly matches the domain being requested (`demo.ndas.lk` vs `ndas.lk` -- a mismatch here is a 400, not always a 500, but check it anyway).
5. cPanel's "Setup Python App" page for this domain shows the app as running, its "Application root" matches where `passenger_wsgi.py` actually lives, and its "Python version" is 3.11+ (`requirements.txt` does not install on 3.10; don't try to install Django 6.0 here -- it needs Python >=3.12, which this host doesn't offer).

**Static files not loading**

A super admin who is sent back and forth between `/institution/` and
`/manager/patient/` ("too many redirects") right after signing in has the same
problem: `logs/django.log` then says "Missing staticfiles manifest entry". Run
`collectstatic`.

If this is a fresh app root, first confirm the project's top-level `static/`
source folder (which holds files not owned by any single Django app --
`static/css/login.css`, `static/js/login.js`, etc.) actually made it onto
the server: `ls static/` in the app root. A `staticfiles.W004` warning from
`collectstatic` about `STATICFILES_DIRS` pointing at a directory that
doesn't exist means this folder is simply missing (e.g. never pulled/
uploaded) -- `collectstatic` silently skips it rather than failing, so
every *app's own* static files (found via `AppDirectoriesFinder`) still
copy fine and only these project-level files 404. Fix: get `static/` onto
the server (`git pull`, or upload it) and re-run `collectstatic`.

If the app root is NOT fresh -- pages render (no 500s) but look unstyled and
buttons wired up via a static JS file (e.g. the navbar logout button, which
depends on `js/logout-modal.js`) silently do nothing -- `collectstatic` most
likely just was never (re-)run after the last deploy or `.env` switch, or it
ran against the wrong `STATIC_ROOT`. `{% static %}` resolves URLs from the
`staticfiles.json` manifest independently of whether the referenced file
physically exists at that URL, so a stale/wrong `STATIC_ROOT` produces no
template error -- only 404s in the browser's network tab for `/static/...`.
On cPanel (demo.ndas.lk / ndas.lk), `STATIC_ROOT` must point at THIS domain's
own `public_html/<domain>/static/` (see `env files/.env.production.*.example`)
-- confirm it wasn't left at the script default (`BASE_DIR/staticfiles`,
outside `public_html`, which Apache never serves) before re-running
`collectstatic`. `python scripts/switch_env.py production-demo` /
`production-live` now prints a reminder for this after every switch.
```bash
# Recollect static files
python manage.py collectstatic --clear --noinput

# Check Nginx configuration
sudo nginx -t

# Verify paths in .env
echo $STATIC_ROOT
```

**Database connection errors**
```bash
# Test PostgreSQL connection
psql -U ndas_user -d ndas_production -h localhost

# Check PostgreSQL status
sudo systemctl status postgresql

# Review database settings in .env
```

**Email not sending**
```bash
# Test SMTP connection
telnet mail.yourdomain.com 587

# Check credentials in .env
# Review email logs
tail -f logs/django.log | grep email
```

---

## Maintenance

### Regular Tasks

**Daily:**
- Monitor logs for errors
- Check disk space
- Verify backups completed

**Weekly:**
- Review security logs
- Update dependencies (test environment first)
- Clean temporary files

**Monthly:**
- Test backup restoration
- Review user access
- Update SSL certificates (auto with Let's Encrypt)
- Security audit

### Update Procedure

These are the steps for a VPS. On a server that was set up with an older version of
this guide, first create the folders and set the owners as in
[2.4](#24-setup-database-and-static-files), step 1, and give the service read access to
`.env` as in [2.3](#23-setup-application), step 6. An old socket in `/opt/ndas` can stay
if the service works.

```bash
# 1. Backup everything. The last command must list a file that is not empty.
sudo systemctl stop ndas
sudo sh -c 'cd / && umask 077 && runuser -u postgres -- pg_dump ndas_production > /var/backups/ndas/pre_update.sql'
sudo ls -l /var/backups/ndas/pre_update.sql

# 2. Pull latest code
cd /opt/ndas
git pull origin main
#    Then check SECRET_KEY in .env (1.6.3, step 2): the app does not start with a
#    sample or development key. Changing it logs everyone out and voids open
#    password-reset links. On cPanel also check where the media files are (1.6.3).

# 3. Update dependencies
source venv/bin/activate
pip install -r requirements-vps.txt

# 4. Run migrations. NDAS backup archives (section 1.8.1) made before a migration
#    cannot be restored through NDAS after it; step 10 replaces them.
sudo -u www-data venv/bin/python manage.py migrate

# 5. Collect static files
sudo -u www-data venv/bin/python manage.py collectstatic --noinput

# 6. Make sure the private folders exist (see 2.4)
sudo mkdir -p private_reports backups restore_uploads
sudo chown www-data:www-data private_reports backups restore_uploads
sudo chmod 700 private_reports backups restore_uploads

# 7. Once only, on a server with the Nginx /x-accel-media/ location (2.6): add
#    MEDIA_SERVE_MODE=x-accel to .env. Without it Django sends the files itself:
#    each transfer holds a Gunicorn worker, and one that runs longer than
#    --timeout is cut off.
#    If that location is already there, check that it has the two add_header
#    lines from 2.6; without them files arrive without X-Frame-Options. Then run
#    sudo nginx -t && sudo systemctl reload nginx

# 8. Restart service
sudo systemctl start ndas
sudo systemctl status ndas

# 9. Verify deployment
sudo -u www-data venv/bin/python manage.py check --deploy

# 10. If step 4 applied any migration: take a new NDAS backup in the app (1.8.1)

# 11. Once only, when upgrading from a version that kept generated reports under
#     MEDIA_ROOT: delete the old patient files (see 1.8.2)
```

### Backup with deploy.sh

`./deploy.sh backup` saves the database and the media folder that `.env` names
(SQLite or PostgreSQL, `MEDIA_ROOT` anywhere) in `backups/` of the app root:
`db_<time>.sqlite3` or `db_<time>.sql`, and `media_<time>.tar.gz`. PostgreSQL needs
`pg_dump`. `./deploy.sh update` makes the same backup before it migrates.

`deploy.sh` is for a server where one account owns the code, the data and the
running app, as on cPanel. On a VPS where the app runs as `www-data`, use the
[Update Procedure](#update-procedure) and the cron jobs in
[2.8](#28-setup-automated-backups) instead.

If any part fails, the script says "Backup failed" and stops, and `update` does not
migrate. The archive needs about as much free disk space as the media folder, and
old backups are not deleted by themselves.

### Restore a deploy.sh backup

There is no restore command. Stop the app, then:

```bash
cd /path/to/app-root

# SQLite: keep the current files, then put the copy in place
mkdir -p backups/before-restore
mv db.sqlite3* backups/before-restore/
cp backups/db_<time>.sqlite3 db.sqlite3 && chmod 600 db.sqlite3

# PostgreSQL: load the dump into a new, empty database, then set DB_NAME in .env to it
sudo -u postgres createdb -O ndas_user ndas_restored
psql -h localhost -U ndas_user -v ON_ERROR_STOP=1 -d ndas_restored -f backups/db_<time>.sql

# Media: unpack next to the current folder, then exchange the two
mkdir backups/media-restore
tar -xzf backups/media_<time>.tar.gz -C backups/media-restore
mv /path/to/MEDIA_ROOT /path/to/MEDIA_ROOT.old
mv backups/media-restore/media /path/to/MEDIA_ROOT
```

On a VPS, give the restored files back to the service user (2.4). Run the code
version that made the backup, or run `python manage.py migrate`. Then start the
app and check a few patients before you delete the old files.

### Emergency Rollback

```bash
# 1. Stop service
sudo systemctl stop ndas

# 2. Restore code
git checkout <previous-commit-hash>

# 3. Restore the database, only if the update ran migrations: load the backup into
#    a new, empty database, then set DB_NAME=ndas_rollback in .env
sudo -u postgres createdb --owner=ndas_user --encoding=UTF8 --template=template0 ndas_rollback
sudo cat /var/backups/ndas/pre_update.sql | sudo -u postgres psql -v ON_ERROR_STOP=1 -d ndas_rollback

# 4. Restart service
sudo systemctl start ndas
```

---

## Additional Resources

- **Django Deployment Checklist**: https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/ (updated from the 4.2 link -- `requirements.txt` pins `Django~=5.2.0`)
- **Security Best Practices**: Review CLAUDE.md in project root
- **Monitoring Tools**: Consider Sentry, New Relic, or Datadog
- **Support**: Check project documentation or contact system administrator

---

**Last Updated**: 2026-12-29
**Version**: 1.4
**Rasika Kulasinghe**
