from pathlib import Path
import hashlib
import os
import sys
from django.contrib.messages import constants as messages
from django.core.exceptions import ImproperlyConfigured
from decouple import config, Csv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = config('SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = config('DEBUG', default=False, cast=bool)

# Keys printed in this repository are public, so production refuses them. The
# markers catch every template and guide sample; the development key has none of
# them, so it is matched by its SHA-256 digest to keep the key itself out of here.
_PLACEHOLDER_KEY_MARKERS = (
    'change-this',
    'change-in-production',
    'your-secret-key',
    'generated-secret-key',
    'not-for-production',
)
_DEVELOPMENT_KEY_SHA256 = 'e4b8bfed01617879813290fa1ce68d5a927cf42ffa3397738ae2efc98d5578df'
if not DEBUG and (
    any(marker in SECRET_KEY.lower() for marker in _PLACEHOLDER_KEY_MARKERS)
    or hashlib.sha256(SECRET_KEY.strip().encode()).hexdigest() == _DEVELOPMENT_KEY_SHA256
):
    # Never put the value in this message: it ends up in server logs.
    raise ImproperlyConfigured(
        'SECRET_KEY is a placeholder or the public development key, which is not '
        'allowed when DEBUG=False. Generate a new one and set it in .env: '
        'python -c "from django.core.management.utils import get_random_secret_key; '
        'print(get_random_secret_key())"'
    )

ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost,127.0.0.1', cast=Csv())

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django_cleanup.apps.CleanupConfig',
    'csp',  # Content Security Policy
    'django_user_agents',
    'ndas',  # Core NDAS app (for template tags)
    'institution.apps.InstitutionConfig',
    'backup.apps.BackupConfig',
    'referral.apps.ReferralConfig',
    'users.apps.UsersConfig',
    'patients.apps.PatientsConfig',
    'video.apps.VideoConfig',
    'reports.apps.ReportsConfig',
    'problemlist.apps.ProblemlistConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'csp.middleware.CSPMiddleware',
    'ndas.custom_codes.security_middleware.AdditionalSecurityHeadersMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'users.middleware.UserActivityMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'django_user_agents.middleware.UserAgentMiddleware',
    'users.middleware.SubscriptionCheckMiddleware',
    'institution.middleware.InstitutionContextMiddleware',
    # Needs request.institution: refuses clinical writes during a full restore.
    'backup.middleware.RestoreWriteGuardMiddleware',
    # Last on purpose: turns django_ratelimit's Ratelimited into the 429 page
    # (RATELIMIT_VIEW) without changing the order of the security stack above.
    'django_ratelimit.middleware.RatelimitMiddleware',
]

ROOT_URLCONF = 'ndas.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates', BASE_DIR / 'static/templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'institution.context_processors.institution_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'ndas.wsgi.application'

# Database - PostgreSQL for Production, SQLite for Development
DB_ENGINE = config('DB_ENGINE', default=None)
if DB_ENGINE:
    DATABASES = {
        'default': {
            'ENGINE': DB_ENGINE,
            'NAME': config('DB_NAME'),
            'USER': config('DB_USER'),
            'PASSWORD': config('DB_PASSWORD'),
            'HOST': config('DB_HOST', default='localhost'),
            'PORT': config('DB_PORT', default=5432, cast=int),
            'OPTIONS': {
                'connect_timeout': 60,
                # FIX 2.3: Changed from 'serializable' to 'read committed' for better performance
                # 'serializable' can cause deadlocks and is too strict for most web applications
                # 'read committed' provides sufficient isolation without performance penalty
                'options': '-c default_transaction_isolation="read committed"'
            },
        }
    }
else:
    # Fallback to SQLite for development
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
            'OPTIONS': {
                'timeout': 120,
            },
            # Force a real file-based test DB instead of Django's default
            # in-memory shared-cache sqlite ('file::memory:?cache=shared').
            # Shared-cache mode raises SQLITE_LOCKED (not SQLITE_BUSY) on
            # concurrent writers from separate threads/connections, and the
            # 'timeout' OPTIONS above (busy_timeout) only retries SQLITE_BUSY
            # -- so real-thread concurrency tests (e.g. backup's atomic
            # trigger-lock test) fail immediately regardless of timeout.
            'TEST': {
                'NAME': BASE_DIR / 'test_db.sqlite3',
            },
        }
    }

# Database connection pooling for production
if not DEBUG:
    DATABASES['default']['CONN_MAX_AGE'] = 300

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
        'OPTIONS': {'max_similarity': 0.7}
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 12}
    },
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = config('LANGUAGE_CODE', default='en-us')
TIME_ZONE = config('TIME_ZONE', default='Asia/Colombo')
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
# Git Bash on Windows may convert /media/ paths to absolute paths (e.g., C:/Program Files/Git/media/)
# Ensure we always use relative URLs for STATIC_URL and MEDIA_URL
_static_url = config('STATIC_URL', default='/static/')
_media_url = config('MEDIA_URL', default='/media/')

# Sanitize URLs to prevent Git Bash path mangling
# If the URL contains a colon (indicating an absolute path), use default
STATIC_URL = '/static/' if ':' in _static_url else _static_url
MEDIA_URL = '/media/' if ':' in _media_url else _media_url

# Use environment paths if provided, otherwise use defaults
STATIC_ROOT_ENV = config('STATIC_ROOT', default=None)
if STATIC_ROOT_ENV:
    STATIC_ROOT = STATIC_ROOT_ENV
else:
    STATIC_ROOT = BASE_DIR / 'staticfiles'  # Changed from 'static' to 'staticfiles'

MEDIA_ROOT_ENV = config('MEDIA_ROOT', default=None)
# Only use environment MEDIA_ROOT if it's a valid path and doesn't contain Git Bash artifacts
if MEDIA_ROOT_ENV and MEDIA_ROOT_ENV.strip() and 'Program Files/Git' not in MEDIA_ROOT_ENV:
    MEDIA_ROOT = MEDIA_ROOT_ENV
else:
    MEDIA_ROOT = BASE_DIR / 'media'

# Who sends the bytes of an authorized /media/ file (institution.views.protected_media_view):
# 'django'  - Django streams the file itself. Works on any web server.
# 'x-accel' - Django sends an X-Accel-Redirect header and Nginx streams the file. Only for
#             servers with the internal /x-accel-media/ location (DEPLOYMENT.md 2.6);
#             anywhere else every file arrives empty.
MEDIA_SERVE_MODE = config('MEDIA_SERVE_MODE', default='django').strip().lower()
if MEDIA_SERVE_MODE not in ('django', 'x-accel'):
    raise ImproperlyConfigured(
        f"MEDIA_SERVE_MODE must be 'django' or 'x-accel', not {MEDIA_SERVE_MODE!r}."
    )

# Generated reports and exports hold patient data, so they live outside
# MEDIA_ROOT, where no URL maps to them. Only the download views, which check
# who may have the file, can reach them. Use reports.utils.storage.get_reports_dir().
PRIVATE_REPORTS_ROOT = BASE_DIR / 'private_reports'

# Generated report files older than this are deleted by `manage.py purge_report_files`.
REPORT_FILE_RETENTION_HOURS = 24

# Directory where Django looks for static files during development
STATICFILES_DIRS = [BASE_DIR / 'static']

# WhiteNoise configuration for serving static files
# CompressedManifestStaticFilesStorage requires staticfiles.json (built by
# collectstatic) to resolve {% static %} tags. In DEBUG, fall back to plain
# storage so styles load without needing collectstatic run first.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        if not DEBUG
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}

# ─── Phase 2: Multi-Institution ─────────────────────────────────────────────
MULTI_INSTITUTION_ENABLED = config('MULTI_INSTITUTION_ENABLED', default=True, cast=bool)
DEFAULT_INSTITUTION_NAME = config('DEFAULT_INSTITUTION_NAME', default='Default Institution')
DEFAULT_INSTITUTION_SLUG = config('DEFAULT_INSTITUTION_SLUG', default='default')

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
AUTH_USER_MODEL = "users.CustomUser"

# Email Configuration - Environment-based
if DEBUG:
    # Development: Console backend for testing
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    # Production: SMTP backend
    EMAIL_BACKEND = config('EMAIL_BACKEND', default="django.core.mail.backends.smtp.EmailBackend")
    EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
    EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
    EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
    EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)
    EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
    EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
    EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)

DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='noreply@ndas-system.com')
EMAIL_VERIFICATION_REQUIRED = config('EMAIL_VERIFICATION_REQUIRED', default=True, cast=bool)
EMAIL_VERIFICATION_TOKEN_EXPIRY_HOURS = config('EMAIL_VERIFICATION_TOKEN_EXPIRY_HOURS', default=24, cast=int)

MESSAGE_TAGS = {
    messages.DEBUG: 'alert-secondary',
    messages.INFO: 'alert-info',
    messages.SUCCESS: 'alert-success',
    messages.WARNING: 'alert-warning',
    messages.ERROR: 'alert-danger',
}

# Admin site customization
ADMIN_SITE_HEADER = "Neurodevelopmental Assessment System"
ADMIN_SITE_TITLE = "NDAs"
ADMIN_INDEX_TITLE = "Welcome to NDAs"

# Logging configuration
# LOG_LEVEL is independent of DEBUG so a public site (e.g. demo.ndas.lk) can run
# DEBUG=False (no stack traces/source shown to visitors) while still writing
# verbose DEBUG-level detail to logs/django.log for troubleshooting.
# It applies to Django and to the apps below; other packages log from WARNING up.
LOG_LEVEL = config('LOG_LEVEL', default='DEBUG' if DEBUG else 'INFO').upper()

# In production several processes (web workers, detached manage.py commands) write
# the same files, so none of them may rotate: logrotate does it (DEPLOYMENT.md),
# and WatchedFileHandler then opens the new file. Development has one process.
_LOG_FILE_OPTIONS = {
    'class': 'logging.handlers.RotatingFileHandler',
    'maxBytes': 1024*1024*15,  # 15MB
    'backupCount': 10,
} if DEBUG else {
    'class': 'logging.handlers.WatchedFileHandler',
}

# `runserver`'s autoreloader (StatReloader) re-execs manage.py in a child process
# (env RUN_MAIN='true') and keeps the original process alive as a file-watcher that
# just waits on the child. That watcher process runs this settings module too, so
# without this guard it would open its own handles on logs/django.log and
# logs/security.log at the same time as the child's. Windows can't rename a file
# another process still has open, so the first RotatingFileHandler rollover in
# either process raises PermissionError: [WinError 32] during os.rename. The
# watcher never logs anything of its own, so just keep it off the file handlers;
# the respawned child (RUN_MAIN=true), `--noreload`, and every non-runserver /
# production process get them as normal.
_IS_RUNSERVER_RELOADER_WATCHER = (
    len(sys.argv) > 1
    and sys.argv[1] == 'runserver'
    and os.environ.get('RUN_MAIN') != 'true'
    and '--noreload' not in sys.argv
)

# Shared by every django.security.* logger below so they can't silently
# drift apart if only one is edited later.
_SECURITY_LOG_HANDLERS = ['console'] if _IS_RUNSERVER_RELOADER_WATCHER else (
    ['security_file', 'console'] if DEBUG else ['security_file']
)

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {message}',
            'style': '{',
        },
    },
    'handlers': {
        **({} if _IS_RUNSERVER_RELOADER_WATCHER else {
            'file': {
                'level': LOG_LEVEL,
                **_LOG_FILE_OPTIONS,
                'filename': BASE_DIR / 'logs' / 'django.log',
                'formatter': 'verbose',
            },
            'security_file': {
                'level': 'INFO',
                **_LOG_FILE_OPTIONS,
                'filename': BASE_DIR / 'logs' / 'security.log',
                'formatter': 'verbose',
            },
        }),
        'console': {
            'level': LOG_LEVEL,
            'class': 'logging.StreamHandler',
            'formatter': 'simple'
        },
    },
    # Application loggers (users, patients, referral, ...) propagate to root;
    # without it their warnings reached stderr only, never the log files.
    'root': {
        'handlers': ['console'] if _IS_RUNSERVER_RELOADER_WATCHER else (
            ['file', 'console'] if DEBUG else ['file']
        ),
        'level': 'WARNING',
    },
    'loggers': {
        'django': {
            'handlers': ['console'] if _IS_RUNSERVER_RELOADER_WATCHER else (
                ['file', 'console'] if DEBUG else ['file']
            ),
            'level': LOG_LEVEL,
            # Root has the same handlers: propagating writes every line twice.
            'propagate': False,
        },
        # Only a level: the lines propagate to the handlers of root, whose own
        # WARNING level does not filter them.
        **{app: {'level': LOG_LEVEL} for app in (
            'backup', 'institution', 'ndas', 'patients', 'problemlist',
            'referral', 'reports', 'users', 'video',
        )},
        # django.security.restore / django.security.backup (see backup/views.py,
        # backup/restore_validation.py) are deliberately left unconfigured here:
        # with no handlers of their own, they propagate to this parent logger's
        # handlers unchanged. Do NOT add an explicit entry for either with its
        # own 'handlers' list -- that would attach security_file twice and
        # double-write every line.
        'django.security': {
            'handlers': _SECURITY_LOG_HANDLERS,
            'level': 'INFO',
            'propagate': False,
        },
        # Independent of LOG_LEVEL: at DEBUG, autoreload's StatReloader logs one
        # line per watched file ("File ... first seen with mtime") on every
        # startup/reload. It watches every directory holding an imported module
        # -- which includes the whole venv/site-packages and the stdlib -- so at
        # DEBUG this floods the console with tens of thousands of lines and makes
        # `runserver` appear to hang for minutes before it ever prints "Starting
        # development server".
        'django.utils.autoreload': {
            'handlers': ['console'] if _IS_RUNSERVER_RELOADER_WATCHER else (
                ['file', 'console'] if DEBUG else ['file']
            ),
            'level': 'WARNING',
            'propagate': False,
        },
        'users.middleware': {
            'handlers': _SECURITY_LOG_HANDLERS,
            'level': 'INFO',
            'propagate': False,
        },
    },
}

# Security Headers Configuration
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_HSTS_INCLUDE_SUBDOMAINS = config('SECURE_HSTS_INCLUDE_SUBDOMAINS', default=False, cast=bool)
SECURE_HSTS_PRELOAD = config('SECURE_HSTS_PRELOAD', default=False, cast=bool)
SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=not DEBUG, cast=bool)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') if config('SECURE_PROXY_SSL_HEADER', default=False, cast=bool) else None
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'

# Content Security Policy (CSP)
# Only include nonces for scripts - inline styles are less risky and templates use many inline styles
# When nonces are present for styles, 'unsafe-inline' is ignored and all inline styles get blocked
CSP_INCLUDE_NONCE_IN = ['script-src']
CSP_EXCLUDE_URL_PREFIXES = ('/admin/',)

# All frontend vendor libraries (Bootstrap, AdminLTE, Font Awesome, jQuery,
# Select2, Chart.js, Video.js, htmx, Source Sans Pro, Poppins) are self-hosted
# under static/vendor/ - no external CDN is required to render the app.
if DEBUG:
    SECURE_HSTS_SECONDS = 0
    CSP_DEFAULT_SRC = ("'self'",)
    CSP_SCRIPT_SRC = ("'self'",)
    CSP_STYLE_SRC = ("'self'", "'unsafe-inline'")
    CSP_IMG_SRC = ("'self'", "data:", "blob:", "https:")
    CSP_FONT_SRC = ("'self'", "data:")
    CSP_CONNECT_SRC = ("'self'",)
    CSP_FRAME_SRC = ("'none'",)
    CSP_OBJECT_SRC = ("'none'",)
    CSP_BASE_URI = ("'self'",)
    CSP_FORM_ACTION = ("'self'",)
else:
    # Browsers remember this for the whole period, so start small and raise it
    # once HTTPS is proven (DEPLOYMENT.md 1.7).
    SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=3600, cast=int)
    # Production CSP - Strict policy with nonce-based inline scripts
    # 'unsafe-inline' allowed for styles (templates and libraries use inline styles)
    # No 'unsafe-inline' or 'unsafe-eval' for scripts for XSS protection
    CSP_DEFAULT_SRC = ("'self'",)
    CSP_SCRIPT_SRC = ("'self'",)
    CSP_STYLE_SRC = ("'self'", "'unsafe-inline'")
    CSP_IMG_SRC = ("'self'", "data:", "blob:", "https:")
    CSP_FONT_SRC = ("'self'", "data:")
    CSP_CONNECT_SRC = ("'self'",)
    CSP_FRAME_SRC = ("'none'",)
    CSP_OBJECT_SRC = ("'none'",)
    CSP_BASE_URI = ("'self'",)
    CSP_FORM_ACTION = ("'self'",)

# Cookie Security
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = config('SESSION_COOKIE_SECURE', default=not DEBUG, cast=bool)
CSRF_COOKIE_SECURE = config('CSRF_COOKIE_SECURE', default=not DEBUG, cast=bool)
SESSION_COOKIE_AGE = config('SESSION_COOKIE_AGE', default=3600, cast=int)  # 1 hour default
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_SAVE_EVERY_REQUEST = True

# FIX 3.1: Comprehensive File Upload Configuration
# Video Upload and Processing Settings
VIDEO_MAX_FILE_SIZE = 2 * 1024 * 1024 * 1024  # 2GB
VIDEO_ALLOWED_FORMATS = ['mp4', 'mov', 'avi', 'mkv', 'webm']

# File Upload Size Limits (centralized for consistency)
FILE_UPLOAD_LIMITS = {
    'VIDEO_MAX_SIZE': 2 * 1024 * 1024 * 1024,  # 2GB for videos
    'IMAGE_MAX_SIZE': 10 * 1024 * 1024,  # 10MB for images
    'DOCUMENT_MAX_SIZE': 100 * 1024 * 1024,  # 100MB for documents
    'ATTACHMENT_MAX_SIZE': 100 * 1024 * 1024,  # 100MB for general attachments
    'PROFILE_PICTURE_MAX_SIZE': 5 * 1024 * 1024,  # 5MB for profile pictures
    # Story 2.1: restore archives are whole-institution/system backups, so the
    # ceiling is far above the per-file limits above. Overridable from .env.
    'RESTORE_ARCHIVE_MAX_SIZE': config('RESTORE_ARCHIVE_MAX_SIZE', default=50 * 1024 ** 3, cast=int),
}

# Allowed File Extensions by Type
ALLOWED_FILE_EXTENSIONS = {
    'IMAGE': ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp'],
    'VIDEO': ['.mp4', '.mov', '.avi', '.mkv', '.webm'],
    'PDF': ['.pdf'],
    'DOCUMENT': ['.doc', '.docx', '.txt', '.rtf', '.odt'],
}

# File Upload Security
DATA_UPLOAD_MAX_MEMORY_SIZE = 100 * 1024 * 1024  # 100MB (non-file form data)
# Uploads above this spool to a temp file instead of being held in RAM.
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5MB
DATA_UPLOAD_MAX_NUMBER_FIELDS = 1000

# Media file organization
MEDIA_SUBDIRECTORIES = {
    'videos': 'videos/',
    'attachments': 'attachments/',
    'profile_pictures': 'profile_pictures/',
}

# Cache Configuration
REDIS_URL = config('REDIS_URL', default=None)
if REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
            'TIMEOUT': 300,
            # Django's built-in Redis backend: it passes OPTIONS to the
            # connection pool, so only redis-py pool kwargs are valid here.
            'OPTIONS': {
                'max_connections': 50,
            }
        }
    }
else:
    # Use local memory cache for development
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'unique-snowflake',
            'TIMEOUT': 300,
            'OPTIONS': {
                'MAX_ENTRIES': 1000,
            }
        }
    }

# Session Configuration
if not REDIS_URL:
    # No shared cache: each worker's LocMemCache would keep its own copy of a
    # session and still honour it after another worker deleted it (logout,
    # "terminate session"). Read sessions from the database only.
    SESSION_ENGINE = 'django.contrib.sessions.backends.db'
elif DEBUG:
    # Development with Redis: sessions persist even if the cache is cleared
    SESSION_ENGINE = 'django.contrib.sessions.backends.cached_db'
else:
    # Shared Redis cache: safe to keep sessions in the cache alone
    SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
SESSION_CACHE_ALIAS = 'default'

# Rate Limiting and Brute Force Protection
RATELIMIT_USE_CACHE = 'default'
RATELIMIT_ENABLE = config('RATELIMIT_ENABLE', default=True, cast=bool)
RATELIMIT_VIEW = 'ndas.views.handler_rate_limited'

# Client IP used for audit rows and rate-limit keys (see get_ip_address).
# Name only a header your proxy overwrites (e.g. HTTP_X_REAL_IP): any other
# header can be set by the client, who could then choose their own IP.
CLIENT_IP_META_KEY = config('CLIENT_IP_META_KEY', default='REMOTE_ADDR')
RATELIMIT_IP_META_KEY = 'ndas.custom_codes.custom_methods.get_ip_address'

# Performance Optimizations
USE_ETAGS = True
USE_L10N = True

# File Upload Optimization
FILE_UPLOAD_HANDLERS = [
    'django.core.files.uploadhandler.MemoryFileUploadHandler',
    'django.core.files.uploadhandler.TemporaryFileUploadHandler',
]

# Static Files Compression
# STATICFILES_STORAGE is deprecated in Django 4.2+, using STORAGES instead
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = DEBUG

# Additional Security Settings
SILENCED_SYSTEM_CHECKS = [
    'security.W019',  # Silenced when nginx/load balancer terminates SSL and SECURE_PROXY_SSL_HEADER is set in .env
] if config('SECURE_PROXY_SSL_HEADER', default=False, cast=bool) else []

# Production optimizations
if not DEBUG:
    # Security enhancements
    SECURE_CONTENT_TYPE_NOSNIFF = True

    # Disable admin docs in production
    ADMINS = []
    MANAGERS = []

# Create logs directory if it doesn't exist
import os
os.makedirs(BASE_DIR / 'logs', exist_ok=True)