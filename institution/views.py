"""
institution/views.py

Institution management views for Phase 2 Multi-Institution expansion.
Implements superadmin network operations (Epic 2) and institution admin self-management (Epic 3).
"""
import logging
import mimetypes
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError
from django.db.models import Count, Max
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django_ratelimit.decorators import ratelimit

from institution.media_serving import serve_media_file
from institution.middleware import get_access_denial_message
from institution.models import Institution, InstitutionSwitchLog
from ndas.custom_codes.choice import UserType, SubscriptionStatus
from ndas.custom_codes.custom_methods import get_ip_address
from ndas.custom_codes.error_handlers import handle_view_errors
from users.utils import request_email_verification

logger = logging.getLogger(__name__)
User = get_user_model()


# ─────────────────────────────────────────────────────────────────────────────
# Story 2.1 — Institution Selector Screen
# ─────────────────────────────────────────────────────────────────────────────

@login_required(login_url="user-login")
@require_GET
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(redirect_url='manage-patients', error_message='Unable to load institution network.')
def institution_selector(request):
    """
    SUPERADMIN god-view: shows all institutions as cards with aggregate metrics.
    Destination for InstitutionContextMiddleware redirect when SUPERADMIN has no active context.

    AC: FR50 — superadmin network overview dashboard.
    """
    user_type = getattr(request.user, 'user_type', None)

    # Access guard: only SUPERADMIN can see the network selector
    if user_type != UserType.SUPERADMIN:
        # TODO (Story 3.1): ADMIN → redirect to 'institution:institution-admin-dashboard' once implemented
        return redirect('manage-patients')

    # Clear active institution context — being on the selector means no institution is selected
    request.session.pop('active_institution_id', None)
    request.institution = None

    # Aggregate all institutions with user count, patient count, last activity
    # CustomUser.institution related_name='users' → Count('users')
    # Patient.institution related_name='patients' → Count('patients')
    institutions = Institution.objects.annotate(
        user_count=Count('users', distinct=True),
        patient_count=Count('patients', distinct=True),
        last_activity=Max('patients__created_at'),
    ).select_related('created_by').order_by('name')

    return render(request, 'institution/selector.html', {
        'institutions': institutions,
        'page_title': 'Institution Network',
    })


# ─────────────────────────────────────────────────────────────────────────────
# Story 2.2 — Institution Context Switching (full implementation)
# ─────────────────────────────────────────────────────────────────────────────

@login_required(login_url="user-login")
@require_POST
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(redirect_url='institution:institution-selector', error_message='Context switch failed.')
def institution_switch(request, institution_id):
    """
    SUPERADMIN context switch — sets session['active_institution_id'].
    POSTed from selector.html cards AND from the superadmin_overlay dropdown.
    After switching, redirects to manage-patients (full page reload, new institution context).

    AC: FR51 — persistent on-screen institution context switching.
    """
    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.SUPERADMIN:
        return redirect('manage-patients')

    institution = get_object_or_404(Institution, pk=institution_id, is_active=True)

    # Log context switch for audit trail
    previous_id = request.session.get('active_institution_id')

    request.session['active_institution_id'] = institution.pk

    # Persistent audit trail — failure must never block the switch
    try:
        previous = Institution.objects.filter(pk=previous_id).first()
        InstitutionSwitchLog.objects.create(
            user=request.user,
            added_by=request.user,
            last_edit_by=request.user,
            institution=institution,
            previous_institution_id=previous_id,
            previous_institution_name=previous.name if previous else '',
            ip_address=get_ip_address(request),
        )
    except Exception as e:
        logger.error("Failed to write InstitutionSwitchLog: %s", e)

    # F15: log by ID only — avoids an extra DB query just for the log message
    logger.info(
        "SUPERADMIN %s switched institution context: prev_id=%s → '%s' (id=%d)",
        request.user.username, previous_id, institution.name, institution.pk,
    )

    messages.success(request, f"Viewing as: {institution.name}")
    return redirect('manage-patients')


# ─────────────────────────────────────────────────────────────────────────────
# Story 2.3 — Atomic Institution Onboarding
# ─────────────────────────────────────────────────────────────────────────────

@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(
    redirect_url='institution:institution-selector',
    error_message='Failed to load institution onboarding form.'
)
def institution_add(request):
    """
    Atomic institution onboarding: creates Institution + first ADMIN account in one transaction.
    SUPERADMIN only.

    GET:  Display blank InstitutionOnboardingForm.
    POST: Validate → transaction.atomic() → create Institution + CustomUser(ADMIN) → redirect.

    AC: FR52 — no institution without admin; NFR13 — atomic operation.
    """
    from institution.forms import InstitutionOnboardingForm

    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.SUPERADMIN:
        return redirect('manage-patients')

    form = InstitutionOnboardingForm(request.POST or None)

    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                # ── Step 1: Create Institution ─────────────────────────────
                institution = Institution.objects.create(
                    name=form.cleaned_data['institution_name'],
                    slug=form.cleaned_data['institution_slug'],
                    short_name=form.cleaned_data['institution_short_name'],
                    subscription_status=SubscriptionStatus.ACTIVE,
                    is_active=True,
                    created_by=request.user,
                    added_by=request.user,
                    last_edit_by=request.user,
                )

                # ── Step 2: Create first ADMIN account ────────────────────
                # If this step raises any exception, the transaction rolls back
                # and institution above is also undone — no orphan Institution.
                admin_user = User.objects.create_user(
                    username=form.cleaned_data['admin_username'],
                    password=form.cleaned_data['admin_password'],
                    email=form.cleaned_data['admin_email'],
                    first_name=form.cleaned_data['admin_first_name'],
                    last_name=form.cleaned_data.get('admin_last_name', ''),
                    position=form.cleaned_data['admin_position'],
                    mobile_primary=form.cleaned_data['admin_mobile'],
                    user_type=UserType.ADMIN,
                    institution=institution,
                    is_active=True,
                )

            # Transaction committed successfully — both records exist
            logger.info(
                "SUPERADMIN '%s' onboarded institution '%s' (slug=%s, admin='%s')",
                request.user.username,
                institution.name,
                institution.slug,
                admin_user.username,
            )
            messages.success(
                request,
                f"Institution '{institution.name}' successfully onboarded. "
                f"Admin account '{admin_user.username}' created."
            )
            request_email_verification(request, admin_user)
            return redirect('institution:institution-selector')

        except IntegrityError as e:
            # Catch race-condition duplicate slug/username that slipped past form validation
            logger.warning(
                "IntegrityError during institution onboarding by '%s': %s",
                request.user.username, str(e)
            )
            form.add_error(
                None,
                "Onboarding failed: a duplicate slug or username was detected. "
                "Please verify the slug and username are unique."
            )

    return render(request, 'institution/add.html', {
        'form': form,
        'page_title': 'Onboard New Institution',
    })


@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(
    redirect_url='institution:institution-selector',
    error_message='Failed to save institution settings.'
)
def superadmin_institution_edit(request, institution_id):
    """
    SUPERADMIN: edit any institution's profile by pk.
    No is_active filter — superadmin can edit/reactivate inactive institutions.
    """
    from institution.forms import SuperadminInstitutionEditForm

    if getattr(request.user, 'user_type', None) != UserType.SUPERADMIN:
        return redirect('manage-patients')

    institution = get_object_or_404(Institution, pk=institution_id)

    form = SuperadminInstitutionEditForm(
        request.POST or None,
        request.FILES or None,
        instance=institution,
    )
    if request.method == 'POST' and form.is_valid():
        form.instance.last_edit_by = request.user
        form.save()
        logger.info(
            "SUPERADMIN '%s' edited institution '%s' (id=%d)",
            request.user.username, institution.name, institution.pk,
        )
        messages.success(request, f"Institution '{institution.name}' updated successfully.")
        return redirect('institution:institution-selector')

    return render(request, 'institution/edit.html', {
        'form': form,
        'institution': institution,
        'page_title': f'Edit Institution — {institution.name}',
    })


# ─────────────────────────────────────────────────────────────────────────────
# Story 2.4 — Cross-Institution Aggregate Analytics Dashboard
# ─────────────────────────────────────────────────────────────────────────────

@login_required(login_url="user-login")
@require_GET
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(
    redirect_url='institution:institution-selector',
    error_message='Failed to load superadmin analytics dashboard.'
)
def superadmin_dashboard(request):
    """
    Cross-institution aggregate analytics dashboard (FR53).

    READ-ONLY view. Deliberately queries ALL institutions without scoping —
    this is an intentional superadmin aggregate, not an accidental data leak.

    SUPERADMIN only.
    """
    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.SUPERADMIN:
        return redirect('manage-patients')

    # ── Date range for "current month" activity ───────────────────────────
    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # ── All institutions — intentional cross-institution read (FR53) ──────
    # CustomUser.institution related_name='users' → Count('users')
    # Patient.institution related_name='patients' → Count('patients')
    institutions = Institution.objects.annotate(
        user_count=Count('users', distinct=True),
        patient_count=Count('patients', distinct=True),
    ).select_related('created_by').order_by('name')

    # ── Assessment volumes this month — grouped by institution ─────────────
    # Each dict maps {institution_id: count} using patient__institution_id path
    # O(5) queries total regardless of institution count — scalable.
    from patients.models import (
        GMAssessment, HINEAssessment, CDICRecord,
        GeneralPaediatricAssessment, DevelopmentalAssessment
    )

    def _assessment_counts(model):
        """Return {institution_id: count} dict for the current month."""
        return dict(
            model.objects.filter(created_at__gte=month_start)
            .values('patient__institution_id')
            .annotate(count=Count('id'))
            .values_list('patient__institution_id', 'count')
        )

    gma_counts  = _assessment_counts(GMAssessment)
    hine_counts = _assessment_counts(HINEAssessment)
    cdic_counts = _assessment_counts(CDICRecord)
    gpa_counts  = _assessment_counts(GeneralPaediatricAssessment)
    da_counts   = _assessment_counts(DevelopmentalAssessment)

    # ── Build per-institution card data ────────────────────────────────────
    institution_data = []
    for inst in institutions:
        inst_id = inst.pk
        a_gma  = gma_counts.get(inst_id, 0)
        a_hine = hine_counts.get(inst_id, 0)
        a_cdic = cdic_counts.get(inst_id, 0)
        a_gpa  = gpa_counts.get(inst_id, 0)
        a_da   = da_counts.get(inst_id, 0)
        total_assessments = a_gma + a_hine + a_cdic + a_gpa + a_da

        institution_data.append({
            'institution': inst,
            'user_count': inst.user_count,
            'patient_count': inst.patient_count,
            'assessment_counts': {
                'gma': a_gma,
                'hine': a_hine,
                'cdic': a_cdic,
                'gpa': a_gpa,
                'da': a_da,
                'total': total_assessments,
            },
            # STUB: ReferralSent/ReferralReceived not yet available (Story 4.1).
            'referral_counts': {
                'sent': 0,
                'received': 0,
                'pending': 0,
                'closed': 0,
            },
        })

    # ── Recent events: institution onboardings (newest first) ─────────────
    recent_institutions = Institution.objects.select_related(
        'created_by'
    ).order_by('-created_at')[:10]

    # ── Platform-wide summary totals ─────────────────────────────────────
    total_institutions = len(institution_data)
    total_patients = sum(d['patient_count'] for d in institution_data)
    total_users = sum(d['user_count'] for d in institution_data)
    total_assessments_this_month = sum(
        d['assessment_counts']['total'] for d in institution_data
    )

    logger.info(
        "SUPERADMIN '%s' viewed aggregate analytics dashboard (%d institutions)",
        request.user.username, total_institutions
    )

    return render(request, 'institution/superadmin_dashboard.html', {
        'institution_data': institution_data,
        'recent_institutions': recent_institutions,
        'month_name': now.strftime('%B %Y'),
        'total_institutions': total_institutions,
        'total_patients': total_patients,
        'total_users': total_users,
        'total_assessments_this_month': total_assessments_this_month,
    })


# ─────────────────────────────────────────────────────────────────────────────
# Story 2.5 — Cross-Institution Aggregate Reports
# ─────────────────────────────────────────────────────────────────────────────

@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(
    redirect_url='institution:institution-selector',
    error_message='Failed to generate report. Please try again.'
)
def superadmin_reports(request):
    """
    Cross-institution aggregate report export — three scopes (FR54):
    1. per_institution  — one institution's full data (Excel)
    2. cross_institution — all institutions aggregate (Excel)

    SUPERADMIN only.

    GET:  Render scope selector form.
    POST: Generate and stream the export.
    """
    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.SUPERADMIN:
        return redirect('manage-patients')

    institutions = Institution.objects.order_by('name')

    if request.method == 'POST':
        scope = request.POST.get('scope', '')
        institution_id = request.POST.get('institution_id', '')

        # ── Validate scope ─────────────────────────────────────────────
        valid_scopes = ('per_institution', 'cross_institution')
        if scope not in valid_scopes:
            messages.error(request, "Invalid report scope selected.")
            return render(request, 'institution/superadmin_reports.html', {
                'institutions': institutions,
            })

        if scope == 'per_institution' and not institution_id:
            messages.error(request, "Please select a target institution for per-institution export.")
            return render(request, 'institution/superadmin_reports.html', {
                'institutions': institutions,
            })

        # ADV-33: the workbook is built by a detached process, not in this request.
        from reports.utils import export_jobs
        try:
            params = {}
            if scope == 'per_institution':
                target_institution = get_object_or_404(Institution, pk=institution_id)
                params['institution_id'] = target_institution.pk
            if not request.session.session_key:
                request.session.create()
            job_id = export_jobs.create_job(
                scope, request.user.pk, request.session.session_key, params,
            )
            export_jobs.launch(job_id)
            logger.info(
                "SUPERADMIN '%s' queued %s report (job %s)", request.user.username, scope, job_id,
            )
            return redirect('institution:superadmin-export-status', job_id=job_id)

        except Http404:
            raise
        except Exception as e:
            logger.error(
                "Report generation failed for SUPERADMIN '%s', scope='%s': %s",
                request.user.username, scope, str(e)
            )
            messages.error(request, "Report generation failed. Please try again or contact support.")

    return render(request, 'institution/superadmin_reports.html', {
        'institutions': institutions,
    })


# ─────────────────────────────────────────────────────────────────────────────
# Story 2.6 — Patient Move Between Institutions
# ─────────────────────────────────────────────────────────────────────────────

_MOVE_IDENTIFIER_FIELDS = (
    ('bht', 'BHT'), ('nnc_no', 'NNC number'), ('ptc_no', 'PTC number'),
    ('pc_no', 'PC number'), ('pin', 'PIN'),
)


def _get_move_impact(patient):
    """Return impact preview dict for moving this patient. Lazy imports for circular safety."""
    from patients.models import (
        GMAssessment, HINEAssessment, CDICRecord,
        GeneralPaediatricAssessment, DevelopmentalAssessment,
    )
    from video.models import Video

    gma_count  = GMAssessment.objects.filter(patient=patient).count()
    hine_count = HINEAssessment.objects.filter(patient=patient).count()
    cdic_count = CDICRecord.objects.filter(patient=patient).count()
    gpa_count  = GeneralPaediatricAssessment.objects.filter(patient=patient).count()
    da_count   = DevelopmentalAssessment.objects.filter(patient=patient).count()
    video_count = Video.objects.filter(patient=patient).count()

    # Attachment — check actual model name from patients app
    attachment_count = 0
    try:
        from patients.models import Attachment
        attachment_count = Attachment.objects.filter(patient=patient).count()
    except (ImportError, AttributeError):
        pass

    # Open referrals — only if referral app exists (Story 4.1 prerequisite)
    open_referral_count = 0
    try:
        from referral.models import ReferralSent
        from ndas.custom_codes.choice import ReferralStatus
        open_referral_count = ReferralSent.objects.filter(
            patient=patient, status__in=[ReferralStatus.PENDING, ReferralStatus.REPLIED]
        ).count()
    except (ImportError, AttributeError):
        pass

    return {
        'gma_count': gma_count,
        'hine_count': hine_count,
        'cdic_count': cdic_count,
        'gpa_count': gpa_count,
        'da_count': da_count,
        'video_count': video_count,
        'attachment_count': attachment_count,
        'open_referral_count': open_referral_count,
        'total_assessments': gma_count + hine_count + cdic_count + gpa_count + da_count,
    }


@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(
    redirect_url='manage-patients',
    error_message='Patient move failed. Please try again.'
)
def superadmin_patient_move(request, patient_id):
    """
    Multi-step patient move between institutions (FR55).

    Step 1 (GET):         Show impact preview + destination selector
    Step 2 (POST confirm): Show name-confirmation form
    Step 3 (POST execute): Execute atomic move, including the patient's files

    SUPERADMIN only. The destination must be an active institution other than
    the patient's own.
    """
    from patients.models import Patient as PatientModel
    from institution.media_move import PatientMediaMove
    from institution.models import PatientMoveLog

    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.SUPERADMIN:
        return redirect('manage-patients')

    # Intentional: SUPERADMIN crosses institution boundaries — no for_institution() scope.
    # This is the only view permitted to fetch patients outside their institution context.
    patient = get_object_or_404(PatientModel, id=patient_id)
    source_institution = patient.institution
    all_institutions = Institution.objects.filter(is_active=True).exclude(
        pk=source_institution.pk if source_institution else None
    ).order_by('name')

    step = request.POST.get('step', 'preview') if request.method == 'POST' else 'preview'

    # ── Step: preview (GET) ──────────────────────────────────────────────
    if request.method == 'GET' or step == 'preview':
        impact = _get_move_impact(patient)
        return render(request, 'institution/superadmin_patient_move.html', {
            'patient': patient,
            'source_institution': source_institution,
            'all_institutions': all_institutions,
            'impact': impact,
            'step': 'preview',
        })

    if step not in ('confirm', 'execute'):
        return redirect('manage-patients')

    destination_id = request.POST.get('destination_institution_id', '')
    destination = (
        all_institutions.filter(pk=destination_id).first()
        if destination_id.isdecimal() else None
    )
    if destination is None:
        messages.error(
            request,
            "Choose an active institution other than the patient's current one."
        )
        return redirect('institution:superadmin-patient-move', patient_id=patient.id)

    # Identifiers are unique per institution: refuse a move the database would reject.
    clashes = [
        label for field, label in _MOVE_IDENTIFIER_FIELDS
        if getattr(patient, field)
        and PatientModel._base_manager.filter(
            institution=destination, **{field: getattr(patient, field)}
        ).exclude(pk=patient.pk).exists()
    ]
    if clashes:
        messages.error(
            request,
            f"Cannot move this patient: {destination.name} already has a patient with the "
            f"same {', '.join(clashes)}. Correct the number first."
        )
        return redirect('institution:superadmin-patient-move', patient_id=patient.id)

    # ── Step: confirm (POST, step=confirm) ───────────────────────────────
    if step == 'confirm':
        impact = _get_move_impact(patient)
        return render(request, 'institution/superadmin_patient_move.html', {
            'patient': patient,
            'source_institution': source_institution,
            'destination_institution': destination,
            'impact': impact,
            'step': 'confirm',
        })

    # ── Step: execute (POST, step=execute) ───────────────────────────────
    if step == 'execute':
        institution_name_confirm = request.POST.get('institution_name_confirm', '').strip()

        if institution_name_confirm != destination.name:
            messages.error(
                request,
                f"Institution name does not match. Expected: '{destination.name}'. "
                "Please type the exact destination institution name."
            )
            impact = _get_move_impact(patient)
            return render(request, 'institution/superadmin_patient_move.html', {
                'patient': patient,
                'source_institution': source_institution,
                'destination_institution': destination,
                'impact': impact,
                'step': 'confirm',
                'name_mismatch_error': True,
            })

        # ── Atomic move ────────────────────────────────────────────────
        media_move = PatientMediaMove(patient, destination)
        try:
            with transaction.atomic():
                # Registered first, so it runs before any other commit hook
                transaction.on_commit(media_move.remove_originals)

                patient.institution = destination
                patient.save(update_fields=['institution', 'updated_at'])

                # Re-home the files: media access is decided by the slug in the path
                media_move.apply()

                # Create audit log record scoped to SOURCE institution
                PatientMoveLog.objects.create(
                    patient=patient,
                    from_institution=source_institution,
                    to_institution=destination,
                    moved_by=request.user,
                    added_by=request.user,
                    last_edit_by=request.user,
                    notes=f"Patient moved by SUPERADMIN '{request.user.username}'"
                )
                # Create audit log record scoped to DESTINATION institution
                PatientMoveLog.objects.create(
                    patient=patient,
                    from_institution=source_institution,
                    to_institution=destination,
                    moved_by=request.user,
                    added_by=request.user,
                    last_edit_by=request.user,
                    notes=f"Patient received from '{source_institution.name if source_institution else '?'}' by SUPERADMIN '{request.user.username}'"
                )

                # ── Notification stub (Story 5.1 prerequisite) ──────────────
                # TODO (Story 5.1): Create Notification records for both institution admins
        except BaseException:
            media_move.undo()
            raise

        logger.info(
            "SUPERADMIN '%s' moved patient %d from '%s' to '%s'",
            request.user.username, patient_id,
            source_institution.name if source_institution else '?',
            destination.name,
        )
        messages.success(
            request,
            f"Patient '{patient.baby_name}' successfully moved to '{destination.name}'."
        )
        if media_move.missing:
            messages.warning(
                request,
                f"{len(media_move.missing)} file(s) of this patient are missing on disk "
                f"and were not moved: {', '.join(media_move.missing)}"
            )
        if media_move.not_removed:
            messages.warning(
                request,
                "These original files could not be removed and may still be reachable "
                f"by the previous institution: {', '.join(media_move.not_removed)}"
            )
        # Not the patient's page: the active institution is still the source,
        # which can no longer open this patient.
        return redirect('manage-patients')


# ─────────────────────────────────────────────────────────────────────────────
# Story 3.1 — Institution Admin Dashboard
# ─────────────────────────────────────────────────────────────────────────────

@login_required(login_url="user-login")
@require_GET
@handle_view_errors(
    redirect_url='home',
    error_message='Dashboard failed to load. Please try again.'
)
def institution_admin_dashboard(request):
    """
    Institution admin role dashboard — 4 quadrants (FR56).

    ADMIN only. Redirects:
      USER       → 'home'
      SUPERADMIN → 'institution:superadmin-dashboard'
    """
    from django.db.models import Q

    user_type = getattr(request.user, 'user_type', None)
    if user_type == UserType.SUPERADMIN:
        return redirect('institution:superadmin-dashboard')
    if user_type != UserType.ADMIN:
        return redirect('home')

    institution = _get_admin_institution(request)
    if institution is None:
        return redirect('home')
    month_start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # ── Quadrant 1: Patient stats ─────────────────────────────────────────
    from patients.models import Patient
    # `institution` is never None here -- the redirect above already handled that case.
    patient_qs = Patient.objects.for_institution(institution)
    total_patients = patient_qs.count()

    # ── Quadrant 2: Assessment activity (current month) ───────────────────
    from patients.models import (
        GMAssessment, HINEAssessment, CDICRecord,
        GeneralPaediatricAssessment, DevelopmentalAssessment,
    )

    def _count_this_month(model):
        return model.objects.filter(
            patient__institution=institution,
            created_at__gte=month_start,
        ).count()

    assessment_counts = {
        'gma':  _count_this_month(GMAssessment),
        'hine': _count_this_month(HINEAssessment),
        'cdic': _count_this_month(CDICRecord),
        'gpa':  _count_this_month(GeneralPaediatricAssessment),
        'da':   _count_this_month(DevelopmentalAssessment),
    }
    assessment_counts['total'] = sum(assessment_counts.values())

    # ── Quadrant 3: Referral activity (stub until Story 4.1) ──────────────
    referral_stats = {'sent': 0, 'received': 0, 'pending': 0, 'closed': 0}
    try:
        from referral.models import ReferralSent, ReferralReceived
        from ndas.custom_codes.choice import ReferralStatus
        referral_stats['sent']     = ReferralSent.objects.filter(from_institution=institution).count()
        referral_stats['received'] = ReferralReceived.objects.filter(to_institution=institution).count()
        referral_stats['pending']  = ReferralSent.objects.filter(from_institution=institution, status=ReferralStatus.PENDING).count()
        referral_stats['closed']   = ReferralSent.objects.filter(from_institution=institution, status=ReferralStatus.CLOSED).count()
    except ImportError:
        pass

    # ── Quadrant 4: Team activity ─────────────────────────────────────────
    total_users = User.objects.filter(institution=institution, is_active=True).count()
    # `institution` is never None here -- the redirect above already handled that case.
    recent_registrations = Patient.objects.for_institution(institution).order_by('-created_at')[:5]

    context = {
        'institution': institution,
        'total_patients': total_patients,
        'assessment_counts': assessment_counts,
        'referral_stats': referral_stats,
        'total_users': total_users,
        'recent_registrations': recent_registrations,
        'month_start': month_start,
    }
    return render(request, 'institution/admin_dashboard.html', context)


# ─────────────────────────────────────────────────────────────────────────────
# Story 3.2 — Clinician Account Management
# ─────────────────────────────────────────────────────────────────────────────

def _get_admin_institution(request):
    """
    Resolve institution for ADMIN views.

    The fallback is for MULTI_INSTITUTION_ENABLED=False, when the middleware
    sets no request.institution, and for a super admin who has selected none.
    """
    return getattr(request, 'institution', None) or getattr(request.user, 'institution', None)


@login_required(login_url="user-login")
@require_GET
@handle_view_errors(redirect_url='home', error_message='Failed to load clinician list.')
def institution_clinician_list(request):
    """
    Institution admin: view all clinicians in own institution (FR57).
    ADMIN only.
    """
    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.ADMIN:
        return redirect('home')

    institution = _get_admin_institution(request)
    if institution is None:
        return redirect('home')

    clinicians = (
        User.objects
        .filter(institution=institution, user_type=UserType.USER)  # H1: only USER-type; toggle_status enforces this too
        .order_by('last_name', 'first_name')
        .select_related('institution')
    )
    return render(request, 'institution/clinician_list.html', {
        'clinicians': clinicians,
        'institution': institution,
    })


@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(
    redirect_url='institution:institution-clinician-list',
    error_message='Failed to create clinician.'
)
def institution_clinician_add(request):
    """
    Institution admin: create a new USER-type clinician (FR57).
    ADMIN only.
    """
    from institution.forms import InstitutionClinicianForm

    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.ADMIN:
        return redirect('home')

    institution = _get_admin_institution(request)
    if institution is None:
        return redirect('home')

    if request.method == 'POST':
        form = InstitutionClinicianForm(request.POST)
        if form.is_valid():
            new_user = form.save(institution=institution)
            logger.info(
                "ADMIN '%s' created clinician '%s' in institution '%s'",
                request.user.username, new_user.username, institution.name,
            )
            messages.success(
                request,
                f"Clinician account for '{new_user.get_full_name()}' created successfully."
            )
            request_email_verification(request, new_user)
            return redirect('institution:institution-clinician-list')
    else:
        form = InstitutionClinicianForm()

    return render(request, 'institution/clinician_add.html', {
        'form': form,
        'institution': institution,
    })


@login_required(login_url="user-login")
@require_POST
@ratelimit(key='user_or_ip', rate='5/m')
@handle_view_errors(
    redirect_url='institution:institution-clinician-list',
    error_message='Failed to update clinician status.'
)
def institution_clinician_toggle_status(request, user_id):
    """
    Institution admin: activate or deactivate a clinician account (FR57).
    ADMIN only. Operates only on USER-type accounts within own institution.
    AC #2: deactivated clinician cannot authenticate; records remain intact.
    """
    user_type = getattr(request.user, 'user_type', None)
    if user_type != UserType.ADMIN:
        return redirect('home')

    institution = _get_admin_institution(request)
    if institution is None:
        return redirect('home')

    target_user = get_object_or_404(
        User,
        id=user_id,
        institution=institution,
        user_type=UserType.USER,  # AC #3: admins can only manage USER accounts
    )

    # Prevent self-deactivation
    if target_user == request.user:
        messages.error(request, "You cannot deactivate your own account.")
        return redirect('institution:institution-clinician-list')

    target_user.is_active = not target_user.is_active
    target_user.save(update_fields=['is_active', 'updated_at'])

    action = "activated" if target_user.is_active else "deactivated"
    logger.info(
        "ADMIN '%s' %s clinician '%s' in institution '%s'",
        request.user.username, action, target_user.username, institution.name,
    )
    messages.success(request, f"Account '{target_user.get_full_name()}' has been {action}.")
    return redirect('institution:institution-clinician-list')


# ─────────────────────────────────────────────────────────────────────────────
# Story 3.3 — Institution Branding Setup
# ─────────────────────────────────────────────────────────────────────────────

@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m')
@handle_view_errors(redirect_url='home', error_message='Failed to save institution settings.')
def institution_settings(request):
    """
    Institution admin: upload logo + manage display settings (FR58).
    ADMIN only (or SUPERADMIN viewing institution context).
    """
    from institution.forms import InstitutionSettingsForm

    user_type = getattr(request.user, 'user_type', None)
    if user_type not in (UserType.ADMIN, UserType.SUPERADMIN):
        return redirect('home')

    institution = _get_admin_institution(request)
    if institution is None:
        return redirect('home')

    if request.method == 'POST':
        form = InstitutionSettingsForm(request.POST, request.FILES, instance=institution)
        if form.is_valid():
            form.instance.last_edit_by = request.user
            form.save()
            logger.info(
                "User '%s' updated settings for institution '%s'",
                request.user.username, institution.name,
            )
            messages.success(request, "Institution settings saved successfully.")
            return redirect('institution:institution-settings')
    else:
        form = InstitutionSettingsForm(instance=institution)

    return render(request, 'institution/settings.html', {
        'form': form,
        'institution': institution,
    })


# ─────────────────────────────────────────────────────────────────────────────
# Protected Media View (existing — Story 1.5)
# ─────────────────────────────────────────────────────────────────────────────

# Folders partitioned by institution: "{slug}/videos/...", "{slug}/attachments/..."
# and "{slug}/logo/..." (see the get_institution_*_path upload callables).
PARTITIONED_MEDIA_FOLDERS = ('videos', 'attachments', 'logo')

# Images every logged-in user may see. Each prefix must end with '/'.
# 'institution_logos/' is where logos were stored before they were partitioned.
SHARED_MEDIA_PREFIXES = (
    'profile_pictures/',
    'developer_logos/',
    'tutorials/',
    'institution_logos/',
    'reports/logos/',
)


def _can_access_media(user, institution, path):
    """
    Return True only if `path` is positively authorized for `user`.

    Anything that matches no institution partition, shared folder or in-scope
    Video/Attachment record is denied.
    """
    from patients.models import Attachment
    from video.models import Video

    # Reject unsafe paths rather than normalizing them: no legitimate media URL
    # needs it, and our normalization could disagree with Django's or Nginx's.
    parts = path.split('/')
    if '\\' in path or '\0' in path or any(part in ('', '.', '..') for part in parts):
        return False

    is_superadmin = getattr(user, 'user_type', UserType.USER) == UserType.SUPERADMIN

    # Checked before the shared folders, so an institution whose slug equals a
    # shared folder name stays protected. Folder names compare
    # case-insensitively because NTFS resolves paths that way.
    if (
        len(parts) >= 3
        and parts[0] != 'pending'
        and parts[1].lower() in PARTITIONED_MEDIA_FOLDERS
    ):
        return is_superadmin or (institution is not None and institution.slug == parts[0])

    if path.startswith(SHARED_MEDIA_PREFIXES):
        return True

    # 'pending/' (uploaded before the patient had an institution) and
    # pre-partition uploads carry no institution in the path, so the owning
    # record decides. Scoped like the record lists: a superadmin sees every
    # record, and so does a user without an institution, who gets here only
    # with MULTI_INSTITUTION_ENABLED=False or as a superuser.
    scope = {}
    if not is_superadmin and institution is not None:
        scope['patient__institution'] = institution
    return (
        Video.objects.filter(video_file=path, **scope).exists()
        or Attachment.objects.filter(attachment=path, **scope).exists()
    )


@login_required(login_url="user-login")
def protected_media_view(request, path):
    """
    Serve media files, denying by default.

    A path is served only if _can_access_media() can positively authorize it:
    - {slug}/videos|attachments|logo/: the owning institution's users, and
      SUPERADMIN for any institution.
    - Shared image folders (SHARED_MEDIA_PREFIXES): any logged-in user.
    - Anything else (pending/ and pre-partition uploads): users who can see
      the Video or Attachment record that holds exactly this name.

    Users with a deactivated or no institution get 403 for every path, and an
    attachment marked infected gets 403 for every user.

    Everything else gets 403 without touching the file. Generated reports are
    not stored under MEDIA_ROOT at all (see reports/utils/storage.py).

    After the authorization check, settings.MEDIA_SERVE_MODE decides who sends
    the bytes. 'django' (the default) streams the file from here, on any web
    server. 'x-accel' hands it to Nginx via X-Accel-Redirect (see DEPLOYMENT.md
    §2.6 for the required 'internal' Nginx location). Either way every /media/
    request passes through the check below. Nginx must NEVER `alias` /media/
    straight to disk: that bypasses this view, and with it all institution
    isolation, entirely.
    """
    from patients.models import Attachment

    # request.institution is not populated here: InstitutionContextMiddleware
    # exempts '/media/' from context resolution (to avoid running the
    # subscription check, which can log the user out, on asset requests like
    # <img> tags). So the institution access check runs here, as a 403 that keeps
    # the session, and the user's own institution is read directly.
    if get_access_denial_message(request.user) is not None:
        return HttpResponseForbidden("Access denied: your account has no active institution.")

    _inst = getattr(request, 'institution', None) or getattr(request.user, 'institution', None)

    if not _can_access_media(request.user, _inst, path):
        return HttpResponseForbidden("Access denied: you are not authorized to view this file.")

    # The pages hide links to these (Attachment.is_safe_to_view); this stops old links.
    if Attachment.objects.filter(attachment=path, scan_result='infected').exists():
        return HttpResponseForbidden("Access denied: this file was flagged as potentially harmful.")

    if settings.MEDIA_SERVE_MODE != 'x-accel':
        response = serve_media_file(request, path)
    else:
        # Authorization already passed above. Delegate the actual file transfer to
        # Nginx's internal 'x-accel-media' location, which is unreachable from
        # outside except via this header. Nginx then handles Range requests itself
        # and no Django worker is held for the length of the transfer.
        content_type, _encoding = mimetypes.guess_type(path)
        response = HttpResponse(content_type=content_type or 'application/octet-stream')
        response['X-Accel-Redirect'] = f'/x-accel-media/{quote(path)}'
        response['Content-Disposition'] = 'inline'
        # Nginx passes this on. Without it browsers may reuse a file without asking,
        # so without the checks above. Not for video ranges: see serve_media_file.
        if 'Range' not in request.headers:
            response['Cache-Control'] = 'private, no-cache'

    # The attachment page previews PDFs in an iframe. Everything else keeps the
    # site-wide X_FRAME_OPTIONS (XFrameOptionsMiddleware leaves a set header alone).
    # Decided by the path, not the response: a 304 has no Content-Type, and its
    # headers replace the ones the browser cached with the PDF.
    # In 'x-accel' mode Nginx sends its own headers, not these, unless its config
    # copies them (DEPLOYMENT.md §2.6 does).
    if mimetypes.guess_type(path) == ('application/pdf', None):
        response['X-Frame-Options'] = 'SAMEORIGIN'
    return response
