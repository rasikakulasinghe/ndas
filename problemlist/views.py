from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError
from django_ratelimit.decorators import ratelimit
from django.db import transaction
from django.core.paginator import Paginator
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django.utils import timezone
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from datetime import date
from io import BytesIO
import openpyxl
import json
import logging

from patients.models import Patient
from problemlist.models import Problem, ProblemAction
from problemlist.forms import ProblemForm, ProblemActionForm
from ndas.custom_codes.custom_methods import escape_excel_row, getCountZeroIfNone, get_scoped_institution, institution_scope
from ndas.custom_codes.choice import PROBLEM_STATUS, SEVERITY_CHOICES
from ndas.custom_codes.delete_helpers import (
    has_delete_permission,
    get_redirect_url,
)

logger = logging.getLogger(__name__)

ANALYSIS_PAGE_SIZE = 50


def _parse_analysis_filters(request):
    """
    Read the analysis/export GET filters, dropping any value that is malformed.

    A non-numeric patient id or an unparseable date is ignored (treated as not
    supplied) instead of reaching the ORM, where it would raise a 500.
    """
    patient_id = request.GET.get('patient') or None
    if patient_id is not None:
        try:
            patient_id = Patient._meta.pk.to_python(patient_id)
        except (ValidationError, ValueError, TypeError):
            patient_id = None

    def _date(name):
        raw = request.GET.get(name)
        if not raw:
            return None
        try:
            return date.fromisoformat(raw)
        except ValueError:
            return None

    return {
        'patient_id': patient_id,
        'status_filter': [v for v in request.GET.getlist('status') if v in PROBLEM_STATUS.values],
        'severity_filter': [v for v in request.GET.getlist('severity') if v in SEVERITY_CHOICES.values],
        'date_from': _date('date_from'),
        'date_to': _date('date_to'),
    }


def _save_and_log_status(problem, user, old_status):
    """Save a problem and, if its status changed, add the timeline entry with it."""
    with transaction.atomic():
        problem.last_edit_by = user
        problem.save()
        if problem.status != old_status:
            ProblemAction.objects.create(
                problem=problem,
                action=f"Status changed from {old_status} to {problem.status}",
                performed_by=user,
                added_by=user,
                last_edit_by=user,
            )


def _log_wrong_delete_password(user, pk):
    logger.warning(f"Invalid password for deletion: user={user.username}, entity=Problem, id={pk}")


def _log_deleted(user, pk, patient_id):
    logger.info(f"Deletion successful: user={user.username}, entity=Problem, id={pk}, patient={patient_id}")


@require_GET
@login_required(login_url="user-login")
def problem_manager(request, pid):
    """
    Display all problems for a specific patient.

    Active problems appear first, followed by resolved problems (greyed out).
    Implements core design principle: active problems prioritized.

    Args:
        request: HTTP request object
        pid: Patient primary key

    Returns:
        Rendered template with patient problems
    """
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)

    # Active problems first, then resolved (core design principle)
    problems = Problem.objects.filter(patient=patient).annotate(
        priority=Case(
            When(status__in=['active', 'chronic'], then=Value(1)),
            When(status__in=['resolved', 'inactive'], then=Value(2)),
            default=Value(3),
            output_field=IntegerField()
        )
    ).order_by('priority', '-date_identified')

    count = getCountZeroIfNone(problems)

    context = {
        "patient": patient,
        "problems": problems,
        "count": count,
    }
    return render(request, "problemlist/manager.html", context)


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@require_http_methods(["GET", "POST"])
@login_required(login_url="user-login")
def problem_add(request, pid):
    """
    Create a new problem entry for a patient.

    Args:
        request: HTTP request object
        pid: Patient primary key

    Returns:
        Rendered add form or redirect to manager on success
    """
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)

    if request.method == "POST":
        form = ProblemForm(request.POST)
        if form.is_valid():
            problem = form.save(commit=False)
            problem.patient = patient
            problem.added_by = request.user
            problem.last_edit_by = request.user
            problem.save()
            messages.success(
                request,
                f"Problem '{problem.name}' added successfully for {patient.baby_name}."
            )
            return redirect("problem-manager", pid=patient.pk)
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = ProblemForm()

    context = {
        "patient": patient,
        "form": form,
    }
    return render(request, "problemlist/add.html", context)


@require_GET
@login_required(login_url="user-login")
def problem_view(request, pk):
    """
    View detailed information about a specific problem.

    Args:
        request: HTTP request object
        pk: Problem primary key

    Returns:
        Rendered problem detail template
    """
    problem = get_object_or_404(Problem, pk=pk, **institution_scope(request))
    patient = problem.patient
    actions = problem.actions.select_related('performed_by', 'added_by', 'last_edit_by').all()[:10]  # Latest 10 actions for inline timeline
    action_count = getCountZeroIfNone(problem.actions.all())

    context = {
        "problem": problem,
        "patient": patient,
        "actions": actions,
        "action_count": action_count,
    }
    return render(request, "problemlist/view.html", context)


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@require_http_methods(["GET", "POST"])
@login_required(login_url="user-login")
def problem_edit(request, pk):
    """
    Edit an existing problem entry.

    Args:
        request: HTTP request object
        pk: Problem primary key

    Returns:
        Rendered edit form or redirect to view on success
    """
    problem = get_object_or_404(Problem, pk=pk, **institution_scope(request))
    patient = problem.patient
    old_status = problem.status  # form.is_valid() writes the new value to the instance

    if request.method == "POST":
        form = ProblemForm(request.POST, instance=problem)
        if form.is_valid():
            _save_and_log_status(form.save(commit=False), request.user, old_status)
            messages.success(
                request,
                f"Problem '{problem.name}' updated successfully."
            )
            return redirect("problem-view", pk=problem.pk)
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = ProblemForm(instance=problem)

    context = {
        "problem": problem,
        "patient": patient,
        "form": form,
    }
    return render(request, "problemlist/edit.html", context)


@ratelimit(key='user', rate='5/m', method=['DELETE', 'POST'])
@ratelimit(key='ip', rate='10/m', method=['DELETE', 'POST'])
@require_http_methods(["GET", "POST", "DELETE"])
@login_required(login_url="user-login")
def problem_delete(request, pk):
    """
    Unified problem deletion endpoint with password verification and audit logging
    Supports both DELETE (AJAX modal) and POST (legacy form) methods

    Accepts:
        - DELETE method with JSON payload {password: str}
        - POST method with form data (backward compatibility)
    Returns:
        - DELETE: JSON {success: bool, message: str, redirect_url: str}
        - POST: Redirect to problem manager
        - GET: Render confirmation page (legacy)
    """
    from ndas.custom_codes.delete_helpers import (
        validate_can_delete,
        get_entity_display_name,
        get_entity_warning_items,
        get_entity_detail_items,
    )

    problem = get_object_or_404(Problem, pk=pk, **institution_scope(request))
    patient_id = problem.patient.pk

    # Check permission using delete helper
    if not has_delete_permission(request.user, problem):
        logger.warning(
            f"Unauthorized deletion attempt: user={request.user.username}, "
            f"entity=Problem, id={pk}"
        )
        if request.method == "DELETE":
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this problem."
            }, status=403)
        else:
            messages.error(
                request,
                "You do not have permission to delete this problem."
            )
            return redirect("problem-manager", pid=patient_id)

    # Handle DELETE request (AJAX modal)
    if request.method == "DELETE":
        try:
            # 1. Parse JSON payload
            try:
                data = json.loads(request.body)
                password = data.get('password', '')
            except json.JSONDecodeError:
                return JsonResponse({
                    "success": False,
                    "error": "Invalid request",
                    "message": "Invalid request format."
                }, status=400)

            # 2. Verify password presence
            if not password:
                return JsonResponse({
                    "success": False,
                    "error": "Password required",
                    "message": "Password is required to confirm deletion."
                }, status=400)

            # 3. Verify password correctness
            if not request.user.check_password(password):
                _log_wrong_delete_password(request.user, pk)
                return JsonResponse({
                    "success": False,
                    "error": "Invalid password",
                    "message": "Incorrect password. Please try again."
                }, status=401)

            # 4. Check business rules
            validation_result = validate_can_delete(problem)
            if not validation_result['can_delete']:
                return JsonResponse({
                    "success": False,
                    "error": "Cannot delete",
                    "message": validation_result['reason']
                }, status=400)

            # 5. Store info for logging and response
            problem_name = get_entity_display_name(problem)

            # 6. Perform deletion
            problem.delete()

            # 7. Audit log
            _log_deleted(request.user, pk, patient_id)

            # 8. Return success
            return JsonResponse({
                "success": True,
                "message": f"Problem '{problem_name}' and all associated actions have been deleted successfully.",
                "redirect_url": get_redirect_url('Problem', patient_id=patient_id)
            })

        except Exception as e:
            logger.error(
                f"Deletion error: user={request.user.username}, "
                f"entity=Problem, id={pk}, error={str(e)}"
            )
            return JsonResponse({
                "success": False,
                "error": "Server error",
                "message": "An unexpected error occurred during deletion. Please try again."
            }, status=500)

    # Handle POST request (legacy form submission - backward compatibility)
    if request.method == "POST":
        from django.contrib.auth import authenticate

        password = request.POST.get('password')

        # Verify password
        user = authenticate(username=request.user.username, password=password)
        if user is None:
            _log_wrong_delete_password(request.user, pk)
            messages.error(request, "Incorrect password. Deletion cancelled.")
            return redirect("problem-manager", pid=patient_id)

        # Check if entity can be deleted (business rules)
        validation_result = validate_can_delete(problem)
        if not validation_result['can_delete']:
            messages.error(request, validation_result['reason'])
            return redirect("problem-manager", pid=patient_id)

        # Perform deletion
        problem_name = problem.name
        problem.delete()
        _log_deleted(request.user, pk, patient_id)
        messages.success(
            request,
            f"Problem '{problem_name}' and all associated actions have been deleted successfully."
        )
        return redirect("problem-manager", pid=patient_id)

    # GET request - render confirmation page (legacy)
    context = {
        'problem': problem,
        'patient': problem.patient,
        'entity_name': get_entity_display_name(problem),
        'warnings': get_entity_warning_items(problem),
        'details': get_entity_detail_items(problem),
    }
    return render(request, 'problemlist/delete_confirm.html', context)


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@require_POST
@login_required(login_url="user-login")
def problem_status_change(request, pk):
    """
    Quick status buttons on the problem page.

    Auto-populates date_resolved when status changes to 'resolved'.
    Saves and logs nothing when the problem already has the requested status.

    Args:
        request: HTTP request object (POST)
        pk: Problem primary key

    Returns:
        Redirect to the problem page
    """
    problem = get_object_or_404(Problem, pk=pk, **institution_scope(request))
    new_status = request.POST.get('status')

    if new_status not in PROBLEM_STATUS.values:
        return HttpResponseBadRequest("Invalid status.")

    with transaction.atomic():
        # Read the status again under a lock, so that a double click logs once
        problem = get_object_or_404(Problem.objects.select_for_update(), pk=problem.pk)
        old_status = problem.status
        if new_status != old_status:
            problem.status = new_status
            problem.date_resolved = (problem.date_resolved or timezone.localdate()) if new_status == 'resolved' else None
            _save_and_log_status(problem, request.user, old_status)

    if new_status != old_status:
        messages.success(request, f"Problem status updated to {new_status}.")
    else:
        messages.info(request, f"Problem status is already {new_status}.")

    return redirect("problem-view", pk=problem.pk)


@require_GET
@login_required(login_url="user-login")
def problem_timeline(request, pk):
    """
    Expanded timeline view showing all actions for a problem.

    Displays full chronological history of all interventions and status changes.

    Args:
        request: HTTP request object
        pk: Problem primary key

    Returns:
        Rendered timeline template
    """
    problem = get_object_or_404(Problem, pk=pk, **institution_scope(request))
    patient = problem.patient
    actions = problem.actions.select_related('performed_by', 'added_by', 'last_edit_by').all()  # Already ordered by -date

    context = {
        "problem": problem,
        "patient": patient,
        "actions": actions,
        "action_count": getCountZeroIfNone(actions),
    }
    return render(request, "problemlist/timeline.html", context)


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@require_http_methods(["GET", "POST"])
@login_required(login_url="user-login")
def problem_action_add(request, pk):
    """
    Add a new action log entry to a problem.

    Creates timestamped audit trail entry for clinical interventions.

    Args:
        request: HTTP request object
        pk: Problem primary key

    Returns:
        Redirect to problem view or timeline
    """
    problem = get_object_or_404(Problem, pk=pk, **institution_scope(request))

    if request.method == "POST":
        form = ProblemActionForm(request.POST)
        if form.is_valid():
            action = form.save(commit=False)
            action.problem = problem
            action.performed_by = request.user
            action.added_by = request.user
            action.last_edit_by = request.user
            action.save()
            messages.success(
                request,
                "Action logged successfully."
            )
            return redirect("problem-view", pk=problem.pk)
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = ProblemActionForm()

    context = {
        "problem": problem,
        "patient": problem.patient,
        "form": form,
        "recent_actions": problem.actions.select_related('performed_by')[:5],
    }
    return render(request, "problemlist/action_add.html", context)


@ratelimit(key='user', rate='30/m')
@require_GET
@login_required(login_url="user-login")
def problem_analysis(request):
    """
    Problem analysis page with advanced filtering.

    Supports filtering by:
    - Patient (Select2 autocomplete)
    - Status (multiple selection)
    - Severity (multiple selection)
    - Date range (from/to dates)

    Args:
        request: HTTP request object

    Returns:
        Rendered analysis template with filtered results
    """
    # Get filter parameters
    filters = _parse_analysis_filters(request)
    patient_id = filters['patient_id']
    status_filter = filters['status_filter']
    severity_filter = filters['severity_filter']
    date_from = filters['date_from']
    date_to = filters['date_to']

    # Start with all problems (institution-scoped)
    _inst = get_scoped_institution(request)
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    _patients_qs = Patient.objects.for_institution(_inst)
    problems = Problem.objects.select_related('patient', 'added_by').filter(patient__in=_patients_qs)

    # Apply filters
    if patient_id:
        problems = problems.filter(patient_id=patient_id)

    if status_filter:
        problems = problems.filter(status__in=status_filter)

    if severity_filter:
        problems = problems.filter(severity__in=severity_filter)

    if date_from:
        problems = problems.filter(date_identified__gte=date_from)

    if date_to:
        problems = problems.filter(date_identified__lte=date_to)

    # Order by date
    problems = problems.order_by('-date_identified', '-pk')

    # ADV-48: the patient picker loads over AJAX (problem_analysis_patients);
    # only the patient already chosen is rendered, so it stays selected.
    selected_patient = None
    if patient_id:
        selected_patient = _patients_qs.filter(pk=patient_id).values('pk', 'baby_name', 'bht', 'mother_name').first()

    # One query for the four status counts over the whole filtered set
    totals = problems.aggregate(
        count=Count('pk'),
        active=Count('pk', filter=Q(status='active')),
        chronic=Count('pk', filter=Q(status='chronic')),
        resolved=Count('pk', filter=Q(status='resolved')),
        inactive=Count('pk', filter=Q(status='inactive')),
    )
    count = totals.pop('count')
    stats = totals

    # Only one page of rows is rendered
    page_obj = Paginator(problems, ANALYSIS_PAGE_SIZE).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)

    context = {
        "problems": page_obj,
        "page_obj": page_obj,
        "page_query": query.urlencode(),
        "selected_patient": selected_patient,
        "count": count,
        "stats": stats,
        "filters": {
            "patient_id": patient_id,
            "status_filter": status_filter,
            "severity_filter": severity_filter,
            "date_from": date_from,
            "date_to": date_to,
        }
    }
    return render(request, "problemlist/analysis.html", context)


@ratelimit(key='user', rate='120/m')
@require_GET
@login_required(login_url="user-login")
def problem_analysis_patients(request):
    """
    Select2 AJAX source for the analysis patient filter (ADV-48): institution-scoped
    patients matching `q` on BHT, baby name or mother's name, 25 per page.
    """
    term = (request.GET.get('q') or '').strip()[:100]
    try:
        page = max(int(request.GET.get('page', 1)), 1)
    except (TypeError, ValueError):
        page = 1
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    patients = Patient.objects.for_institution(get_scoped_institution(request))
    if term:
        patients = patients.filter(
            Q(bht__icontains=term) | Q(baby_name__icontains=term) | Q(mother_name__icontains=term)
        )
    page_obj = Paginator(patients.order_by('baby_name', 'pk').values('pk', 'baby_name', 'bht', 'mother_name'), 25).get_page(page)
    return JsonResponse({
        'results': [
            {'id': p['pk'], 'text': f"{p['bht'] or 'No BHT'} - {p['baby_name']} ({p['mother_name']})"}
            for p in page_obj
        ],
        'pagination': {'more': page_obj.has_next()},
    })


@ratelimit(key='user', rate='5/m')
@require_GET
@login_required(login_url="user-login")
def problem_analysis_export(request):
    """
    Export filtered problems to Excel.

    Uses same filter logic as analysis page to export matching records.

    Args:
        request: HTTP request object

    Returns:
        Excel file download response
    """
    # Get filter parameters (same as analysis view)
    filters = _parse_analysis_filters(request)
    patient_id = filters['patient_id']
    status_filter = filters['status_filter']
    severity_filter = filters['severity_filter']
    date_from = filters['date_from']
    date_to = filters['date_to']

    # Start with all problems (institution-scoped)
    _inst = get_scoped_institution(request)
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    _patients_qs = Patient.objects.for_institution(_inst)
    problems = Problem.objects.select_related('patient', 'added_by').filter(patient__in=_patients_qs)

    # Apply filters
    if patient_id:
        problems = problems.filter(patient_id=patient_id)

    if status_filter:
        problems = problems.filter(status__in=status_filter)

    if severity_filter:
        problems = problems.filter(severity__in=severity_filter)

    if date_from:
        problems = problems.filter(date_identified__gte=date_from)

    if date_to:
        problems = problems.filter(date_identified__lte=date_to)

    # Order by date
    problems = problems.order_by('-date_identified')

    # Create Excel workbook
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Problem Analysis"

    # Headers
    headers = [
        'Patient BHT',
        'Patient Name',
        'Mother Name',
        'Problem',
        'Status',
        'Severity',
        'Date Identified',
        'Date Onset',
        'Date Resolved',
        'Action Taken',
        'Outcome',
        'Added By',
        'Created At'
    ]
    ws.append(headers)

    # Data rows
    for problem in problems:
        ws.append(escape_excel_row([
            problem.patient.bht if problem.patient.bht else 'N/A',
            problem.patient.baby_name,
            problem.patient.mother_name if problem.patient.mother_name else 'N/A',
            problem.name,
            problem.get_status_display(),
            problem.get_severity_display() if problem.severity else 'N/A',
            problem.date_identified.strftime('%Y-%m-%d') if problem.date_identified else 'N/A',
            problem.date_of_onset.strftime('%Y-%m-%d') if problem.date_of_onset else 'N/A',
            problem.date_resolved.strftime('%Y-%m-%d') if problem.date_resolved else 'N/A',
            problem.action_taken if problem.action_taken else 'N/A',
            problem.outcome if problem.outcome else 'N/A',
            problem.added_by.username if problem.added_by else 'N/A',
            timezone.localtime(problem.created_at).strftime('%Y-%m-%d %H:%M') if problem.created_at else 'N/A',
        ]))

    # Save to BytesIO
    output = BytesIO()
    wb.save(output)
    output.seek(0)

    # Create response
    response = HttpResponse(
        output.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    filename = f"problem_analysis_{timezone.localtime().strftime('%Y%m%d_%H%M%S')}.xlsx"
    response['Content-Disposition'] = f'attachment; filename={filename}'

    return response
