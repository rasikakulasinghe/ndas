# CLAUDE.md

Guidance for Claude Code (claude.ai/code) working in this repository.

**Last Updated:** 2026-12-29

@AGENTS.md

## Project Overview

**NDAS** - Django medical system for patient records, video-based neurodevelopmental assessments, and evaluation workflows.

**Stack:** Django 5.2 (LTS) | PostgreSQL/SQLite | AdminLTE 3.2 | Bootstrap 4.6 | HTMX | Video.js

**Apps:** `patients/` (root URL), `users/`, `video/`, `reports/`, `problemlist/`, `backup/` (backup & restore), `institution/` (Phase 2, multi-institution), `referral/` (Phase 2, cross-institution referrals)

## Quick Commands

```bash
# Environment (Windows)
venv\Scripts\activate
# Adds the development tools to requirements.txt. On a VPS: requirements-vps.txt
pip install -r requirements-dev.txt

# Database
venv/Scripts/python.exe manage.py makemigrations [app] && venv/Scripts/python.exe manage.py migrate

# Run & Test
venv/Scripts/python.exe manage.py runserver
venv/Scripts/python.exe manage.py test [app_name] --noinput
```

## Architecture Patterns

### Model Pattern (MANDATORY)

```python
from ndas.custom_codes.Custom_abstract_class import TimeStampedModel, UserTrackingMixin

class MyModel(TimeStampedModel, UserTrackingMixin):
    # Auto-provides created_at/updated_at (auto_now_add/auto_now).
    # added_by/last_edit_by must be set by every view — see AGENTS.md Known pitfalls.
    pass
```

### Custom Codes Directory (`ndas/custom_codes/`)

| File | Purpose |
|------|---------|
| `Custom_abstract_class.py` | Base models (TimeStampedModel, UserTrackingMixin) |
| `choice.py` | All TextChoices for dropdowns |
| `validators.py` | Field validators, `sanitize_text_input()`, `sanitize_filename()` |
| `sanitization.py` | `sanitize_html()` for rich HTML (bleach), `sanitize_plain_text()` for one-line text |
| `custom_methods.py` | Utilities: `getCountZeroIfNone()`, `calculate_age_string()`, `extract_video_metadata()` |
| `ndas_enums.py` | Enumerations (e.g., `PtStatus`) |
| `admin_mixins.py` | Base classes for Django admin pages of clinical records (author, institution, file rules) |
| `delete_helpers.py` | Entity deletion utilities with permission/business rule checks |
| `security_middleware.py` | Custom security headers and CSP middleware |
| `error_handlers.py` | View error handling decorators: `@handle_view_errors()`, `@log_and_suppress()` |

### View Pattern

```python
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET, require_http_methods
from django_ratelimit.decorators import ratelimit

@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m')
def my_view(request, pk):
    obj = get_object_or_404(MyModel, id=pk)  # ALWAYS use get_object_or_404
    related = Related.objects.filter(parent=obj).select_related('added_by')
    return render(request, "app/template.html", {"obj": obj, "related": related})
```

### Template Pattern

```django
{% extends 'src/base.html' %}
{% load static %}
{% block title %}Section - Action{% endblock %}
{% block main_content %}
<div class="container-fluid">{% csrf_token %}<!-- Content --></div>
{% endblock %}
```

- Extend `'src/base.html'` (authenticated) or `'src/basic_plane.html'` (public)
- Naming: `manager.html` (list), `add.html` (create), `edit.html` (update), `view.html` (detail)
- **DO NOT** change CSS framework (AdminLTE 3.2 + Bootstrap 4.6 + Font Awesome 6.4)

## Patient Model Fields (CRITICAL)

Common field name errors to avoid:

```python
# Identifiers
patient.bht              # NOT bht_number
patient.nnc_no           # NOT nnc_number
patient.baby_name        # NOT patient_name or name
patient.dob_tob          # NOT date_of_birth or dob

# Birth Data
patient.pog_wks          # NOT gestational_age_weeks
patient.pog_days         # NOT gestational_age_days
patient.birth_weight     # NOT birth_weight_g
patient.ofc              # NOT hc or head_circumference

# APGAR
patient.apgar_1          # NOT apgar_1_min
patient.apgar_5          # NOT apgar_5_min
```

## Security Architecture

### Middleware Stack (Order Critical)

1. SecurityMiddleware
2. WhiteNoiseMiddleware
3. CSPMiddleware
4. AdditionalSecurityHeadersMiddleware (custom)
5. SessionMiddleware
6. CommonMiddleware
7. CsrfViewMiddleware
8. AuthenticationMiddleware
9. UserActivityMiddleware (custom - auto-tracks user changes)
10. MessageMiddleware
11. XFrameOptionsMiddleware
12. UserAgentMiddleware
13. SubscriptionCheckMiddleware (custom - global subscription, single-institution mode only)
14. InstitutionContextMiddleware (custom - sets `request.institution`)
15. RestoreWriteGuardMiddleware (custom - refuses clinical writes during a full restore)
16. RatelimitMiddleware (turns `Ratelimited` into the 429 page)

### Security Features

- **Rate Limiting**: `@ratelimit` on views across all 8 apps (patients, backup, reports, users, video, referral, problemlist, institution); typical CRUD rates are 10/min create/edit, 5/min delete, with higher limits on read-only/polling endpoints
- **Input Sanitization**: `sanitize_text_input()` removes HTML tags and keeps clinical text such as `CRP <ULN, WBC >11`. The result is plain text: let templates escape it, and use `sanitize_html()` only for a field that a page shows as HTML
- **File Validation**: MIME type checking via python-magic, size limits enforced
- **Backup Integrity**: `backup:backup-download` re-verifies the archive's SHA-256 against `BackupJob.archive_checksum` before streaming, refusing a corrupted archive rather than serving it
- **HTTP Methods**: `@require_GET`, `@require_http_methods(["GET", "POST"])`
- **Session**: ends after 1 hour without user activity (page polls do not count), browser-close expiry
- **Excel/Formula Injection**: any Excel export must call `escape_excel_row()` (or `escape_excel_formula()` per cell) from `ndas/custom_codes/custom_methods.py` on user-controlled free text before `ws.append(row)` — openpyxl/Excel treats a leading `=`, `+`, `-`, `@`, tab, or CR as a live formula. It also removes control characters, which make openpyxl fail

### File Upload Limits

| Type | Max Size | Extensions |
|------|----------|------------|
| Video | 2GB | mp4, mov, avi, mkv, webm |
| Image | 10MB | jpg, jpeg, png, gif, bmp, webp |
| Document | 100MB | doc, docx, txt, rtf, odt, pdf |
| Profile Picture | 5MB | (images) |

## Medical Domain

**Identifiers:** BHT, NNC, PTC, PC, PIN, Disk No.
**Assessments:** GPA, HINE, CDIC, Developmental

**Validation Ranges:**
- Birth weight: 200g-8000g
- APGAR scores: 0-10
- Gestational age: 20-44 weeks + 0-6 days

## Key Rules

**Always:**
- Inherit from `TimeStampedModel, UserTrackingMixin`
- Add choices to `choice.py`, validators to `validators.py`
- Use `db_index=True` for searchable fields
- Use `get_object_or_404()` not `.objects.get()`
- Use `select_related()`/`prefetch_related()` for related objects
- Include CSRF tokens, validate file uploads

**Never:**
- Add choices inline in models
- Change CSS framework or Bootstrap version
- Reorder security middleware
- Store secrets in code (use `.env`)
- Add a top-level `<app>/tests.py` to an app that already has an `<app>/tests/` package — it collides with the package and breaks `python manage.py test` discovery for the entire project (silently, until someone runs the bare command with no app args)

## Reports Module

**PDF** (`reports/utils/pdf_generator.py`): `BasePDFGenerator`, `PatientPDFGenerator`, assessment-specific generators
**Excel** (`reports/utils/excel_generator.py`): `ExcelReportGenerator` with filtering, multi-sheet support and optional removal of names and hospital numbers (the result is not anonymous)

## Delete System

```python
from ndas.custom_codes.delete_helpers import (
    has_delete_permission, validate_can_delete,
    get_entity_warning_items, get_entity_detail_items
)
```

**Rules:** Superusers delete any; everyone else deletes the records they added (`is_staff` does not count); Videos blocked if in assessments.

**Template:** `{% load delete_modal_tags %}` + `{% include 'src/partials/delete_confirmation_modal.html' %}`

## Quick Reference

```python
# Core imports
from ndas.custom_codes.Custom_abstract_class import TimeStampedModel, UserTrackingMixin
from ndas.custom_codes.custom_methods import getCountZeroIfNone, calculate_age_string
from ndas.custom_codes.validators import sanitize_text_input, sanitize_filename, validate_birth_weight
from ndas.custom_codes.sanitization import sanitize_html, sanitize_plain_text
from ndas.custom_codes.ndas_enums import PtStatus
from ndas.custom_codes.delete_helpers import has_delete_permission, validate_can_delete
from ndas.custom_codes.error_handlers import handle_view_errors

# Django essentials
from django.shortcuts import render, redirect, get_object_or_404
from django_ratelimit.decorators import ratelimit
from django.views.decorators.http import require_GET, require_http_methods

# Settings access
from django.conf import settings
settings.FILE_UPLOAD_LIMITS['VIDEO_MAX_SIZE']  # 2GB
settings.ALLOWED_FILE_EXTENSIONS['VIDEO']      # ['.mp4', '.mov', ...]
```

## Environment Variables

```bash
SECRET_KEY=your-secret-key
DEBUG=True/False
ALLOWED_HOSTS=localhost,127.0.0.1

# Database (optional - defaults to SQLite)
DB_ENGINE=django.db.backends.postgresql
DB_NAME=ndas
DB_USER=user
DB_PASSWORD=password
DB_HOST=localhost
DB_PORT=5432

# Cache (optional - defaults to LocMem)
REDIS_URL=redis://localhost:6379/0

# Security (production)
SECURE_SSL_REDIRECT=True
SESSION_COOKIE_SECURE=True
CSRF_COOKIE_SECURE=True
```
