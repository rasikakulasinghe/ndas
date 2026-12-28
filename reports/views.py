"""
Report Views

This module contains views for report generation, download, and management.
"""

import logging
import os
import re
from datetime import datetime, timedelta

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, FileResponse, Http404
from django.utils import timezone
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from ndas.custom_codes.choice import UserType
from ndas.custom_codes.custom_methods import institution_scope, get_scoped_institution
from reports.utils.pdf_generator import (
    PatientPDFGenerator, GMAssessmentPDFGenerator,
    HINEAssessmentPDFGenerator, DAAssessmentPDFGenerator,
    CDICAssessmentPDFGenerator, GPAAssessmentPDFGenerator
)
from reports.utils import export_jobs
from patients.models import (
    Patient, GMAssessment, HINEAssessment,
    DevelopmentalAssessment, CDICRecord, GeneralPaediatricAssessment
)

logger = logging.getLogger(__name__)

# Values of the builder form when it is first opened. A checkbox is listed as its
# name, or as "name:value" where several share a name.
PATIENT_FIELDS = (
    'id', 'baby_name', 'mother_name', 'bht', 'nnc_no', 'ptc_no', 'pc_no', 'pin', 'disk_no',
    'sex', 'dob_tob', 'pog_wks', 'pog_days', 'mo_delivery',
    'apgar_1', 'apgar_5', 'apgar_10', 'resuscitated', 'created_at', 'updated_at',
)
DATASETS = (
    'patients', 'gm_assessments', 'hine_assessments',
    'developmental_assessments', 'cdic_records', 'gpa_assessments',
)
NUMBER_FILTERS = {
    'pog_min': 'minimum gestational age', 'pog_max': 'maximum gestational age',
    'apgar_min': 'minimum APGAR score', 'apgar_max': 'maximum APGAR score',
    'hine_score_min': 'minimum HINE score', 'hine_score_max': 'maximum HINE score',
}
LIST_FILTERS = ('gm_diagnosis', 'gender', 'resuscitation_status')


def _render_builder(request, error=None):
    """The builder page. After an error it keeps every submitted value: a cleared
    "remove names" box would turn the next export into one with names."""
    if request.method == 'POST':
        data = request.POST
        values = {name: data.get(name, '') for name in (
            'start_date', 'end_date', 'apgar_timepoint', *NUMBER_FILTERS)}
        checked = {name for name in (*DATASETS, 'anonymize_data') if data.get(name) == 'on'}
        checked |= {
            f'{name}:{value}' for name in (*LIST_FILTERS, 'patient_fields') for value in data.getlist(name)
        }
    else:
        # Default date range: last 30 days
        today = timezone.localdate()
        values = {
            'start_date': (today - timedelta(days=30)).isoformat(),
            'end_date': today.isoformat(),
        }
        checked = {*DATASETS, *(f'patient_fields:{field}' for field in PATIENT_FIELDS)}
    has_filters = any(values.get(name) for name in ('apgar_timepoint', *NUMBER_FILTERS)) or any(
        name.split(':')[0] in LIST_FILTERS for name in checked)
    return render(request, 'reports/builder.html', {
        'error': error, 'values': values, 'checked': checked, 'has_filters': has_filters,
    })


def _parse_builder_form(data):
    """(start date, end date, generator parameters). Raises ValueError with a
    message for the user: a filter that is ignored would export other patients."""
    dates = []
    for name in ('start_date', 'end_date'):
        value = data.get(name)
        try:
            dates.append(datetime.strptime(value, '%Y-%m-%d').date() if value else None)
        except ValueError:
            raise ValueError('Invalid date format. Please use YYYY-MM-DD format.')
    start_date, end_date = dates
    if start_date and end_date and start_date > end_date:
        raise ValueError('The start date must not be after the end date.')

    filters = {}
    for name, label in NUMBER_FILTERS.items():
        value = (data.get(name) or '').strip()
        if value:
            if not re.fullmatch(r'[0-9]{1,3}', value):
                raise ValueError(f'The {label} must be a whole number.')
            filters[name] = int(value)
    for low, high, label in (
        ('pog_min', 'pog_max', 'gestational age'),
        ('apgar_min', 'apgar_max', 'APGAR score'),
        ('hine_score_min', 'hine_score_max', 'HINE score'),
    ):
        if low in filters and high in filters and filters[low] > filters[high]:
            raise ValueError(f'The minimum {label} must not be greater than the maximum.')
    if 'apgar_min' in filters or 'apgar_max' in filters:
        filters['apgar_timepoint'] = data.get('apgar_timepoint')
        if filters['apgar_timepoint'] not in ('1', '5', '10'):
            raise ValueError('Select the timepoint of the APGAR score filter.')
    for name in LIST_FILTERS:
        if data.getlist(name):
            filters[name] = data.getlist(name)

    parameters = {name: data.get(name) == 'on' for name in DATASETS}
    patient_fields = [field for field in data.getlist('patient_fields') if field in PATIENT_FIELDS]
    if parameters['patients'] and not patient_fields:
        raise ValueError('Select at least one patient field, or untick Patient Demographics.')
    parameters.update(
        anonymize_data=data.get('anonymize_data') == 'on',
        patient_fields=patient_fields,
        filters=filters,
    )
    return start_date, end_date, parameters


@login_required(login_url='user-login')
@ratelimit(key='user', rate='10/h', method='POST')
def report_builder(request):
    """
    Report builder interface

    GET: Display report builder form
    POST: Queue the Excel export and go to its status page
    """
    if request.method != 'POST':
        return _render_builder(request)

    # Before the try block: a missing institution must stay a permission error.
    institution = get_scoped_institution(request)
    try:
        start_date, end_date, parameters = _parse_builder_form(request.POST)
    except ValueError as e:
        return _render_builder(request, str(e))

    # The workbook is built outside the request (ADV-33): record the
    # request, start the detached export, and show a status page.
    try:
        if not request.session.session_key:
            request.session.create()
        job_id = export_jobs.create_job(
            export_jobs.KIND_BUILDER, request.user.pk, request.session.session_key,
            {
                'start_date': start_date.isoformat() if start_date else None,
                'end_date': end_date.isoformat() if end_date else None,
                'parameters': parameters,
                'institution_id': institution.pk if institution else None,
            },
        )
        export_jobs.launch(job_id)
    except Exception as e:
        logger.error(f'Report generation error: {str(e)}', exc_info=True)
        return _render_builder(request, 'Error generating report. Please try again or contact support.')
    return redirect('reports:export-status', job_id=job_id)


@login_required(login_url='user-login')
def report_history(request):
    """The exports this user started in this session, until they are purged."""
    retention = settings.REPORT_FILE_RETENTION_HOURS
    now = timezone.now()
    reports = []
    for job_id, spec, status, created in export_jobs.list_jobs(request.user.pk, request.session.session_key):
        if not _may_use_kind(request.user, spec['kind']):
            continue
        state = status.get('state')
        path = export_jobs.output_path(status) if state == export_jobs.DONE else None
        if state == export_jobs.DONE and path is None:
            continue  # the file has been purged
        created = datetime.fromtimestamp(created, tz=timezone.get_current_timezone())
        status_url, download_url = _export_urls(spec['kind'], job_id)
        reports.append({
            'job_id': job_id,
            'name': export_jobs.KIND_LABELS[spec['kind']],
            'state': state,
            'active': state in export_jobs.ACTIVE,
            'size': os.path.getsize(path) if path else None,
            'created': created,
            'expires_in': max(0, retention - (now - created).total_seconds() / 3600),
            'status_url': status_url,
            'download_url': download_url if path else None,
        })
    return render(request, 'reports/history.html', {
        'reports': reports,
        'total_reports': len(reports),
        'retention_hours': retention,
    })


@login_required(login_url='user-login')
@require_POST
@ratelimit(key='user', rate='50/h')
def export_delete(request, job_id):
    """Delete one of the user's own exports before it expires."""
    _spec, status = _owned_job(request, job_id)
    if status.get('state') in export_jobs.ACTIVE:
        messages.error(request, 'This export is still being prepared. Delete it when it is ready.')
        return redirect('reports:history')
    try:
        export_jobs.delete_job(job_id)
    except OSError:
        logger.exception('Could not delete the file of export job %s.', job_id)
        messages.error(request, 'The export could not be deleted. Please try again.')
    else:
        messages.success(request, 'The export was deleted.')
    return redirect('reports:history')


# Background Excel exports (ADV-33)

def _may_use_kind(user, kind):
    """Exports across institutions are for super admins only."""
    return (
        kind == export_jobs.KIND_BUILDER or user.is_superuser
        or getattr(user, 'user_type', None) == UserType.SUPERADMIN
    )


def _owned_job(request, job_id):
    """(spec, status) for a job the current user and session started, else 404.
    Anything else looks the same as a job that does not exist."""
    spec = export_jobs.read_spec(job_id)
    status = export_jobs.read_status(job_id)
    if (
        status is None
        or not export_jobs.is_owner(spec, request.user.pk, request.session.session_key)
        or not _may_use_kind(request.user, spec['kind'])
    ):
        raise Http404("Export not found")
    return spec, status


def _export_urls(kind, job_id):
    """(status url, download url): superadmin exports live under /institution/."""
    ns = 'reports:export' if kind == export_jobs.KIND_BUILDER else 'institution:superadmin-export'
    return reverse(f'{ns}-status', args=[job_id]), reverse(f'{ns}-download', args=[job_id])


@login_required(login_url='user-login')
# The page polls at most 400 times an hour, so this allows three open tabs.
@ratelimit(key='user', rate='1200/h')
def export_status(request, job_id):
    """Status page for a background export; `?json=1` answers the poll."""
    spec, status = _owned_job(request, job_id)
    state = status.get('state')
    payload = {'state': state, 'message': status.get('message', '')}
    if state == export_jobs.DONE:
        payload['download_url'] = _export_urls(spec['kind'], job_id)[1]
        payload['total_records'] = status.get('total_records', 0)
        payload['sheet_count'] = status.get('sheet_count', 0)
    if request.GET.get('json'):
        return JsonResponse(payload)
    return render(request, 'reports/export_status.html', {
        'job_id': job_id, 'status': payload, 'kind': spec['kind'],
        'poll_url': _export_urls(spec['kind'], job_id)[0],
        'back_url': reverse('reports:builder') if spec['kind'] == export_jobs.KIND_BUILDER
        else reverse('institution:superadmin-reports'),
    })


@login_required(login_url='user-login')
@ratelimit(key='user', rate='100/h')
def export_download(request, job_id):
    """Download a finished export. The job file on disk names its user and session,
    so this works in every worker process; a cache key would not."""
    _spec, status = _owned_job(request, job_id)
    path = export_jobs.output_path(status) if status.get('state') == export_jobs.DONE else None
    if path is None:
        raise Http404("Report file not found or has expired")
    f = open(path, 'rb')
    try:
        response = FileResponse(
            f, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        name = re.sub(r'[^A-Za-z0-9._-]', '_', status.get('download_name') or 'report.xlsx')
        response['Content-Disposition'] = f'attachment; filename="{name}"'
        return response
    except Exception:
        f.close()
        raise


# PDF download views: the record is looked up in the user's institution first

def _pdf_response(request, generator_class, record, name):
    path = generator_class(institution=get_scoped_institution(request)).generate(record.pk)
    return FileResponse(
        open(path, 'rb'), as_attachment=True, content_type='application/pdf',
        filename=f"{name}_{record.pk}_{timezone.localdate():%Y%m%d}.pdf",
    )


@login_required(login_url='user-login')
@ratelimit(key='user', rate='100/h')
def download_patient_pdf(request, patient_id):
    """Download the patient report PDF"""
    record = get_object_or_404(Patient, id=patient_id, **institution_scope(request, 'institution'))
    return _pdf_response(request, PatientPDFGenerator, record, 'Patient')


@login_required(login_url='user-login')
@ratelimit(key='user', rate='100/h')
def download_gm_assessment_pdf(request, assessment_id):
    """Download GM Assessment PDF"""
    record = get_object_or_404(GMAssessment, id=assessment_id, **institution_scope(request))
    return _pdf_response(request, GMAssessmentPDFGenerator, record, 'GM_Assessment')


@login_required(login_url='user-login')
@ratelimit(key='user', rate='100/h')
def download_hine_assessment_pdf(request, assessment_id):
    """Download HINE Assessment PDF"""
    record = get_object_or_404(HINEAssessment, id=assessment_id, **institution_scope(request))
    return _pdf_response(request, HINEAssessmentPDFGenerator, record, 'HINE_Assessment')


@login_required(login_url='user-login')
@ratelimit(key='user', rate='100/h')
def download_da_assessment_pdf(request, assessment_id):
    """Download Developmental Assessment PDF"""
    record = get_object_or_404(DevelopmentalAssessment, id=assessment_id, **institution_scope(request))
    return _pdf_response(request, DAAssessmentPDFGenerator, record, 'DA_Assessment')


@login_required(login_url='user-login')
@ratelimit(key='user', rate='100/h')
def download_cdic_assessment_pdf(request, assessment_id):
    """Download CDIC Record PDF"""
    record = get_object_or_404(CDICRecord, id=assessment_id, **institution_scope(request))
    return _pdf_response(request, CDICAssessmentPDFGenerator, record, 'CDIC_Record')


@login_required(login_url='user-login')
@ratelimit(key='user', rate='100/h')
def download_gpa_assessment_pdf(request, assessment_id):
    """Download GPA Assessment PDF"""
    record = get_object_or_404(GeneralPaediatricAssessment, id=assessment_id, **institution_scope(request))
    return _pdf_response(request, GPAAssessmentPDFGenerator, record, 'GPA_Assessment')
