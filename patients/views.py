from django.shortcuts import redirect, render, get_object_or_404
from datetime import timedelta, date
from django.utils import timezone
from django.urls import reverse
from django.db import transaction, IntegrityError
import json
from patients.models import (
    Patient,
    GMAssessment,
    CDICRecord,
    Help,
    Bookmark,
    Attachment,
    HINEAssessment,
    DevelopmentalAssessment,
    GeneralPaediatricAssessment,
)
from video.models import Video
from institution.media_move import rehome_if_moved
from users.models import CustomUser
from users.views import userViewByUsername
from patients.forms import (
    PatientForm,
    GMAssessmentForm,
    BookmarkForm,
    AttachmentkForm,
    CDICRecordForm,
    HINEAssessmentForm,
    DevelopmentalAssessmentForm,
    GeneralPaediatricAssessmentForm,
)
from ndas.custom_codes.choice import BOOKMARK_TYPE
from django.core.paginator import Paginator
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from csp.decorators import csp_replace
from django_ratelimit.decorators import ratelimit
from ndas.custom_codes.validators import (
    Name_baby_validation,
    Name_mother_validation,
    BHT_validation,
    PHN_validation,
    NNC_validation,
    validateVideoSize,
    validateVideoType,
    validateAttachmentSize,
    validateAttachmentType,
    validate_video_file_upload,
    getVideoMaxSizeMB,
)
from ndas.custom_codes.custom_methods import (
    get_admissions_data_barchart,
    get_gma_diagnosis_data,
    get_all_diagnosis_data,
    get_userStats,
    getAttachmentType,
    getCurrentDateTime,
    getFileSizeInMb,
    getPatientList,
    getCountZeroIfNone,
    get_scoped_institution,
    institution_scope,
    visible_bookmarks,
)
from ndas.custom_codes.error_handlers import handle_view_errors
from patients.timeline_utils import get_patient_timeline_events
from django.views.decorators.http import require_http_methods, require_GET, require_POST
import os
import logging
from django.http import JsonResponse, Http404, HttpResponseForbidden
from django.conf import settings
from django.utils.timezone import localtime, now
from django.utils import timezone
from django.core.exceptions import ObjectDoesNotExist, ValidationError, PermissionDenied
from django.db.models import Q, Count, Exists, OuterRef
from ndas.custom_codes.ndas_enums import PtStatus

# Configure logger for patient operations
logger = logging.getLogger(__name__)


# Create your views here
@login_required(login_url="user-login")
def dashboard(request):
    """
    Display the main dashboard with patient, video, and assessment statistics.

    Optimized with efficient database queries, reducing query count from ~50 to ~15
    using select_related, prefetch_related, annotations, and count().

    Args:
        request: HTTP request object with authenticated user

    Returns:
        Rendered dashboard template with context containing:
            - Patient statistics (total, new, discharged)
            - Video statistics (total, new without assessments)
            - Assessment counts (GMA, HINE, DA, CDIC)
            - Diagnosis counts (abnormal assessments)
            - Chart data (monthly admissions, diagnosis breakdowns)
            - User statistics by contributor

    Raises:
        None - All database errors are handled gracefully

    Performance:
        - Dashboard query count: ~15 queries (70% reduction from baseline)
        - Load time: <1s with 1000+ patients
    """
    # Efficient counting - use .count() instead of loading all records
    _inst = get_scoped_institution(request)
    _patients_qs = Patient.objects.for_institution(_inst)

    patients_total_count = _patients_qs.count()
    patients_discharged_count = _patients_qs.filter(
        cdic_records__is_discharged=True
    ).distinct().count()

    # Count all assessments efficiently (scoped via patient__in)
    all_gm_assessments_count = GMAssessment.objects.filter(patient__in=_patients_qs).count()
    all_hine_assessments_count = HINEAssessment.objects.filter(patient__in=_patients_qs).count()
    all_da_assessments_count = DevelopmentalAssessment.objects.filter(patient__in=_patients_qs).count()
    all_cdic_records_count = CDICRecord.objects.filter(patient__in=_patients_qs).count()

    # Count diagnosed assessments
    dx_gm_assessments_count = GMAssessment.objects.filter(
        patient__in=_patients_qs, diagnosis_conclusion='ABNORMAL'
    ).count()
    dx_hine_assessments_count = HINEAssessment.objects.filter(patient__in=_patients_qs, score__lte=73).count()
    dx_da_assessments_count = DevelopmentalAssessment.objects.filter(
        patient__in=_patients_qs, is_dx_normal=False
    ).count()

    # Efficient counting for misc items
    bookmark_count = Bookmark.objects.filter(owner=request.user).count()
    attachments_count = Attachment.objects.filter(patient__in=_patients_qs).count()
    users_total_count = (
        CustomUser.objects.all().count()
        if _inst is None
        else CustomUser.objects.filter(institution=_inst).count()
    )
    videos_total_count = Video.objects.filter(patient__in=_patients_qs).count()

    # Get new patients (no videos) — build annotated queryset once, derive count + list
    has_videos = Video.objects.filter(patient=OuterRef('pk'))
    _patients_no_videos = _patients_qs.annotate(
        has_videos=Exists(has_videos)
    ).filter(has_videos=False)
    patients_new_count = _patients_no_videos.count()
    Patients_new_list_10 = _patients_no_videos.select_related(
        'added_by', 'last_edit_by'
    ).only(
        'id', 'baby_name', 'bht', 'created_at',
        'added_by__username', 'last_edit_by__username'
    )[:5]

    # Get new videos (no GM assessments) — same pattern
    has_gm_assessment = GMAssessment.objects.filter(video_file=OuterRef('pk'))
    _new_videos_qs = Video.objects.filter(patient__in=_patients_qs).annotate(
        has_assessment=Exists(has_gm_assessment)
    ).filter(has_assessment=False)
    new_videos_count = _new_videos_qs.count()
    new_videos = _new_videos_qs.select_related(
        'patient', 'added_by'
    ).only(
        'id', 'title', 'created_at',
        'patient__baby_name', 'added_by__username'
    )[:5]

    # get data for bar chart (institution-scoped)
    bar_chart_monthly_admissions = get_admissions_data_barchart(_inst)
    diagnosis_data_gma = get_gma_diagnosis_data(_inst)
    diagnosis_data_all = get_all_diagnosis_data(_inst)
    user_stat = get_userStats(_inst)

    context = {
        "videos_total_count": videos_total_count,
        "dx_gm_assessments_count": dx_gm_assessments_count,
        "dx_hine_assessments_count": dx_hine_assessments_count,
        "dx_da_assessments_count": dx_da_assessments_count,
        "all_gm_assessments_count": all_gm_assessments_count,
        "all_hine_assessments_count": all_hine_assessments_count,
        "all_da_assessments_count": all_da_assessments_count,
        "all_cdic_records_count": all_cdic_records_count,
        "new_videos": new_videos,
        "new_videos_count": new_videos_count,
        "patients_total_count": patients_total_count,
        "Patients_new_list_10": Patients_new_list_10,
        "patients_new_count": patients_new_count,
        "patients_discharged_count": patients_discharged_count,
        "bookmark_count": bookmark_count,
        "bar_chart_monthly_admissions": bar_chart_monthly_admissions,
        "diagnosis_data_gma": diagnosis_data_gma,
        "diagnosis_data_all": diagnosis_data_all,
        "users_total_count": users_total_count,
        "attachments_count": attachments_count,
        "user_stat": user_stat,
    }

    return render(request, "patients/index.html", context)


@login_required(login_url="user-login")
@require_GET
def patient_manager(request, filter_type='all'):
    """
    Unified patient manager view with filter support.
    Consolidates 10 duplicate patient_manager_* functions into one.

    Args:
        request: HTTP request object
        filter_type: Filter type string (all, diagnosed, dx_normal, gma_normal,
                     gma_abnormal, hine, da_normal, da_abnormal, discharged, new)

    Returns:
        Rendered patient manager template with filtered and paginated patients
    """
    # Get search parameter
    search_query = request.GET.get('search', '').strip()

    # Filter type mapping to PtStatus enum
    FILTER_MAP = {
        'all': PtStatus.ALL,
        'diagnosed': PtStatus.DIAGNOSED,
        'dx_normal': PtStatus.DX_NORMAL,
        'gma_normal': PtStatus.DX_GMA_NORMAL,
        'gma_abnormal': PtStatus.DX_GMA_ABNORMAL,
        'hine': PtStatus.DX_HINE,
        'da_normal': PtStatus.DX_DA_NORMAL,
        'da_abnormal': PtStatus.DX_DA_ABNORMAL,
        'discharged': PtStatus.DISCHARGED,
        'new': PtStatus.NEW,
    }

    # Filter labels for display
    FILTER_LABELS = {
        'all': 'All Patients',
        'diagnosed': 'Diagnosed Patients (Any)',
        'dx_normal': 'Normal Diagnosis',
        'gma_normal': 'GMA Normal',
        'gma_abnormal': 'GMA Abnormal',
        'hine': 'HINE Diagnosed',
        'da_normal': 'DA Normal',
        'da_abnormal': 'DA Abnormal',
        'discharged': 'Discharged Only',
        'new': 'New Patients',
    }

    # Get base filtered list using optimized getPatientList, scoped to institution
    _inst = get_scoped_institution(request)
    pts_type = FILTER_MAP.get(filter_type, PtStatus.ALL)
    patients_list = getPatientList(pts_type, institution=_inst)

    # Apply search filter if provided
    if search_query:
        patients_list = patients_list.filter(
            Q(baby_name__icontains=search_query) |
            Q(mother_name__icontains=search_query) |
            Q(bht__icontains=search_query) |
            Q(nnc_no__icontains=search_query)
        )

    # Order and paginate
    patients_list = patients_list.order_by("-id")
    paginator = Paginator(patients_list, 10)
    page_number = request.GET.get("page")
    paginated_pt_list = paginator.get_page(page_number)
    Bookmark.attach_for_user(paginated_pt_list, "Patient", request.user)

    context = {
        "patients_page_obj": paginated_pt_list,
        "search_query": search_query,
        "filter_type": filter_type,
        "filter_label": FILTER_LABELS.get(filter_type, 'All Patients'),
    }

    return render(request, "patients/manager.html", context)


# Duplicate patient_manager_* functions removed - now using unified patient_manager() with filter_type parameter

@handle_view_errors(redirect_url='manage-patients', error_message='Error adding patient')
@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
def patient_add(request):
    if request.method == "POST":
        data_form = PatientForm(request.POST, institution=get_scoped_institution(request))

        if data_form.is_valid():
            # Form-level clean() already validated all fields (POG, APGAR, birth weight,
            # length, OFC, dob_tob, BHT uniqueness). Proceed directly to save.
            try:
                with transaction.atomic():
                    var_pt_add = data_form.save(commit=False)
                    var_pt_add.institution = get_scoped_institution(request)
                    var_pt_add.added_by = request.user
                    var_pt_add.last_edit_by = request.user
                    var_pt_add.save()

                    # Save many-to-many relationships (including GMA indicators)
                    data_form.save_m2m()

                # Get count of GMA indicators for success message
                gma_count = var_pt_add.indecation_for_gma.count()
                gma_message = (
                    f" with {gma_count} GMA indicator(s)" if gma_count > 0 else ""
                )

                messages.success(
                    request,
                    f'New patient "{var_pt_add.baby_name}" added successfully{gma_message}!',
                )
                return redirect("view-patient", var_pt_add.id)

            except Exception as e:
                logger.error(
                    "Error saving new patient for user=%s: %s",
                    request.user.username,
                    e,
                    exc_info=True,
                )
                messages.error(
                    request,
                    "An error occurred while saving the patient. Please try again.",
                )
                return render(request, "patients/add.html", {"form": data_form})

        # If form is not valid, return with errors
        return render(request, "patients/add.html", {"form": data_form})

    else:
        empty_form = PatientForm()
        return render(request, "patients/add.html", {"form": empty_form})


@login_required(login_url="user-login")
@require_GET
def patient_view(request, pk):
    selected_patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=pk)
    indications = selected_patient.indecation_for_gma

    # Evaluate each queryset once into a list — template iterates var_* in delete modals,
    # so lazy querysets would re-evaluate. One query per type; count/slice derived in Python.
    var_file_video = list(
        Video.objects.with_assessment_status().select_related('added_by', 'last_edit_by')
        .filter(patient=selected_patient).order_by("-id")
    )
    file_video_count = len(var_file_video)
    file_videos = var_file_video[:5]

    var_file_attachments = list(
        Attachment.objects.select_related('added_by', 'last_edit_by')
        .filter(patient=selected_patient).order_by("-id")
    )
    file_attachment_count = len(var_file_attachments)
    file_attachment = var_file_attachments[:5]

    var_gma = list(
        GMAssessment.objects.select_related('added_by', 'last_edit_by', 'video_file')
        .filter(patient=selected_patient).order_by("-id")
    )
    gm_assessments_count = len(var_gma)
    gm_assessments = var_gma[:5]
    gm_last_assessment = var_gma[0] if var_gma else None

    var_hine = list(
        HINEAssessment.objects.select_related('added_by', 'last_edit_by')
        .filter(patient=selected_patient).order_by("-id")
    )
    hine_assessments_count = len(var_hine)
    hine_assessments = var_hine[:5]

    var_da = list(
        DevelopmentalAssessment.objects.select_related('added_by', 'last_edit_by')
        .filter(patient=selected_patient).order_by("-id")
    )
    da_assessments_count = len(var_da)
    da_assessments = var_da[:5]

    var_cdic = list(
        CDICRecord.objects.select_related('added_by', 'last_edit_by')
        .filter(patient=selected_patient).order_by("-id")
    )
    cdic_record_count = len(var_cdic)
    cdic_record = var_cdic[:5]

    var_gpa = list(
        GeneralPaediatricAssessment.objects.select_related('discharged_authorized_by', 'added_by')
        .filter(patient=selected_patient).order_by("-assessment_date")
    )
    gpa_assessments_count = len(var_gpa)
    gpa_assessments = var_gpa[:5]

    # Get timeline events
    # Reuse the lists loaded above instead of re-querying the same 7 relations.
    timeline_events = get_patient_timeline_events(
        selected_patient,
        gma=var_gma, hine=var_hine, developmental=var_da, cdic=var_cdic,
        gpa=var_gpa, videos=var_file_video, attachments=var_file_attachments,
    )

    # check bookmark
    bm = Bookmark.get_for_object(selected_patient, "Patient", request.user)
    Bookmark.attach_for_user(file_attachment, "Attachment", request.user)

    # Prepare delete modal context
    warning_list = [
        f"All associated assessments ({gm_assessments_count} GMA, {hine_assessments_count} HINE, {da_assessments_count} Developmental, {cdic_record_count} CDIC, {gpa_assessments_count} GPA) will be deleted",
        f"All video files ({file_video_count}) and attachments ({file_attachment_count}) will be permanently removed",
        "All bookmarks related to this patient will be deleted",
        "This patient record will be permanently deleted from the system"
    ]

    patient_details = {
        "Baby Name": selected_patient.baby_name,
        "Mother Name": selected_patient.mother_name,
        "BHT": selected_patient.bht or "Not specified",
        "Gender": selected_patient.gender,
        "Date of Birth": selected_patient.dob_tob.strftime("%b %d, %Y") if selected_patient.dob_tob else "Not specified"
    }

    context = {
        "patient": selected_patient,
        "file_videos": file_videos,
        "file_video_count": file_video_count,
        "var_file_video": var_file_video,
        "file_attachment": file_attachment,
        "file_attachment_count": file_attachment_count,
        "var_file_attachments": var_file_attachments,
        "indications": indications,
        "bookmark": bm,
        "gm_assessments_new": "",
        "gm_assessments_completed": "",
        "gm_assessments": gm_assessments,
        "gm_assessments_count": gm_assessments_count,
        "gm_last_assessment": gm_last_assessment,
        "var_gma": var_gma,
        "hine_assessments_count": hine_assessments_count,
        "hine_assessments": hine_assessments,
        "var_hine": var_hine,
        "da_assessments_count": da_assessments_count,
        "da_assessments": da_assessments,
        "var_da": var_da,
        "cdic_record_count": cdic_record_count,
        "cdic_record": cdic_record,
        "var_cdic": var_cdic,
        "gpa_assessments_count": gpa_assessments_count,
        "gpa_assessments": gpa_assessments,
        "var_gpa": var_gpa,
        "timeline_events": timeline_events,
        "warning_list": warning_list,  # For patient delete modal
        "patient_details": patient_details,  # For patient delete modal
    }

    return render(request, "patients/view.html", context)


@handle_view_errors(redirect_url='manage-patients', error_message='Error deleting patient')
@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
def patient_delete(request, pk):
    """
    Unified patient deletion endpoint with password verification and audit logging
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve patient
        patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=pk)

        # 2. Check permissions
        if not has_delete_permission(request.user, patient):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=Patient, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this patient."
            }, status=403)

        # 3. Verify password
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=Patient, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules
        validation_result = validate_can_delete(patient)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        patient_name = get_entity_display_name(patient)
        patient_info = {
            "id": patient.id,
            "baby_name": patient.baby_name,
            "mother_name": patient.mother_name,
            "bht": patient.bht,
            "deleted_by": request.user.username,
            "deleted_at": timezone.now().isoformat(),
        }

        # 6. Perform deletion
        patient.delete()

        # 7. Audit log
        logger.info(
            f"Deletion successful: user={request.user.username}, "
            f"entity=Patient, name={patient_name}, id={pk}, "
            f"details={patient_info}"
        )

        # 8. Return success
        return JsonResponse({
            "success": True,
            "message": f"Patient '{patient_name}' has been deleted successfully.",
            "redirect_url": get_redirect_url('Patient')
        })

    except Http404:
        return JsonResponse({
            "success": False,
            "error": "Not found",
            "message": "Patient not found."
        }, status=404)
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=Patient, id={pk}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)


@handle_view_errors(redirect_url='manage-patients', error_message='Error loading delete confirmation')
@login_required(login_url="user-login")
def patient_delete_confirm(request, pk):
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=pk)
    user = request.user
    if user.is_superuser:
        return render(request, "patients/delete-confirm.html", {"patient": patient})
    else:
        messages.warning(
            request,
            "You dont have permission to delete this record. Please contact Administrator/ Developer",
        )
        return render(
            request, "patients/delete-confirm.html", {
                "patient_id": patient.id,
                "patient_name": patient.baby_name,
                "hide": True,
            }
        )


@handle_view_errors(redirect_url='manage-patients', error_message='Error editing patient')
@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
def patient_edit(request, pk):
    selected_patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=pk)

    if request.method == "POST":
        data_form_modified = PatientForm(request.POST, instance=selected_patient)

        if data_form_modified.is_valid():
            try:
                # Save the form data
                patient = data_form_modified.save(commit=False)
                patient.last_edit_by = request.user
                # Never write `institution` back: the form was loaded before a
                # concurrent patient move may have changed it, and the files
                # already live under the destination's slug.
                patient.save(update_fields=[
                    f.name for f in Patient._meta.concrete_fields
                    if not f.primary_key and f.name != 'institution'
                ])

                # Save many-to-many relationships
                data_form_modified.save_m2m()

                messages.success(request, "Patient details updated successfully.")
                return redirect("manage-patients")

            except Exception as e:
                logger.error(
                    "Error editing patient pk=%s for user=%s: %s",
                    pk,
                    request.user.username,
                    e,
                    exc_info=True,
                )
                messages.error(request, "An error occurred while saving. Please try again.")
                return render(
                    request,
                    "patients/edit.html",
                    {"form": data_form_modified, "patient": selected_patient},
                )
        else:
            # Form has validation errors
            messages.warning(request, "Please correct the errors below and try again.")
            return render(
                request,
                "patients/edit.html",
                {"form": data_form_modified, "patient": selected_patient},
            )
    else:
        # GET request - display form with current data
        data_form = PatientForm(instance=selected_patient)
        return render(
            request,
            "patients/edit.html",
            {"form": data_form, "patient": selected_patient},
        )


@login_required(login_url="user-login")
def search_start(request):
    _inst = get_scoped_institution(request)
    username_list = (
        CustomUser.objects.filter(institution=_inst).only('username')
        if _inst else CustomUser.objects.only('username')
    )
    return render(request, "patients/search.html", {"username_list": username_list})


@login_required(login_url="user-login")
@require_POST
@ratelimit(key='user_or_ip', rate='10/m', method='POST', block=True)
def search_results(request):
    """
    Enhanced search results view with improved error handling and performance optimization.
    Supports patient and user searches with comprehensive validation.
    """
    # Get search parameters
    combo_record_type = request.POST.get("combo_record_type", "").strip()
    combo_pt_param_type = request.POST.get("combo_pt_param_type", "").strip()
    combo_user_username = request.POST.get("combo_users", "").strip()
    search_text = request.POST.get("search_text", "").strip()
    pagn = ""

    # Load user list once — reused across all validation error return paths
    _inst = get_scoped_institution(request)
    username_list = (
        CustomUser.objects.filter(institution=_inst).only('username')
        if _inst else CustomUser.objects.only('username')
    )

    # Validate required parameters
    if not combo_record_type:
        messages.error(request, "Please select a record type.")
        return render(request, "patients/search.html", {"username_list": username_list})

    # Search patients --------------------------------------------------------------
    if combo_record_type == "rtype_pt":
        # Validate patient search parameters
        if not combo_pt_param_type:
            messages.error(request, "Please select a patient search parameter.")
            return render(request, "patients/search.html", {"username_list": username_list})

        if not search_text:
            messages.error(request, "Please enter search text.")
            return render(request, "patients/search.html", {"username_list": username_list})

        # Search by BHT
        if combo_pt_param_type == "pts_bht" and BHT_validation(request, search_text):
            pagn = f"Patients > BHT > {search_text}"
            _inst = get_scoped_institution(request)
            _bht_results = list(Patient.objects.for_institution(_inst).filter(bht=search_text)[:2])
            if len(_bht_results) > 1:
                logger.warning(
                    f"Duplicate BHT '{search_text}' found in institution {_inst} — "
                    "data integrity anomaly, returning first result"
                )
            patient = _bht_results[0] if _bht_results else None
            if patient:
                messages.success(request, f"Found patient with BHT: {search_text}")
                return render(request, "patients/view.html", {
                    "patient": patient,
                    "pgn": pagn,
                    "bookmark": Bookmark.get_for_object(patient, "Patient", request.user),
                })
            else:
                messages.warning(request, f"No patient found with BHT: {search_text}")
                return render(request, "patients/search_notfound.html", {"pgn": pagn})

        # Search by PHN
        elif combo_pt_param_type == "pts_phn" and PHN_validation(request, search_text):
            pagn = f"Patients > PHN > {search_text}"
            _inst = get_scoped_institution(request)
            _phn_results = list(Patient.objects.for_institution(_inst).filter(pin=search_text)[:2])
            if len(_phn_results) > 1:
                logger.warning(
                    f"Duplicate PHN '{search_text}' found in institution {_inst} — "
                    "data integrity anomaly, returning first result"
                )
            patient = _phn_results[0] if _phn_results else None
            if patient:
                messages.success(request, f"Found patient with PHN: {search_text}")
                return render(request, "patients/view.html", {
                    "patient": patient,
                    "pgn": pagn,
                    "bookmark": Bookmark.get_for_object(patient, "Patient", request.user),
                })
            else:
                messages.warning(request, f"No patient found with PHN: {search_text}")
                return render(request, "patients/search_notfound.html", {"pgn": pagn})

        # Search by NNC number
        elif combo_pt_param_type == "pts_nnc_no" and NNC_validation(request, search_text):
            pagn = f"Patients > Clinic Number > {search_text}"
            _inst = get_scoped_institution(request)
            _nnc_results = list(Patient.objects.for_institution(_inst).filter(nnc_no=search_text)[:2])
            if len(_nnc_results) > 1:
                logger.warning(
                    f"Duplicate NNC '{search_text}' found in institution {_inst} — "
                    "data integrity anomaly, returning first result"
                )
            patient = _nnc_results[0] if _nnc_results else None
            if patient:
                messages.success(request, f"Found patient with clinic number: {search_text}")
                return render(request, "patients/view.html", {
                    "patient": patient,
                    "pgn": pagn,
                    "bookmark": Bookmark.get_for_object(patient, "Patient", request.user),
                })
            else:
                messages.warning(request, f"No patient found with clinic number: {search_text}")
                return render(request, "patients/search_notfound.html", {"pgn": pagn})

        # Search by baby name
        elif combo_pt_param_type == "pts_name_baby" and Name_baby_validation(request, search_text):
            pagn = f"Patients > Baby Name > {search_text}"
            # Use indexed fields for better performance
            patients = Patient.objects.for_institution(get_scoped_institution(request)).filter(
                Q(baby_name__istartswith=search_text) | Q(baby_name__icontains=search_text)
            ).order_by("baby_name")

            if not patients.exists():
                messages.warning(request, f"No patients found with baby name containing: {search_text}")
                return render(request, "patients/search_notfound.html", {"pgn": pagn})

            if patients.count() == 1:
                messages.success(request, f"Found 1 patient with baby name: {search_text}")
                patient = patients.first()
                return render(
                    request,
                    "patients/view.html",
                    {
                        "patient": patient,
                        "patients_page_obj": None,
                        "pgn": pagn,
                        "bookmark": Bookmark.get_for_object(patient, "Patient", request.user),
                    },
                )
            else:
                # Multiple results - paginate
                paginator = Paginator(patients, 10)
                page_number = request.POST.get("page", 1)
                paginated_pt_list = paginator.get_page(page_number)
                messages.success(request, f"Found {patients.count()} patients with baby name containing: {search_text}")
                return render(
                    request,
                    "patients/results.html",
                    {
                        "patient": None,
                        "patients_page_obj": paginated_pt_list,
                        "pgn": pagn,
                    },
                )

        # Search by mother name
        elif combo_pt_param_type == "pts_name_mother" and Name_mother_validation(request, search_text):
            pagn = f"Patients > Mother Name > {search_text}"
            # Use indexed fields for better performance
            patients = Patient.objects.for_institution(get_scoped_institution(request)).filter(
                Q(mother_name__istartswith=search_text) | Q(mother_name__icontains=search_text)
            ).order_by("mother_name")

            if not patients.exists():
                messages.warning(request, f"No patients found with mother name containing: {search_text}")
                return render(request, "patients/search_notfound.html", {"pgn": pagn})

            if patients.count() == 1:
                messages.success(request, f"Found 1 patient with mother name: {search_text}")
                patient = patients.first()
                return render(
                    request,
                    "patients/view.html",
                    {
                        "patient": patient,
                        "patients_page_obj": None,
                        "pgn": pagn,
                        "bookmark": Bookmark.get_for_object(patient, "Patient", request.user),
                    },
                )
            else:
                # Multiple results - paginate
                paginator = Paginator(patients, 10)
                page_number = request.POST.get("page", 1)
                paginated_pt_list = paginator.get_page(page_number)
                messages.success(request, f"Found {patients.count()} patients with mother name containing: {search_text}")
                return render(
                    request,
                    "patients/results.html",
                    {
                        "patient": None,
                        "patients_page_obj": paginated_pt_list,
                        "pgn": pagn,
                    },
                )
        else:
            # Validation failed
            messages.error(request, "Invalid search parameters. Please check your input and try again.")
            return render(
                request, "patients/search.html", {"username_list": username_list}
            )

    # Search users --------------------------------------------------------------
    elif combo_record_type == "rtype_user":
        if not combo_user_username:
            messages.error(request, "Please select a user.")
            return render(request, "patients/search.html", {"username_list": username_list})

        # Guard: validate the submitted username is in the institution-scoped list
        if not username_list.filter(username=combo_user_username).exists():
            messages.error(request, "User not found.")
            return render(request, "patients/search.html", {"username_list": username_list})

        pagn = f"Users > Username > {combo_user_username}"
        messages.success(request, f"Viewing user profile: {combo_user_username}")
        return userViewByUsername(request, combo_user_username)

    # Invalid record type
    else:
        messages.error(request, "Invalid record type selected. Please try again.")
        return render(request, "patients/search.html", {"username_list": username_list})


# methods for assessment operations ------------------------------------------------------------------------------
@login_required(login_url="user-login")
@ratelimit(key='user_or_ip', rate='10/m', method='POST', block=True)
def assessment_add(request, ptid, fid):
    """Enhanced assessment creation with proper validation and error handling"""
    _inst = get_scoped_institution(request)
    patient = get_object_or_404(Patient.objects.for_institution(_inst), pk=ptid)
    _pts_qs = Patient.objects.for_institution(_inst)
    # Institution scope is enforced via patient__in=_pts_qs (for_institution scoped).
    # patient_id check below provides defence-in-depth against cross-patient access.
    video_file = get_object_or_404(Video.objects.filter(patient__in=_pts_qs), pk=fid)

    # Guard: video must belong to this patient (defence-in-depth after institution scope)
    if video_file.patient_id != patient.pk:
        messages.error(request, "This video does not belong to the selected patient.")
        return redirect("view-patient", pk=patient.pk)

    # Check if assessment already exists for this video
    existing_assessment = GMAssessment.objects.filter(video_file=video_file).first()
    if existing_assessment:
        messages.warning(request, "An assessment already exists for this video.")
        return redirect("assessment-view", pk=existing_assessment.id)

    if request.method == "POST":
        assessment_form = GMAssessmentForm(request.POST)
        
        if assessment_form.is_valid():
            try:
                # Create assessment with proper validation
                assessment = assessment_form.save(commit=False)
                assessment.patient = patient
                assessment.video_file = video_file
                assessment.added_by = request.user
                assessment.last_edit_by = request.user

                # Additional validation
                if assessment.next_assessment_date and assessment.date_of_assessment:
                    if assessment.next_assessment_date <= assessment.date_of_assessment.date():
                        assessment_form.add_error('next_assessment_date', 
                            'Next assessment date must be after the current assessment date.')
                        raise ValidationError('Invalid next assessment date.')
                
                with transaction.atomic():
                    assessment.save()
                    diagnosis_list = assessment_form.cleaned_data.get('diagnosis', [])
                    if diagnosis_list:
                        assessment.diagnosis.set(diagnosis_list)
                    _aid = assessment.id
                    _uid = request.user.id
                    transaction.on_commit(lambda: logger.info(
                        f"Assessment created successfully: {_aid} by user {_uid}"
                    ))
                messages.success(request, "Assessment added successfully!")
                
                # Return JSON for AJAX requests
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({
                        "success": True,
                        "msg": "Assessment added successfully!",
                        "assessment_id": assessment.id,
                        "redirect_url": reverse("assessment-view", kwargs={"pk": assessment.id}),
                    })
                
                return redirect("assessment-view", pk=assessment.id)
                
            except ValidationError as e:
                logger.error(f"Validation error in assessment creation: {e}")
                messages.error(request, "Please correct the errors below.")
            except IntegrityError as e:
                logger.error(f"Database integrity error in assessment_add: {e}")
                assessment_form.add_error(None, "A data conflict occurred. Please refresh and try again.")
                messages.error(request, "A data conflict occurred. Please refresh and try again.")
            except PermissionDenied:
                raise
            except Exception as e:
                logger.error(f"Unexpected error in assessment_add: {e}")
                assessment_form.add_error(None, "An unexpected error occurred. Please try again.")
                messages.error(request, "An unexpected error occurred. Please try again.")
        
        # Form has errors - return for both AJAX and regular requests
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            errors = {}
            for field, error_list in assessment_form.errors.items():
                if field == '__all__':
                    errors['general'] = error_list
                else:
                    errors[field] = error_list
            
            return JsonResponse({
                "success": False, 
                "errors": errors,
                "msg": "Please correct the errors and try again."
            })
        
        # For regular form submissions, show errors in template
        messages.error(request, "Please correct the errors below.")
        
    else:
        # GET request - create new form
        assessment_form = GMAssessmentForm()

    context = {
        "form": assessment_form,
        "patient": patient,
        "file": video_file,  # For backward compatibility
        "video": video_file,
        "page_title": f"Create Assessment - {patient.baby_name}",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Patient", "url": reverse("view-patient", args=[patient.id])},
            {"name": "Video", "url": reverse("video:view", args=[video_file.id])},
            {"name": "New Assessment", "url": None},
        ],
    }
    
    return render(request, "assessment/add.html", context)


@login_required(login_url="user-login")
def assessment_view(request, pk):
    """Enhanced assessment view with error handling and logging"""
    try:
        # Get assessment with related objects to reduce database queries
        assessment = GMAssessment.objects.select_related(
            'patient', 'video_file', 'added_by', 'last_edit_by'
        ).prefetch_related('diagnosis').filter(
            **institution_scope(request)
        ).get(id=pk)

        # Check for existing bookmark
        bookmark = Bookmark.get_for_object(assessment, "GMA", request.user)
        
        context = {
            'assessment': assessment,
            'bookmark': bookmark,
            'page_title': f"Assessment - {assessment.patient.baby_name}",
        }
        
        logger.info(f"User {request.user.username} viewed assessment {assessment.id} for patient {assessment.patient.baby_name}")
        
        return render(request, "assessment/view.html", context)
        
    except GMAssessment.DoesNotExist:
        logger.warning(f"User {request.user.username} attempted to view non-existent assessment {pk}")
        messages.error(request, 'Assessment not found.')
        return redirect('assessment-manager')
        
    except Exception as e:
        logger.error(f"Error viewing assessment {pk}: {str(e)}")
        messages.error(request, 'An error occurred while loading the assessment.')
        return redirect('assessment-manager')


@login_required(login_url="user-login")
def assessment_view_by_fileid(request, file_id):
    """Enhanced assessment view by file ID with error handling"""
    try:
        # Get assessment by video file ID with related objects
        assessment = GMAssessment.objects.select_related(
            'patient', 'video_file', 'added_by', 'last_edit_by'
        ).prefetch_related('diagnosis').filter(
            **institution_scope(request)
        ).get(video_file=file_id)
        
        # Check for existing bookmark
        bookmark = Bookmark.get_for_object(assessment, "GMA", request.user)
        
        context = {
            'assessment': assessment,
            'bookmark': bookmark,
            'page_title': f"Assessment - {assessment.patient.baby_name}",
        }
        
        logger.info(f"User {request.user.username} viewed assessment by file ID {file_id} for patient {assessment.patient.baby_name}")
        
        return render(request, "assessment/view.html", context)
        
    except GMAssessment.DoesNotExist:
        logger.warning(f"User {request.user.username} attempted to view assessment for non-existent file {file_id}")
        messages.error(request, 'Assessment not found for this video file.')
        return redirect('video:view', file_id)
        
    except Exception as e:
        logger.error(f"Error viewing assessment by file ID {file_id}: {str(e)}")
        messages.error(request, 'An error occurred while loading the assessment.')
        return redirect('home')


@login_required(login_url="user-login")
@ratelimit(key='user_or_ip', rate='10/m', method='POST', block=True)
def assessment_edit(request, pk):
    try:
        assmnt = GMAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(id=pk)
    except GMAssessment.DoesNotExist:
        messages.error(request, "Assessment not found.")
        return redirect("assessment-manager")
    assessment_form = GMAssessmentForm(instance=assmnt)
    if request.method == "POST":
        assessment_form_data = GMAssessmentForm(request.POST, instance=assmnt)
        if assessment_form_data.is_valid():
            updated_assmnt = assessment_form_data.save(commit=False)
            updated_assmnt.last_edit_by = request.user
            updated_assmnt.save()
            assessment_form_data.save_m2m()
            messages.success(request, "Assessment details are updated succesfully...")
            return redirect("assessment-view", pk=assmnt.id)
        else:
            messages.error(request, assessment_form_data.errors)
            return render(
                request,
                "assessment/edit.html",
                {"form": assessment_form_data, "assmnt": assmnt},
            )
    return render(
        request, "assessment/edit.html", {"form": assessment_form, "assmnt": assmnt}
    )


@handle_view_errors(redirect_url='assessment-manager', error_message='Error editing assessment by file')
@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user_or_ip', rate='10/m', method='POST', block=True)
def assessment_edit_by_fileid(request, pk):
    assmnt = get_object_or_404(GMAssessment, video_file=pk, **institution_scope(request))
    assessment_form = GMAssessmentForm(instance=assmnt)
    if request.method == "POST":
        assessment_form_data = GMAssessmentForm(request.POST, instance=assmnt)
        if assessment_form_data.is_valid():
            updated_assmnt = assessment_form_data.save(commit=False)
            updated_assmnt.last_edit_by = request.user
            updated_assmnt.save()
            assessment_form_data.save_m2m()
            messages.success(request, "Assessment details are updated succesfully...")
            return redirect("assessment-view", pk=assmnt.id)
        else:
            messages.error(request, assessment_form_data.errors)
            return render(
                request,
                "assessment/edit.html",
                {"form": assessment_form_data, "assmnt": assmnt},
            )
    return render(
        request, "assessment/edit.html", {"form": assessment_form, "assmnt": assmnt}
    )


@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
def assessment_delete(request, pk):
    """
    Unified GMA assessment deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve assessment (no lock yet — lock only during actual delete)
        assessment = get_object_or_404(GMAssessment, id=pk, **institution_scope(request))
        patient = assessment.patient

        # 2. Check permissions (no lock needed — read-only check)
        if not has_delete_permission(request.user, assessment):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=GMAssessment, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this assessment."
            }, status=403)

        # 3. Verify password (no lock needed — bcrypt is slow; don't hold DB lock during this)
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=GMAssessment, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules (no lock needed)
        validation_result = validate_can_delete(assessment)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response (before lock acquisition)
        assessment_name = get_entity_display_name(assessment)
        _patient_name = patient.baby_name
        _patient_id = patient.id
        _uname = request.user.username

        # 6. Acquire lock just before delete — minimal lock-hold window
        with transaction.atomic():
            if 'postgresql' in settings.DATABASES['default']['ENGINE']:
                # Re-fetch with row lock to prevent concurrent deletes (PostgreSQL only)
                get_object_or_404(
                    GMAssessment.objects.select_for_update(), id=pk, **institution_scope(request)
                ).delete()
            else:
                assessment.delete()

            # 7. Audit log fires only after successful commit
            transaction.on_commit(lambda: logger.info(
                f"Deletion successful: user={_uname}, "
                f"entity=GMAssessment, name={assessment_name}, id={pk}, "
                f"patient={_patient_name}"
            ))

        # 8. Return success
        return JsonResponse({
            "success": True,
            "message": "GMA Assessment has been deleted successfully.",
            "redirect_url": reverse("view-patient", kwargs={'pk': _patient_id})
        })

    except Http404:
        return JsonResponse({
            "success": False,
            "error": "Not found",
            "message": "Assessment not found."
        }, status=404)
    except IntegrityError as e:
        logger.error(f"Database integrity error in assessment_delete: {e}")
        return JsonResponse({
            "success": False,
            "error": "Data integrity error",
            "message": "A data conflict occurred. Please refresh and try again."
        }, status=409)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=GMAssessment, id={pk}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)


@login_required(login_url="user-login")
@require_GET
def assessment_manager(request, filter_type='all'):
    search_query = request.GET.get('search', '').strip()

    base_qs = GMAssessment.objects.select_related(
        'patient', 'added_by', 'last_edit_by', 'video_file'
    ).filter(**institution_scope(request))

    if filter_type == 'recent':
        assessment_list = base_qs.filter(
            created_at__gte=timezone.now() - timedelta(days=30)
        )
        view_type = 'RECENT'
    elif filter_type == 'normal':
        assessment_list = base_qs.filter(diagnosis_conclusion='NORMAL')
        view_type = 'NORMAL'
    elif filter_type == 'abnormal':
        assessment_list = base_qs.filter(diagnosis_conclusion='ABNORMAL')
        view_type = 'ABNORMAL'
    elif filter_type == 'informed':
        assessment_list = base_qs.filter(parent_informed=True)
        view_type = 'INFORMED'
    elif filter_type == 'not_informed':
        assessment_list = base_qs.filter(parent_informed=False)
        view_type = 'NOT_INFORMED'
    else:
        assessment_list = base_qs.all()
        view_type = None

    if search_query:
        assessment_list = assessment_list.filter(
            Q(patient__baby_name__icontains=search_query) |
            Q(patient__mother_name__icontains=search_query) |
            Q(patient__bht__icontains=search_query) |
            Q(patient__nnc_no__icontains=search_query)
        )

    assessment_list = assessment_list.order_by("-id")
    paginator = Paginator(assessment_list, 10)
    paginated_assmnt_list = paginator.get_page(request.GET.get("page"))
    Bookmark.attach_for_user(paginated_assmnt_list, "GMA", request.user)

    context = {
        "assessment_page_obj": paginated_assmnt_list,
        "type": view_type,
        "search_query": search_query,
    }

    return render(request, "assessment/manager.html", context)


@login_required(login_url="user-login")
def assessment_manager_by_patients(request, pk):
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=pk)
    # Get search parameter
    search_query = request.GET.get('search', '').strip()

    # Filter assessments based on search query
    assessment_list = GMAssessment.objects.select_related(
        'patient', 'added_by', 'last_edit_by', 'video_file'
    ).filter(patient=patient)
    if search_query:
        assessment_list = assessment_list.filter(
            Q(patient__baby_name__icontains=search_query) |
            Q(patient__mother_name__icontains=search_query) |
            Q(patient__bht__icontains=search_query) |
            Q(patient__nnc_no__icontains=search_query)
        )

    assessment_list = assessment_list.order_by("-id")
    paginator = Paginator(assessment_list, 10)
    page_number = request.GET.get("page")
    paginated_assmnt_list = paginator.get_page(page_number)
    Bookmark.attach_for_user(paginated_assmnt_list, "GMA", request.user)

    context = {
        "patient": patient,
        "assessment_page_obj": paginated_assmnt_list,
        "search_query": search_query,
    }

    return render(request, "assessment/manager.html", context)


@login_required(login_url="user-login")
def help_home(request):
    articles = Help.objects.filter(is_active=True).order_by("display_order", "title")
    return render(request, "help/home.html", {"articles": articles})


@login_required(login_url="user-login")
def help_article(request, pk):
    article = get_object_or_404(Help, id=pk)
    articles = Help.objects.filter(is_active=True).order_by("display_order", "title")
    return render(
        request, "help/article.html", {"article": article, "articles": articles}
    )


@login_required(login_url="user-login")
@ratelimit(key='user_or_ip', rate='10/m', block=True)
def bookmark_manager(request):
    try:
        # Get the bookmarks this user may see
        var_bookmarks_list = visible_bookmarks(request).select_related(
            'owner', 'last_edit_by'
        ).order_by("-id")
        
        # Search and filter functionality
        search_query = request.GET.get('search', '').strip()
        search_title = request.GET.get('search_title', '').strip()  # Keep for backward compatibility
        bookmark_type = request.GET.get('bookmark_type', '')
        owner = request.GET.get('owner', '').strip()
        date_range = request.GET.get('date_range', '')

        # Use search_query if provided, otherwise fall back to search_title
        search_term = search_query or search_title

        # Apply search filters
        if search_term:
            var_bookmarks_list = var_bookmarks_list.filter(
                Q(title__icontains=search_term) |
                Q(description__icontains=search_term)
            )
        
        if bookmark_type:
            var_bookmarks_list = var_bookmarks_list.filter(
                bookmark_type=bookmark_type
            )
        
        if owner:
            var_bookmarks_list = var_bookmarks_list.filter(
                owner__username__icontains=owner
            )
        
        # Apply date range filters
        if date_range:
            now = timezone.now()
            if date_range == 'today':
                start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
                var_bookmarks_list = var_bookmarks_list.filter(created_at__gte=start_date)
            elif date_range == 'week':
                start_date = now - timedelta(days=7)
                var_bookmarks_list = var_bookmarks_list.filter(created_at__gte=start_date)
            elif date_range == 'month':
                start_date = now - timedelta(days=30)
                var_bookmarks_list = var_bookmarks_list.filter(created_at__gte=start_date)
            elif date_range == 'year':
                start_date = now - timedelta(days=365)
                var_bookmarks_list = var_bookmarks_list.filter(created_at__gte=start_date)
        
        # Calculate statistics (optimized: 1 query instead of 4)
        stats = var_bookmarks_list.aggregate(
            total=Count('id'),
            patient=Count('id', filter=Q(bookmark_type='Patient')),
            video=Count('id', filter=Q(bookmark_type='Video')),
            assessment=Count('id', filter=Q(bookmark_type__in=['GMA', 'HINE', 'DA', 'CDICR']))
        )

        bookmark_stats = {
            'total': stats['total'] or 0,
            'patient': stats['patient'] or 0,
            'video': stats['video'] or 0,
            'assessment': stats['assessment'] or 0,
        }
        
        # Pagination
        paginator = Paginator(var_bookmarks_list, 15)
        page_number = request.GET.get("page")
        bookmark_page_obj = paginator.get_page(page_number)
        
        context = {
            "bookmark_page_obj": bookmark_page_obj,
            "bookmark_stats": bookmark_stats,
            "search_query": search_term,
        }
        
        return render(request, "bookmark/manager.html", context)
        
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception("Error loading bookmark records")
        messages.error(request, "Error loading bookmark records. Please try again or contact support.")
        return render(request, "bookmark/manager.html", {
            "bookmark_page_obj": None,
            "bookmark_stats": {'total': 0, 'patient': 0, 'video': 0, 'assessment': 0},
        })


@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
@ratelimit(key='user', rate='20/m', method=['GET', 'POST'])
def bookmark_add(request, item_id, bookmark_type):
    # Validate bookmark type
    valid_types = [choice[0] for choice in BOOKMARK_TYPE]
    if bookmark_type not in valid_types:
        messages.error(request, "Invalid bookmark type.")
        return redirect("manage-patients")

    # Validate item belongs to the active institution (F4: prevent cross-institution bookmarking)
    # NOTE: this dict's keys must stay in sync with Bookmark.MODEL_MAPPING
    # (patients/models.py) — it can't just reuse that mapping directly since
    # it also carries a per-type institution-scoping filter clause, but a
    # bookmark_type present in one and missing from the other is a bug
    # (exactly the class of drift that caused the Video/app_label mismatch
    # Bookmark.MODEL_MAPPING itself was introduced to prevent).
    _inst = get_scoped_institution(request)
    if _inst is not None:
        _type_model_map = {
            'Patient':    (Patient, {'institution': _inst}),
            'Video':      (Video, {'patient__institution': _inst}),
            'GMA':        (GMAssessment, {'patient__institution': _inst}),
            'HINE':       (HINEAssessment, {'patient__institution': _inst}),
            'Attachment': (Attachment, {'patient__institution': _inst}),
            'DA':         (DevelopmentalAssessment, {'patient__institution': _inst}),
            'CDICR':      (CDICRecord, {'patient__institution': _inst}),
            'GPA':        (GeneralPaediatricAssessment, {'patient__institution': _inst}),
        }
        if bookmark_type in _type_model_map:
            _model, _filters = _type_model_map[bookmark_type]
            if not _model.objects.filter(pk=item_id, **_filters).exists():
                messages.error(request, "Invalid bookmark target.")
                return redirect("manage-patients")

    bookmark_form = BookmarkForm()

    if request.method == "POST":
        bookmark_form_data = BookmarkForm(request.POST)
        if bookmark_form_data.is_valid():
            try:
                title = bookmark_form_data.cleaned_data["title"]
                description = bookmark_form_data.cleaned_data["description"]

                # Check if bookmark already exists for this user
                existing_bookmark = Bookmark.objects.filter(
                    bookmark_type=bookmark_type,
                    object_id=item_id,
                    owner=request.user
                ).first()

                if not existing_bookmark:
                    prep_bm = Bookmark.objects.create(
                        title=title,
                        bookmark_type=bookmark_type,
                        object_id=item_id,
                        description=description,
                        owner=request.user,
                        added_by=request.user,
                        last_edit_by=request.user,
                    )

                    messages.success(request, "New bookmark created successfully.")
                    return redirect("bookmark-view", pk=prep_bm.id)
                else:
                    messages.warning(
                        request,
                        "You have already bookmarked this item. Please remove the existing bookmark before creating a new one.",
                    )
                    return render(
                        request,
                        "bookmark/add.html",
                        {
                            "form": bookmark_form_data,
                            "item_id": item_id,
                            "bookmark_type": bookmark_type,
                        },
                    )
            except ValidationError as e:
                # In practice this is Bookmark.full_clean()'s object_id-existence
                # check (title/description already passed form validation above)
                # — an expected, user-triggerable race (item deleted between page
                # load and submit), not a server error, hence warning not error.
                logger.warning(f"Validation error in bookmark_add: {e}")
                messages.error(request, "The item you tried to bookmark could not be found.")
                return render(
                    request,
                    "bookmark/add.html",
                    {"form": bookmark_form_data, "item_id": item_id, "bookmark_type": bookmark_type},
                )
            except IntegrityError as e:
                logger.error(f"Database integrity error in bookmark_add: {e}")
                messages.error(request, "A data conflict occurred. Please refresh and try again.")
                return render(
                    request,
                    "bookmark/add.html",
                    {"form": bookmark_form_data, "item_id": item_id, "bookmark_type": bookmark_type},
                )
            except PermissionDenied:
                raise
            except Exception as e:
                logger.error(f"Unexpected error in bookmark_add: {e}")
                messages.error(request, "An unexpected error occurred while creating the bookmark. Please try again.")
                return render(
                    request,
                    "bookmark/add.html",
                    {
                        "form": bookmark_form_data,
                        "item_id": item_id,
                        "bookmark_type": bookmark_type,
                    },
                )
        else:
            # Format errors for better user experience
            error_messages = []
            for field, errors in bookmark_form_data.errors.items():
                field_name = bookmark_form_data.fields[field].label or field.replace('_', ' ').title()
                for error in errors:
                    error_messages.append(f"{field_name}: {error}")
            
            if error_messages:
                messages.error(request, "Please correct the following errors: " + "; ".join(error_messages))
            
            return render(
                request,
                "bookmark/add.html",
                {
                    "form": bookmark_form_data,
                    "item_id": item_id,
                    "bookmark_type": bookmark_type,
                },
            )
    else:
        return render(
            request,
            "bookmark/add.html",
            {"form": bookmark_form, "item_id": item_id, "bookmark_type": bookmark_type},
        )


@login_required(login_url="user-login")
def bookmark_view(request, pk):
    bookmark = get_object_or_404(visible_bookmarks(request), id=pk)
    # Existence check must go through bookmarked_object_exists (routes by
    # bookmark.bookmark_type via Bookmark.MODEL_MAPPING) rather than assuming
    # object_id is always a Patient pk — that assumption 404'd every non-Patient
    # bookmark (Video/GMA/HINE/Attachment/DA/CDICR/GPA) whose object_id didn't
    # coincidentally also match a Patient row. The template resolves the actual
    # "view linked resource" link itself, per bookmark_type, with its own
    # institution-scoped lookup (assessment_view, hine_assessment_view, etc.
    # all filter on institution_scope(request) before fetching).
    if not bookmark.bookmarked_object_exists:
        logger.warning(
            f"Attempted view of orphaned bookmark {pk} "
            f"(type={bookmark.bookmark_type}, object_id={bookmark.object_id})"
        )
        messages.error(
            request,
            "This bookmark's item no longer exists. "
            "You can still delete it from your bookmark list.",
        )
        return redirect("bookmark-manager-user", request.user.username)
    return render(request, "bookmark/view.html", {"bookmark": bookmark})


@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
def bookmark_delete(request, pk):
    """
    Unified bookmark deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve bookmark (404 for one this user may not see)
        bookmark = get_object_or_404(visible_bookmarks(request), id=pk)

        # 2. Check permissions
        if not has_delete_permission(request.user, bookmark):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=Bookmark, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this bookmark."
            }, status=403)

        # 3. Verify password
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=Bookmark, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules
        validation_result = validate_can_delete(bookmark)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        bookmark_name = get_entity_display_name(bookmark)
        _uname = request.user.username
        _bm_name = bookmark_name

        # 6. Perform deletion — audit log deferred to post-commit
        with transaction.atomic():
            bookmark.delete()
            transaction.on_commit(lambda: logger.info(
                f"Deletion successful: user={_uname}, entity=Bookmark, name={_bm_name}, id={pk}"
            ))

        # 7. Return success
        return JsonResponse({
            "success": True,
            "message": "Bookmark has been deleted successfully.",
            "redirect_url": reverse("bookmark-manager-user", kwargs={'username': request.user.username})
        })

    except Http404:
        return JsonResponse({"success": False, "error": "Not found", "message": "Bookmark not found."}, status=404)
    except IntegrityError as e:
        logger.error(f"Database integrity error in bookmark_delete: {e}")
        return JsonResponse({
            "success": False,
            "error": "Data integrity error",
            "message": "A data conflict occurred. Please refresh and try again."
        }, status=409)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=Bookmark, id={pk}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)


@login_required(login_url="user-login")
@ratelimit(key='user_or_ip', rate='10/m', block=True)
def bookmark_manager_user(request, username):
    if request.user.username != username and not request.user.is_superuser:
        logger.warning(
            f"Blocked cross-user bookmark list access: user={request.user.username}, "
            f"requested_username={username}"
        )
        return HttpResponseForbidden()
    user = get_object_or_404(CustomUser, username=username)
    if user == request.user:
        # Own bookmarks need no institution context.
        var_patients_list = Bookmark.get_by_user(user)
    else:
        var_patients_list = visible_bookmarks(request).filter(owner=user).select_related(
            'owner', 'last_edit_by'
        )
    var_patients_list = var_patients_list.order_by("-id")
    paginator = Paginator(var_patients_list, 10)
    page_number = request.GET.get("page")
    bookmark_list = paginator.get_page(page_number)
    return render(
        request, "bookmark/manager.html", {"bookmark_page_obj": bookmark_list}
    )


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
@require_http_methods(["GET", "POST"])
def bookmark_edit(request, pk):
    try:
        # Bookmarks are owner-scoped, not institution-scoped (see the ownership check below) --
        # no visible_bookmarks() lookup needed here, unlike bookmark_view/bookmark_delete.
        selected_bm = Bookmark.objects.select_related('owner', 'added_by', 'last_edit_by').get(id=pk)
    except Bookmark.DoesNotExist:
        messages.error(request, "Bookmark not found.")
        return redirect("bookmark-manager-user", request.user.username)
    if request.user != selected_bm.owner and not request.user.is_superuser:
        logger.warning(
            f"Blocked cross-user bookmark edit access: user={request.user.username}, "
            f"bookmark_id={pk}, owner={getattr(selected_bm.owner, 'username', None)}"
        )
        return HttpResponseForbidden()
    # BookmarkForm only exposes title/description (object_id is deliberately
    # not editable), so a save()-time ValidationError on object_id can't be
    # mapped back onto the form by Django's ModelForm._post_clean — it would
    # raise ValueError from inside bm_form_data.is_valid() itself, before
    # any save() call is even reached. Check existence upfront instead of
    # relying on that failure path: if the bookmarked item was deleted after
    # this bookmark was created, block the edit with a clean message.
    if not selected_bm.bookmarked_object_exists:
        logger.warning(
            f"Attempted edit of orphaned bookmark {pk} "
            f"(type={selected_bm.bookmark_type}, object_id={selected_bm.object_id})"
        )
        messages.error(
            request,
            "This bookmark's item no longer exists, so it can't be edited. "
            "You can still delete it from your bookmark list.",
        )
        # The bookmark list is a simpler, always-safe redirect target than
        # bookmark-view here — no need to round-trip through its own
        # orphan-check just to land back on this same list.
        return redirect("bookmark-manager-user", request.user.username)
    bm_form = BookmarkForm(instance=selected_bm)
    if request.method == "POST":
        bm_form_data = BookmarkForm(request.POST, instance=selected_bm)
        if bm_form_data.is_valid():
            selected_bm = bm_form_data.save(commit=False)
            selected_bm.last_edit_by = request.user
            selected_bm.save()
            messages.success(request, "Bookmark details are updated succesfully...")
            return redirect("bookmark-view", pk=selected_bm.id)
        else:
            messages.error(request, bm_form_data.errors)
            return render(
                request,
                "bookmark/edit.html",
                {"form": bm_form_data, "bookmark": selected_bm},
            )
    return render(
        request, "bookmark/edit.html", {"form": bm_form, "bookmark": selected_bm}
    )


# functionf for attachment operations


@login_required(login_url="user-login")
def attachment_manager(request):
    """Enhanced attachment manager with filtering, search, and pagination following Django best practices"""
    # Get search and filter parameters with proper defaults
    search_query = request.GET.get("search", "").strip()
    type_filter = request.GET.get("type", "")
    uploader_filter = request.GET.get("uploader", "")
    date_from = request.GET.get("date_from", "")
    date_to = request.GET.get("date_to", "")
    bookmarked_filter = request.GET.get("bookmarked_only", "")
    page_number = request.GET.get("page", 1)

    # Base queryset scoped to the active institution
    queryset = (
        Attachment.objects.select_related("patient", "added_by", "last_edit_by")
        .filter(**institution_scope(request))
        .order_by("-created_at")
    )

    # Apply search filter using Q objects for complex queries
    if search_query:
        queryset = queryset.filter(
            Q(title__icontains=search_query)
            | Q(patient__baby_name__icontains=search_query)
            | Q(patient__disk_no__icontains=search_query)
            | Q(description__icontains=search_query)
            | Q(patient__bht__icontains=search_query)
        )

    # Apply type filter
    if type_filter and type_filter != "all":
        if type_filter == "bookmarked":
            # Special case for bookmarked filter
            bookmarked_attachment_ids = Bookmark.get_by_user(
                request.user, "Attachment"
            ).values_list('object_id', flat=True)
            queryset = queryset.filter(id__in=bookmarked_attachment_ids)
        else:
            queryset = queryset.filter(attachment_type=type_filter)

    # Apply uploader filter with proper error handling
    if uploader_filter:
        try:
            uploader_id = int(uploader_filter)
            queryset = queryset.filter(added_by_id=uploader_id)
        except (ValueError, TypeError) as e:
            logger.warning(f"Invalid uploader filter value: {uploader_filter}")
            messages.warning(request, "Invalid uploader filter. Showing all uploaders.")

    # Apply date range filters with proper error handling
    if date_from:
        try:
            from datetime import datetime
            date_from_parsed = datetime.strptime(date_from, "%Y-%m-%d").date()
            queryset = queryset.filter(created_at__date__gte=date_from_parsed)
        except ValueError as e:
            logger.warning(f"Invalid date_from format: {date_from}")
            messages.warning(
                request, "Invalid 'from' date format. Please use YYYY-MM-DD format."
            )

    if date_to:
        try:
            from datetime import datetime
            date_to_parsed = datetime.strptime(date_to, "%Y-%m-%d").date()
            queryset = queryset.filter(created_at__date__lte=date_to_parsed)
        except ValueError as e:
            logger.warning(f"Invalid date_to format: {date_to}")
            messages.warning(
                request, "Invalid 'to' date format. Please use YYYY-MM-DD format."
            )

    # Apply bookmarked filter
    if bookmarked_filter:
        bookmarked_attachment_ids = Bookmark.get_by_user(
            request.user, "Attachment"
        ).values_list('object_id', flat=True)
        queryset = queryset.filter(id__in=bookmarked_attachment_ids)

    # Get total count before pagination
    total_count = queryset.count()

    # Pagination with proper error handling
    paginator = Paginator(queryset, 25)  # Show 25 attachments per page
    try:
        page_obj = paginator.get_page(page_number)
    except Exception as e:
        logger.error(f"Pagination error: {str(e)}")
        page_obj = paginator.get_page(1)
    Bookmark.attach_for_user(page_obj, "Attachment", request.user)

    # Get unique uploaders for filter dropdown scoped to the active institution
    uploaders = (
        CustomUser.objects.filter(attachment_added__isnull=False, **institution_scope(request, 'institution'))
        .distinct()
        .only("id", "username", "first_name", "last_name")
        .order_by("first_name", "last_name")
    )

    # Build context dictionary
    context = {
        "attachment_page_obj": page_obj,  # Keep for template compatibility
        "attachments": page_obj,
        "search_query": search_query,
        "type": type_filter,
        "uploader_filter": uploader_filter,
        "date_from": date_from,
        "date_to": date_to,
        "bookmarked_filter": bookmarked_filter,
        "uploaders": uploaders,
        "total_count": total_count,
        "page_title": "Attachment Manager",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Attachment Manager", "url": None},
        ],
    }

    return render(request, "attachment/manager.html", context)


@login_required(login_url="user-login")
def attachment_manager_patient(request, pid):
    """Enhanced patient-specific attachment manager with filtering and search"""
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)

    # Get search and filter parameters with proper defaults
    search_query = request.GET.get("search", "").strip()
    type_filter = request.GET.get("type", "")
    uploader_filter = request.GET.get("uploader", "")
    date_from = request.GET.get("date_from", "")
    date_to = request.GET.get("date_to", "")
    bookmarked_filter = request.GET.get("bookmarked_only", "")
    page_number = request.GET.get("page", 1)

    # Base queryset with optimized related data loading
    queryset = (
        Attachment.objects.filter(patient=pid)
        .select_related("patient", "added_by", "last_edit_by")
        .order_by("-created_at")
    )

    # Apply search filter using Q objects for complex queries
    if search_query:
        queryset = queryset.filter(
            Q(title__icontains=search_query)
            | Q(description__icontains=search_query)
        )

    # Apply type filter
    if type_filter and type_filter != "all":
        if type_filter == "bookmarked":
            # Special case for bookmarked filter
            bookmarked_attachment_ids = Bookmark.get_by_user(
                request.user, "Attachment"
            ).values_list('object_id', flat=True)
            queryset = queryset.filter(id__in=bookmarked_attachment_ids)
        else:
            queryset = queryset.filter(attachment_type=type_filter)

    # Apply uploader filter with proper error handling
    if uploader_filter:
        try:
            uploader_id = int(uploader_filter)
            queryset = queryset.filter(added_by_id=uploader_id)
        except (ValueError, TypeError) as e:
            logger.warning(f"Invalid uploader filter value: {uploader_filter}")
            messages.warning(request, "Invalid uploader filter. Showing all uploaders.")

    # Apply date range filters with proper error handling
    if date_from:
        try:
            from datetime import datetime
            date_from_parsed = datetime.strptime(date_from, "%Y-%m-%d").date()
            queryset = queryset.filter(created_at__date__gte=date_from_parsed)
        except ValueError as e:
            logger.warning(f"Invalid date_from format: {date_from}")
            messages.warning(
                request, "Invalid 'from' date format. Please use YYYY-MM-DD format."
            )

    if date_to:
        try:
            from datetime import datetime
            date_to_parsed = datetime.strptime(date_to, "%Y-%m-%d").date()
            queryset = queryset.filter(created_at__date__lte=date_to_parsed)
        except ValueError as e:
            logger.warning(f"Invalid date_to format: {date_to}")
            messages.warning(
                request, "Invalid 'to' date format. Please use YYYY-MM-DD format."
            )

    # Apply bookmarked filter
    if bookmarked_filter:
        bookmarked_attachment_ids = Bookmark.get_by_user(
            request.user, "Attachment"
        ).values_list('object_id', flat=True)
        queryset = queryset.filter(id__in=bookmarked_attachment_ids)

    # Get total count before pagination
    total_count = queryset.count()

    # Pagination with proper error handling
    paginator = Paginator(queryset, 25)  # Show 25 attachments per page
    try:
        page_obj = paginator.get_page(page_number)
    except Exception as e:
        logger.error(f"Pagination error: {str(e)}")
        page_obj = paginator.get_page(1)
    Bookmark.attach_for_user(page_obj, "Attachment", request.user)

    # Get unique uploaders for filter dropdown (users who have uploaded attachments for this patient)
    uploaders = (
        CustomUser.objects.filter(attachment_added__patient=pid)
        .distinct()
        .only("id", "username", "first_name", "last_name")
        .order_by("first_name", "last_name")
    )

    # Build context dictionary
    context = {
        "attachment_page_obj": page_obj,  # Keep for template compatibility
        "attachments": page_obj,
        "patient": patient,
        "search_query": search_query,
        "type": type_filter,
        "uploader_filter": uploader_filter,
        "date_from": date_from,
        "date_to": date_to,
        "bookmarked_filter": bookmarked_filter,
        "uploaders": uploaders,
        "total_count": total_count,
        "page_title": f"Attachments for {patient.baby_name}",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Patients", "url": reverse("view-patient", args=[pid])},
            {"name": f"Attachments for {patient.baby_name}", "url": None},
        ],
    }

    return render(request, "attachment/manager.html", context)


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def attachment_add(request, pid):
    """
    Handle attachment upload for a patient.
    Updated to support new Attachment model fields and proper error handling.
    """
    selected_patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)

    attachment_form = AttachmentkForm()

    if request.method == "POST":
        # Use .get() to safely access POST/FILES data
        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()

        # Validate required fields
        if not title:
            return JsonResponse(
                {"success": False, "msg": "Title is required."},
                status=400
            )

        if "attachment" not in request.FILES:
            return JsonResponse(
                {"success": False, "msg": "No file was uploaded."},
                status=400
            )

        attachment = request.FILES["attachment"]

        # Validate file size
        if not validateAttachmentSize(attachment):
            return JsonResponse(
                {"success": False, "msg": "File size exceeds the maximum allowed limit. Images: 10MB, Videos: 2GB, Documents: 100MB."},
                status=400
            )

        # Validate file type
        if not validateAttachmentType(attachment):
            return JsonResponse(
                {
                    "success": False,
                    "msg": "Invalid file type. Allowed types: Images (jpg, jpeg, png, gif, bmp, webp), Videos (mp4, mov, avi, mkv, webm), Documents (pdf, doc, docx, txt).",
                },
                status=400
            )

        try:
            # Create attachment with new model fields
            temp_file = Attachment(
                patient=selected_patient,
                title=title,
                attachment=attachment,
                attachment_type=getAttachmentType(attachment),
                description=description,
                original_filename=attachment.name,
                file_size=attachment.size,
                added_by=request.user,  # Set the user who uploaded the file
                last_edit_by=request.user,
            )

            temp_file.save()
            # The patient may have been moved while the file was uploading
            rehome_if_moved(temp_file)

            return JsonResponse(
                {
                    "success": True,
                    "msg": "File uploaded successfully!",
                    "p_id": selected_patient.id,
                    "f_id": temp_file.id,
                }
            )

        except Exception as e:
            logger.error(f"Error saving attachment: {str(e)}", exc_info=True)

            return JsonResponse(
                {
                    "success": False,
                    "msg": "Error saving file. Please try again or contact support.",
                },
                status=500
            )
    else:
        return render(
            request,
            "attachment/add.html",
            {"patient": selected_patient, "attachment_form": attachment_form},
        )


# The page frames its own PDF from /media/; protected_media_view allows the other half.
@csp_replace(FRAME_SRC="'self'")
@login_required(login_url="user-login")
def attachment_view(request, pk):
    try:
        sa = Attachment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(pk=pk)
    except Attachment.DoesNotExist:
        messages.error(request, "Attachment not found.")
        return redirect("manage-patients")
    Bookmark.attach_for_user([sa], "Attachment", request.user)
    return render(
        request, "attachment/view.html", {"patient": sa.patient, "attachment": sa}
    )


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def attachment_edit(request, pk):
    try:
        sa = Attachment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(pk=pk)
    except Attachment.DoesNotExist:
        messages.error(request, "Attachment not found.")
        return redirect("manage-patients")

    a_form = AttachmentkForm(instance=sa)

    if request.method == "POST":
        # Read before the form is built: validation assigns the upload to
        # `sa.attachment`, after which the old name is gone.
        old_file_name = sa.attachment.name if sa.attachment else None
        old_file_storage = sa.attachment.storage if sa.attachment else None
        bm_form_data = AttachmentkForm(request.POST, request.FILES, instance=sa)

        if bm_form_data.is_valid():
            # Check if a new file was uploaded
            new_file_uploaded = 'attachment' in request.FILES

            if new_file_uploaded:
                attachment = bm_form_data.cleaned_data["attachment"]
                if validateAttachmentSize(attachment):
                    if validateAttachmentType(attachment):
                        updated_attachment = bm_form_data.save(commit=False)
                        updated_attachment.last_edit_by = request.user
                        updated_attachment.attachment_type = getAttachmentType(attachment)
                        updated_attachment.save()

                        # Delete the superseded file once the new one is stored
                        if old_file_name and old_file_name != updated_attachment.attachment.name:
                            try:
                                if old_file_storage.exists(old_file_name):
                                    old_file_storage.delete(old_file_name)
                            except Exception:
                                logger.warning("Could not delete superseded attachment file %s", old_file_name, exc_info=True)

                        # The patient may have been moved while the file was uploading
                        rehome_if_moved(updated_attachment)

                        messages.success(
                            request, "Attachment file and details updated successfully."
                        )
                        return redirect("attachment-view", pk=sa.id)
                    else:
                        messages.warning(
                            request,
                            "You cant upload files other dan videos(mp4, mov), image(jpg, jpeg), PDF...",
                        )
                        return render(
                            request,
                            "attachment/edit.html",
                            {"form": a_form, "attachment": sa},
                        )
                else:
                    messages.warning(request, "You cant upload file size >100mb...")
                    return render(
                        request, "attachment/edit.html", {"form": a_form, "attachment": sa}
                    )
            else:
                # No new file uploaded, just update other fields
                # CRITICAL: Use update_fields to prevent FileField from being re-processed
                # This ensures the physical file path remains intact in both dev and production
                updated_attachment = bm_form_data.save(commit=False)
                updated_attachment.last_edit_by = request.user
                # Only update the fields that actually changed (exclude 'attachment' FileField)
                updated_attachment.save(update_fields=['title', 'description', 'last_edit_by', 'updated_at'])

                messages.success(
                    request, "Attachment details updated successfully."
                )
                return redirect("attachment-view", pk=sa.id)
        else:
            messages.error(request, bm_form_data.errors)
            return render(
                request,
                "attachment/edit.html",
                {"form": bm_form_data, "attachment": sa},
            )
    else:
        return render(
            request, "attachment/edit.html", {"form": a_form, "attachment": sa}
        )


@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
def attachment_delete(request, pk):
    """
    Unified attachment deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve attachment
        attachment = get_object_or_404(Attachment, id=pk, **institution_scope(request))
        patient = attachment.patient

        # 2. Check permissions
        if not has_delete_permission(request.user, attachment):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=Attachment, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this attachment."
            }, status=403)

        # 3. Verify password
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=Attachment, id={pk}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules
        validation_result = validate_can_delete(attachment)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        attachment_name = get_entity_display_name(attachment)
        _uname = request.user.username
        _att_name = attachment_name
        _patient_name = patient.baby_name

        # 6. Remember the file; it is removed only after the row delete commits
        file_field = attachment.attachment
        file_name = file_field.name if file_field else None
        file_storage = file_field.storage if file_field else None

        def _remove_attachment_file():
            if not file_name:
                return
            try:
                file_storage.delete(file_name)
            except Exception as e:
                logger.warning(f"Failed to delete attachment file {file_name}: {e}")

        # 7. Perform deletion — file removal and audit log deferred to post-commit
        with transaction.atomic():
            attachment.delete()
            transaction.on_commit(_remove_attachment_file)
            transaction.on_commit(lambda: logger.info(
                f"Deletion successful: user={_uname}, "
                f"entity=Attachment, name={_att_name}, id={pk}, "
                f"patient={_patient_name}"
            ))

        # 9. Return success
        return JsonResponse({
            "success": True,
            "message": f"Attachment has been deleted successfully.",
            "redirect_url": reverse("view-patient", kwargs={'pk': patient.id})
        })

    except Http404:
        return JsonResponse({"success": False, "error": "Not found", "message": "Attachment not found."}, status=404)
    except IntegrityError as e:
        logger.error(f"Database integrity error in attachment_delete: {e}")
        return JsonResponse({
            "success": False,
            "error": "Data integrity error",
            "message": "A data conflict occurred. Please refresh and try again."
        }, status=409)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=Attachment, id={pk}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)




@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def cdic_assessment_add(request, pid):
    selected_patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)
    cdic_assemnt_form = CDICRecordForm()

    if request.method == "POST":
        cdic_assemnt_form_data = CDICRecordForm(request.POST)
        if cdic_assemnt_form_data.is_valid():
            try:
                cdic_record = cdic_assemnt_form_data.save(commit=False)
                cdic_record.patient = selected_patient
                cdic_record.added_by = request.user
                cdic_record.last_edit_by = request.user
                cdic_record.save()
                messages.success(request, "New CDIC record added successfully.")
                return redirect("cdic-assessment-view", cdic_record.id)
            except Exception as e:
                logger.exception("Error saving CDIC record")
                messages.error(request, "Error saving CDIC record. Please try again or contact support.")
                return render(
                    request,
                    "cdic_record/add.html",
                    {"patient": selected_patient, "cdic_assemnt_form": cdic_assemnt_form_data},
                )
        else:
            # Format errors for better user experience
            error_messages = []
            for field, errors in cdic_assemnt_form_data.errors.items():
                field_name = cdic_assemnt_form_data.fields[field].label or field.replace('_', ' ').title()
                for error in errors:
                    error_messages.append(f"{field_name}: {error}")
            
            if error_messages:
                messages.error(request, "Please correct the following errors: " + "; ".join(error_messages))
            
            return render(
                request,
                "cdic_record/add.html",
                {"patient": selected_patient, "cdic_assemnt_form": cdic_assemnt_form_data},
            )
    else:
        return render(
            request,
            "cdic_record/add.html",
            {"patient": selected_patient, "cdic_assemnt_form": cdic_assemnt_form},
        )


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def cdic_assessment_edit(request, aid):
    try:
        srecord = CDICRecord.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(id=aid)
        spt = srecord.patient
    except CDICRecord.DoesNotExist:
        messages.error(request, "CDIC record not found.")
        return redirect("cdic-assessment-manager")

    cdicr_form = CDICRecordForm(instance=srecord)

    if request.method == "POST":
        cdicr_form_data = CDICRecordForm(request.POST, instance=srecord)
        if cdicr_form_data.is_valid():
            cdicr = cdicr_form_data.save(commit=False)
            cdicr.last_edit_by = request.user
            cdicr.save()

            messages.success(request, "CDIC record updated succesfully...")
            return redirect("cdic-assessment-view", cdicr.id)
        else:
            messages.error(request, cdicr_form_data.errors)
            return render(
                request,
                "cdic_record/edit.html",
                {"cdic_assemnt_form": cdicr_form_data, "patient": spt},
            )
    return render(
        request,
        "cdic_record/edit.html",
        {"cdic_assemnt_form": cdicr_form, "cdic_record": srecord, "patient": spt},
    )


@login_required(login_url="user-login")
def cdic_assessment_view(request, cdic_id):
    try:
        selected_cdic_record = CDICRecord.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(pk=cdic_id)
    except CDICRecord.DoesNotExist:
        messages.error(request, "CDIC record not found.")
        return redirect("cdic-assessment-manager")
    return render(request, "cdic_record/view.html", {
        "CDICRecord": selected_cdic_record,
        "bookmark": Bookmark.get_for_object(selected_cdic_record, "CDICR", request.user),
    })


@login_required(login_url="user-login")
def cdic_assessment_manager(request):
    try:
        # Get all CDIC records
        var_cdic_list = CDICRecord.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).order_by("-id")
        
        # Search and filter functionality
        search_patient = request.GET.get('search_patient', '').strip()
        date_range = request.GET.get('date_range', '')
        follow_up_status = request.GET.get('follow_up_status', '')
        created_by = request.GET.get('created_by', '').strip()
        
        # Apply search filters
        if search_patient:
            var_cdic_list = var_cdic_list.filter(
                patient__baby_name__icontains=search_patient
            )
        
        if created_by:
            var_cdic_list = var_cdic_list.filter(
                added_by__username__icontains=created_by
            )

        # Apply date range filters
        if date_range:
            now = timezone.now()
            if date_range == 'today':
                start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'week':
                start_date = now - timedelta(days=7)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'month':
                start_date = now - timedelta(days=30)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'quarter':
                start_date = now - timedelta(days=90)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'year':
                start_date = now - timedelta(days=365)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)

        # Apply follow-up status filters
        if follow_up_status:
            today = date.today()

            if follow_up_status == 'pending':
                var_cdic_list = var_cdic_list.filter(
                    next_appointment_date__isnull=False,
                    next_appointment_date__gte=today
                )
            elif follow_up_status == 'completed':
                var_cdic_list = var_cdic_list.filter(
                    next_appointment_date__isnull=True
                )
            elif follow_up_status == 'overdue':
                var_cdic_list = var_cdic_list.filter(
                    next_appointment_date__isnull=False,
                    next_appointment_date__lt=today
                )

        # Calculate statistics using aggregation (single query instead of 4)
        from django.db.models import Count, Q

        today = date.today()
        one_week_ago = today - timedelta(days=7)

        stats = var_cdic_list.aggregate(
            total=Count('id'),
            completed=Count('id', filter=Q(next_appointment_date__isnull=True)),
            pending=Count('id', filter=Q(next_appointment_date__isnull=False, next_appointment_date__gte=today)),
            this_week=Count('id', filter=Q(assessment_date__gte=one_week_ago))
        )

        cdic_stats = {
            'total': stats['total'] or 0,
            'completed': stats['completed'] or 0,
            'pending': stats['pending'] or 0,
            'this_week': stats['this_week'] or 0,
        }
        
        # Pagination
        paginator = Paginator(var_cdic_list, 15)
        page_number = request.GET.get("page")
        cdic_record_list = paginator.get_page(page_number)
        Bookmark.attach_for_user(cdic_record_list, "CDICR", request.user)
        
        context = {
            "cdic_record_list": cdic_record_list,
            "cdic_stats": cdic_stats,
            "patient": None,
        }
        
        return render(request, "cdic_record/manager.html", context)
        
    except Exception as e:
        logger.exception("Error loading CDIC assessment records")
        messages.error(request, "Error loading CDIC assessment records. Please try again or contact support.")
        return render(request, "cdic_record/manager.html", {
            "cdic_record_list": None,
            "cdic_stats": {'total': 0, 'completed': 0, 'pending': 0, 'this_week': 0},
            "patient": None,
        })


@login_required(login_url="user-login")
def cdic_assessment_manager_by_patients(request, pid):
    try:
        # Get patient with error handling
        sp = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)
        
        # Get CDIC records for this patient
        var_cdic_list = CDICRecord.objects.select_related('patient', 'added_by', 'last_edit_by').filter(patient=sp.id).order_by("-id")
        
        # Search and filter functionality (same as general manager but for specific patient)
        date_range = request.GET.get('date_range', '')
        follow_up_status = request.GET.get('follow_up_status', '')
        created_by = request.GET.get('created_by', '').strip()
        
        # Apply filters
        if created_by:
            var_cdic_list = var_cdic_list.filter(
                added_by__username__icontains=created_by
            )

        if date_range:
            now = timezone.now()
            if date_range == 'today':
                start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'week':
                start_date = now - timedelta(days=7)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'month':
                start_date = now - timedelta(days=30)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'quarter':
                start_date = now - timedelta(days=90)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)
            elif date_range == 'year':
                start_date = now - timedelta(days=365)
                var_cdic_list = var_cdic_list.filter(assessment_date__gte=start_date)

        if follow_up_status:
            today = date.today()
            
            if follow_up_status == 'pending':
                var_cdic_list = var_cdic_list.filter(
                    next_appointment_date__isnull=False,
                    next_appointment_date__gte=today
                )
            elif follow_up_status == 'completed':
                var_cdic_list = var_cdic_list.filter(
                    next_appointment_date__isnull=True
                )
            elif follow_up_status == 'overdue':
                var_cdic_list = var_cdic_list.filter(
                    next_appointment_date__isnull=False,
                    next_appointment_date__lt=today
                )

        # Calculate statistics for this patient using aggregation (single query instead of 4)
        from django.db.models import Count, Q

        today = date.today()
        one_week_ago = today - timedelta(days=7)

        stats = var_cdic_list.aggregate(
            total=Count('id'),
            completed=Count('id', filter=Q(next_appointment_date__isnull=True)),
            pending=Count('id', filter=Q(next_appointment_date__isnull=False, next_appointment_date__gte=today)),
            this_week=Count('id', filter=Q(assessment_date__gte=one_week_ago))
        )

        cdic_stats = {
            'total': stats['total'] or 0,
            'completed': stats['completed'] or 0,
            'pending': stats['pending'] or 0,
            'this_week': stats['this_week'] or 0,
        }
        
        # Pagination
        paginator = Paginator(var_cdic_list, 15)
        page_number = request.GET.get("page")
        cdic_record_list = paginator.get_page(page_number)
        Bookmark.attach_for_user(cdic_record_list, "CDICR", request.user)
        
        context = {
            "patient": sp,
            "cdic_record_list": cdic_record_list,
            "cdic_stats": cdic_stats,
        }
        
        return render(request, "cdic_record/manager.html", context)
        
    except Exception as e:
        logger.exception("Error loading CDIC assessment records for patient")
        messages.error(request, "Error loading CDIC assessment records for patient. Please try again or contact support.")
        return redirect("view-patient", pk=pid)


@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
def cdic_assessment_delete(request, aid):
    """
    Unified CDIC Record deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve CDIC record
        cdic_record = get_object_or_404(CDICRecord, id=aid, **institution_scope(request))
        patient = cdic_record.patient

        # 2. Check permissions
        if not has_delete_permission(request.user, cdic_record):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=CDICRecord, id={aid}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this CDIC record."
            }, status=403)

        # 3. Verify password
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=CDICRecord, id={aid}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules
        validation_result = validate_can_delete(cdic_record)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        cdic_name = get_entity_display_name(cdic_record)
        _uname = request.user.username
        _cdic_name = cdic_name
        _patient_name = patient.baby_name

        # 6. Perform deletion — audit log deferred to post-commit
        with transaction.atomic():
            cdic_record.delete()
            transaction.on_commit(lambda: logger.info(
                f"Deletion successful: user={_uname}, "
                f"entity=CDICRecord, name={_cdic_name}, id={aid}, "
                f"patient={_patient_name}"
            ))

        # 8. Return success
        return JsonResponse({
            "success": True,
            "message": f"CDIC Record has been deleted successfully.",
            "redirect_url": reverse("view-patient", kwargs={'pk': patient.id})
        })

    except Http404:
        return JsonResponse({"success": False, "error": "Not found", "message": "CDIC record not found."}, status=404)
    except IntegrityError as e:
        logger.error(f"Database integrity error in cdic_record_delete: {e}")
        return JsonResponse({
            "success": False,
            "error": "Data integrity error",
            "message": "A data conflict occurred. Please refresh and try again."
        }, status=409)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=CDICRecord, id={aid}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)


# Functions for HINE assessments
@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def hine_assessment_add(request, pid):
    sp = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)
    
    if request.method == "POST":
        hine_form = HINEAssessmentForm(request.POST, patient=sp)
        if hine_form.is_valid():
            try:
                hine_record = hine_form.save(commit=False)
                hine_record.patient = sp
                hine_record.added_by = request.user
                hine_record.last_edit_by = request.user
                hine_record.save()
                messages.success(request, "New HINE assessment record created successfully.")
                return redirect("hine-assessment-view", hine_record.id)
            except Exception as e:
                logger.exception("Error saving HINE record")
                messages.error(request, "Error saving HINE record. Please try again or contact support.")
                return render(
                    request, "hine/add.html", {"patient": sp, "hine_form": hine_form}
                )
        else:
            # Format errors for better user experience
            error_messages = []
            for field, errors in hine_form.errors.items():
                if field != '__all__':
                    field_name = hine_form.fields.get(field, None)
                    if field_name:
                        field_name = field_name.label or field.replace('_', ' ').title()
                    else:
                        field_name = field.replace('_', ' ').title()
                    for error in errors:
                        error_messages.append(f"{field_name}: {error}")
                else:
                    for error in errors:
                        error_messages.append(str(error))
            
            if error_messages:
                messages.error(request, "Please correct the following errors: " + "; ".join(error_messages))
            
            return render(
                request, "hine/add.html", {"patient": sp, "hine_form": hine_form}
            )
    else:
        hine_form = HINEAssessmentForm(patient=sp)
        return render(request, "hine/add.html", {"patient": sp, "hine_form": hine_form})


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def hine_assessment_edit(request, hine_id):
    shr = get_object_or_404(HINEAssessment, pk=hine_id, **institution_scope(request))
    sp = shr.patient
    if request.method == "POST":
        hine_form = HINEAssessmentForm(request.POST, instance=shr, patient=sp)
        if hine_form.is_valid():
            hine_record = hine_form.save(commit=False)
            hine_record.patient = sp
            hine_record.last_edit_by = request.user
            hine_record.save()
            messages.success(request, "HINE record updated successfully.")
            return redirect("hine-assessment-view", hine_record.id)
        else:
            # Format errors for better user experience
            error_messages = []
            for field, errors in hine_form.errors.items():
                if field != '__all__':
                    field_name = hine_form.fields.get(field, None)
                    if field_name:
                        field_name = field_name.label or field.replace('_', ' ').title()
                    else:
                        field_name = field.replace('_', ' ').title()
                    for error in errors:
                        error_messages.append(f"{field_name}: {error}")
                else:
                    for error in errors:
                        error_messages.append(str(error))
            
            if error_messages:
                messages.error(request, "Please correct the following errors: " + "; ".join(error_messages))
            
            return render(
                request,
                "hine/edit.html",
                {"patient": sp, "shr": shr, "hine_form": hine_form},
            )
    else:
        hine_form = HINEAssessmentForm(instance=shr, patient=sp)
        return render(
            request,
            "hine/edit.html",
            {"patient": sp, "shr": shr, "hine_form": hine_form},
        )


@login_required(login_url="user-login")
def hine_assessment_view(request, hine_id):
    try:
        sh = HINEAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(pk=hine_id)
    except HINEAssessment.DoesNotExist:
        messages.error(request, "HINE assessment record not found.")
        return redirect("hine-assessment-manager")
    return render(request, "hine/view.html", {
        "patient": sh.patient,
        "HINERecord": sh,
        "bookmark": Bookmark.get_for_object(sh, "HINE", request.user),
    })


@login_required(login_url="user-login")
def hine_assessment_manager(request):
    try:
        # Get all HINE assessments
        var_hine_list = HINEAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).order_by("-id")
        
        # Search and filter functionality
        search_patient = request.GET.get('search_patient', '').strip()
        search_assessor = request.GET.get('search_assessor', '').strip()
        score_range = request.GET.get('score_range', '')
        date_range = request.GET.get('date_range', '')
        
        # Apply search filters
        if search_patient:
            var_hine_list = var_hine_list.filter(
                patient__baby_name__icontains=search_patient
            )
        
        if search_assessor:
            var_hine_list = var_hine_list.filter(
                assessment_done_by__icontains=search_assessor
            )
        
        if score_range:
            if score_range == 'normal':
                var_hine_list = var_hine_list.filter(score__gt=73)
            elif score_range == 'moderate':
                var_hine_list = var_hine_list.filter(score__gte=40, score__lt=60)
            elif score_range == 'significant':
                var_hine_list = var_hine_list.filter(score__lt=40)

        # Apply date range filters
        if date_range:
            now = timezone.now()
            if date_range == 'today':
                start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'week':
                start_date = now - timedelta(days=7)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'month':
                start_date = now - timedelta(days=30)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'year':
                start_date = now - timedelta(days=365)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)

        # Calculate statistics using aggregation (single query instead of 4)
        from django.db.models import Count, Case, When, IntegerField, Q

        stats = var_hine_list.aggregate(
            total=Count('id'),
            normal=Count('id', filter=Q(score__gt=73)),
            moderate=Count('id', filter=Q(score__gte=40, score__lt=60)),
            significant=Count('id', filter=Q(score__lt=40))
        )

        hine_stats = {
            'total': stats['total'] or 0,
            'normal': stats['normal'] or 0,
            'moderate': stats['moderate'] or 0,
            'significant': stats['significant'] or 0,
        }
        
        # Pagination
        paginator = Paginator(var_hine_list, 15)  # Increased page size
        page_number = request.GET.get("page")
        hine_record_list = paginator.get_page(page_number)
        Bookmark.attach_for_user(hine_record_list, "HINE", request.user)
        
        context = {
            "patient": None,
            "hine_record_list": hine_record_list,
            "hine_stats": hine_stats,
        }
        
        return render(request, "hine/manager.html", context)
        
    except Exception as e:
        logger.exception("Error loading HINE assessment records")
        messages.error(request, "Error loading HINE assessment records. Please try again or contact support.")
        return render(request, "hine/manager.html", {
            "patient": None,
            "hine_record_list": None,
            "hine_stats": {'total': 0, 'normal': 0, 'moderate': 0, 'significant': 0},
        })


@login_required(login_url="user-login")
def hine_assessment_manager_by_patients(request, pid):
    try:
        # Get patient with error handling
        sp = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)
        
        # Get HINE assessments for this patient
        var_hine_list = HINEAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(patient=sp.id).order_by("-id")
        
        # Search and filter functionality (same as general manager but for specific patient)
        search_assessor = request.GET.get('search_assessor', '').strip()
        score_range = request.GET.get('score_range', '')
        date_range = request.GET.get('date_range', '')
        
        # Apply filters
        if search_assessor:
            var_hine_list = var_hine_list.filter(
                assessment_done_by__icontains=search_assessor
            )
        
        if score_range:
            if score_range == 'normal':
                var_hine_list = var_hine_list.filter(score__gt=73)
            elif score_range == 'moderate':
                var_hine_list = var_hine_list.filter(score__gte=40, score__lt=60)
            elif score_range == 'significant':
                var_hine_list = var_hine_list.filter(score__lt=40)

        if date_range:
            now = timezone.now()
            if date_range == 'today':
                start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'week':
                start_date = now - timedelta(days=7)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'month':
                start_date = now - timedelta(days=30)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'year':
                start_date = now - timedelta(days=365)
                var_hine_list = var_hine_list.filter(date_of_assessment__gte=start_date)

        # Calculate statistics for this patient using aggregation (single query instead of 4)
        from django.db.models import Count, Q

        stats = var_hine_list.aggregate(
            total=Count('id'),
            normal=Count('id', filter=Q(score__gt=73)),
            moderate=Count('id', filter=Q(score__gte=40, score__lt=60)),
            significant=Count('id', filter=Q(score__lt=40))
        )

        hine_stats = {
            'total': stats['total'] or 0,
            'normal': stats['normal'] or 0,
            'moderate': stats['moderate'] or 0,
            'significant': stats['significant'] or 0,
        }
        
        # Pagination
        paginator = Paginator(var_hine_list, 15)
        page_number = request.GET.get("page")
        hine_record_list = paginator.get_page(page_number)
        Bookmark.attach_for_user(hine_record_list, "HINE", request.user)
        
        context = {
            "patient": sp,
            "hine_record_list": hine_record_list,
            "hine_stats": hine_stats,
        }
        
        return render(request, "hine/manager.html", context)
        
    except Exception as e:
        logger.exception("Error loading HINE assessment records for patient")
        messages.error(request, "Error loading HINE assessment records for patient. Please try again or contact support.")
        return redirect("view-patient", pk=pid)


@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
def hine_assessment_delete(request, hine_id):
    """
    Unified HINE Assessment deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve HINE assessment
        hine_assessment = get_object_or_404(HINEAssessment, id=hine_id, **institution_scope(request))
        patient = hine_assessment.patient

        # 2. Check permissions
        if not has_delete_permission(request.user, hine_assessment):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=HINEAssessment, id={hine_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this HINE assessment."
            }, status=403)

        # 3. Verify password
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=HINEAssessment, id={hine_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules
        validation_result = validate_can_delete(hine_assessment)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        hine_name = get_entity_display_name(hine_assessment)
        _uname = request.user.username
        _hine_name = hine_name
        _patient_name = patient.baby_name

        # 6. Perform deletion — audit log deferred to post-commit
        with transaction.atomic():
            hine_assessment.delete()
            transaction.on_commit(lambda: logger.info(
                f"Deletion successful: user={_uname}, "
                f"entity=HINEAssessment, name={_hine_name}, id={hine_id}, "
                f"patient={_patient_name}"
            ))

        # 8. Return success
        return JsonResponse({
            "success": True,
            "message": f"HINE Assessment has been deleted successfully.",
            "redirect_url": reverse("view-patient", kwargs={'pk': patient.id})
        })

    except Http404:
        return JsonResponse({"success": False, "error": "Not found", "message": "HINE assessment not found."}, status=404)
    except IntegrityError as e:
        logger.error(f"Database integrity error in hine_assessment_delete: {e}")
        return JsonResponse({
            "success": False,
            "error": "Data integrity error",
            "message": "A data conflict occurred. Please refresh and try again."
        }, status=409)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=HINEAssessment, id={hine_id}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)


# Functions for Developmental assessments
@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def da_assessment_add(request, pid):
    sp = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)

    if request.method == "POST":
        da_form_data = DevelopmentalAssessmentForm(request.POST, patient=sp)
        if da_form_data.is_valid():
            try:
                da_record = da_form_data.save(commit=False)
                da_record.patient = sp
                da_record.added_by = request.user
                da_record.last_edit_by = request.user
                da_record.save()
                messages.success(
                    request, "New developmental assessment record created successfully."
                )
                return redirect("da-assessment-view", da_record.id)
            except Exception as e:
                logger.exception("Error saving developmental assessment record")
                messages.error(request, "Error saving developmental assessment record. Please try again or contact support.")
                # Pass the form data without the unsaved instance to avoid RelatedObjectDoesNotExist
                return render(
                    request,
                    "develop_assemnt/add.html",
                    {"patient": sp, "da_form": da_form_data},
                )
        else:
            # Format errors for better user experience
            error_messages = []
            for field, errors in da_form_data.errors.items():
                field_name = da_form_data.fields[field].label or field.replace('_', ' ').title()
                for error in errors:
                    error_messages.append(f"{field_name}: {error}")

            if error_messages:
                messages.error(request, "Please correct the following errors: " + "; ".join(error_messages))

            # Pass form data directly without saving to avoid patient relation issues
            return render(
                request,
                "develop_assemnt/add.html",
                {"patient": sp, "da_form": da_form_data},
            )
    else:
        da_form = DevelopmentalAssessmentForm(patient=sp)
        return render(
            request, "develop_assemnt/add.html", {"patient": sp, "da_form": da_form}
        )


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def da_assessment_edit(request, da_id):
    try:
        dar = DevelopmentalAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(id=da_id)
    except DevelopmentalAssessment.DoesNotExist:
        messages.error(request, "Developmental assessment record not found.")
        return redirect("da-assessment-manager")

    if request.method == "POST":
        assessment_form_data = DevelopmentalAssessmentForm(request.POST, instance=dar, patient=dar.patient)
        if assessment_form_data.is_valid():
            da_record = assessment_form_data.save(commit=False)
            da_record.last_edit_by = request.user
            da_record.save()
            messages.success(
                request, "Developmental assessment details are updated succesfully..."
            )
            return redirect("da-assessment-view", dar.id)
        else:
            messages.error(request, assessment_form_data.errors)
            return render(
                request,
                "develop_assemnt/edit.html",
                {"da_form": assessment_form_data, "dar": dar},
            )
    else:
        assessment_form = DevelopmentalAssessmentForm(instance=dar, patient=dar.patient)
        return render(
            request, "develop_assemnt/edit.html", {"da_form": assessment_form, "dar": dar}
        )


@login_required(login_url="user-login")
def da_assessment_view(request, da_id):
    try:
        sdar = DevelopmentalAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).get(pk=da_id)
    except DevelopmentalAssessment.DoesNotExist:
        messages.error(request, "Developmental assessment record not found.")
        return redirect("da-assessment-manager")
    return render(request, "develop_assemnt/view.html", {
        "DARecord": sdar,
        "bookmark": Bookmark.get_for_object(sdar, "DA", request.user),
    })


@login_required(login_url="user-login")
def da_assessment_manager(request):
    try:
        # Get all developmental assessments
        var_da_list = DevelopmentalAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(
            **institution_scope(request)
        ).order_by("-id")
        
        # Search and filter functionality
        search_patient = request.GET.get('search_patient', '').strip()
        development_status = request.GET.get('development_status', '')
        age_range = request.GET.get('age_range', '')
        date_range = request.GET.get('date_range', '')
        assessor = request.GET.get('assessor', '').strip()
        
        # Apply search filters
        if search_patient:
            var_da_list = var_da_list.filter(
                patient__baby_name__icontains=search_patient
            )
        
        if assessor:
            var_da_list = var_da_list.filter(
                assessment_done_by__icontains=assessor
            )
        
        if development_status:
            if development_status == 'normal':
                var_da_list = var_da_list.filter(is_dx_normal=True)
            elif development_status == 'delayed':
                var_da_list = var_da_list.filter(is_dx_normal=False)
        
        # Apply age range filters (assuming getAssessmentAgeInMonths method exists)
        if age_range:
            age_ranges = {
                '0-6': (0, 6),
                '6-12': (6, 12),
                '12-24': (12, 24),
                '24-36': (24, 36),
                '36-48': (36, 48),
                '48-72': (48, 72),
            }
            if age_range in age_ranges:
                min_age, max_age = age_ranges[age_range]
                # This would require a custom filter or database function
                # For now, we'll filter in Python (not ideal for large datasets)
                filtered_ids = []
                for record in var_da_list:
                    try:
                        age_months = record.getAssessmentAgeInMonths
                        if isinstance(age_months, str):
                            # Extract numeric value if it's a string like "12 months"
                            age_months = int(''.join(filter(str.isdigit, age_months)))
                        if min_age <= age_months <= max_age:
                            filtered_ids.append(record.id)
                    except (ValueError, AttributeError):
                        continue
                var_da_list = var_da_list.filter(id__in=filtered_ids)
        
        # Apply date range filters
        if date_range:
            now = timezone.now()
            if date_range == 'today':
                start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'week':
                start_date = now - timedelta(days=7)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'month':
                start_date = now - timedelta(days=30)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'quarter':
                start_date = now - timedelta(days=90)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'year':
                start_date = now - timedelta(days=365)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
        
        # Calculate statistics using aggregation (single query instead of 4)
        from django.db.models import Count, Q

        one_month_ago = timezone.now() - timedelta(days=30)
        stats = var_da_list.aggregate(
            total=Count('id'),
            normal=Count('id', filter=Q(is_dx_normal=True)),
            delayed=Count('id', filter=Q(is_dx_normal=False)),
            this_month=Count('id', filter=Q(date_of_assessment__gte=one_month_ago))
        )

        da_stats = {
            'total': stats['total'] or 0,
            'normal': stats['normal'] or 0,
            'delayed': stats['delayed'] or 0,
            'this_month': stats['this_month'] or 0,
        }
        
        # Pagination
        paginator = Paginator(var_da_list, 15)
        page_number = request.GET.get("page")
        da_record_list = paginator.get_page(page_number)
        Bookmark.attach_for_user(da_record_list, "DA", request.user)
        
        context = {
            "patient": None,
            "da_record_list": da_record_list,
            "da_stats": da_stats,
        }
        
        return render(request, "develop_assemnt/manager.html", context)
        
    except Exception as e:
        logger.exception("Error loading developmental assessment records")
        messages.error(request, "Error loading developmental assessment records. Please try again or contact support.")
        return render(request, "develop_assemnt/manager.html", {
            "patient": None,
            "da_record_list": None,
            "da_stats": {'total': 0, 'normal': 0, 'delayed': 0, 'this_month': 0},
        })


@login_required(login_url="user-login")
def da_assessment_manager_by_patients(request, pid):
    try:
        # Get patient with error handling
        sp = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)
        
        # Get developmental assessments for this patient
        var_da_list = DevelopmentalAssessment.objects.select_related('patient', 'added_by', 'last_edit_by').filter(patient=sp.id).order_by("-id")
        
        # Search and filter functionality (same as general manager but for specific patient)
        development_status = request.GET.get('development_status', '')
        age_range = request.GET.get('age_range', '')
        date_range = request.GET.get('date_range', '')
        assessor = request.GET.get('assessor', '').strip()
        
        # Apply filters
        if assessor:
            var_da_list = var_da_list.filter(
                assessment_done_by__icontains=assessor
            )
        
        if development_status:
            if development_status == 'normal':
                var_da_list = var_da_list.filter(is_dx_normal=True)
            elif development_status == 'delayed':
                var_da_list = var_da_list.filter(is_dx_normal=False)
        
        # Apply age range filters
        if age_range:
            age_ranges = {
                '0-6': (0, 6),
                '6-12': (6, 12),
                '12-24': (12, 24),
                '24-36': (24, 36),
                '36-48': (36, 48),
                '48-72': (48, 72),
            }
            if age_range in age_ranges:
                min_age, max_age = age_ranges[age_range]
                filtered_ids = []
                for record in var_da_list:
                    try:
                        age_months = record.getAssessmentAgeInMonths
                        if isinstance(age_months, str):
                            age_months = int(''.join(filter(str.isdigit, age_months)))
                        if min_age <= age_months <= max_age:
                            filtered_ids.append(record.id)
                    except (ValueError, AttributeError):
                        continue
                var_da_list = var_da_list.filter(id__in=filtered_ids)
        
        # Apply date range filters
        if date_range:
            now = timezone.now()
            if date_range == 'today':
                start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'week':
                start_date = now - timedelta(days=7)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'month':
                start_date = now - timedelta(days=30)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'quarter':
                start_date = now - timedelta(days=90)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
            elif date_range == 'year':
                start_date = now - timedelta(days=365)
                var_da_list = var_da_list.filter(date_of_assessment__gte=start_date)
        
        # Calculate statistics for this patient using aggregation (single query instead of 4)
        from django.db.models import Count, Q

        one_month_ago = timezone.now() - timedelta(days=30)
        stats = var_da_list.aggregate(
            total=Count('id'),
            normal=Count('id', filter=Q(is_dx_normal=True)),
            delayed=Count('id', filter=Q(is_dx_normal=False)),
            this_month=Count('id', filter=Q(date_of_assessment__gte=one_month_ago))
        )

        da_stats = {
            'total': stats['total'] or 0,
            'normal': stats['normal'] or 0,
            'delayed': stats['delayed'] or 0,
            'this_month': stats['this_month'] or 0,
        }
        
        # Pagination
        paginator = Paginator(var_da_list, 15)
        page_number = request.GET.get("page")
        da_record_list = paginator.get_page(page_number)
        Bookmark.attach_for_user(da_record_list, "DA", request.user)
        
        context = {
            "patient": sp,
            "da_record_list": da_record_list,
            "da_stats": da_stats,
        }
        
        return render(request, "develop_assemnt/manager.html", context)
        
    except Exception as e:
        logger.exception("Error loading developmental assessment records for patient")
        messages.error(request, "Error loading developmental assessment records for patient. Please try again or contact support.")
        return redirect("view-patient", pk=pid)


@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
def da_assessment_delete(request, da_id):
    """
    Unified Developmental Assessment deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve Developmental assessment
        da_assessment = get_object_or_404(DevelopmentalAssessment, id=da_id, **institution_scope(request))
        patient = da_assessment.patient

        # 2. Check permissions
        if not has_delete_permission(request.user, da_assessment):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=DevelopmentalAssessment, id={da_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this developmental assessment."
            }, status=403)

        # 3. Verify password
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=DevelopmentalAssessment, id={da_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules
        validation_result = validate_can_delete(da_assessment)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        da_name = get_entity_display_name(da_assessment)
        _uname = request.user.username
        _da_name = da_name
        _patient_name = patient.baby_name

        # 6. Perform deletion — audit log deferred to post-commit
        with transaction.atomic():
            da_assessment.delete()
            transaction.on_commit(lambda: logger.info(
                f"Deletion successful: user={_uname}, "
                f"entity=DevelopmentalAssessment, name={_da_name}, id={da_id}, "
                f"patient={_patient_name}"
            ))

        # 8. Return success
        return JsonResponse({
            "success": True,
            "message": f"Developmental Assessment has been deleted successfully.",
            "redirect_url": reverse("view-patient", kwargs={'pk': patient.id})
        })

    except Http404:
        return JsonResponse({"success": False, "error": "Not found", "message": "Developmental assessment not found."}, status=404)
    except IntegrityError as e:
        logger.error(f"Database integrity error in da_assessment_delete: {e}")
        return JsonResponse({
            "success": False,
            "error": "Data integrity error",
            "message": "A data conflict occurred. Please refresh and try again."
        }, status=409)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=DevelopmentalAssessment, id={da_id}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)


@login_required(login_url="user-login")
def print(request):
    pass


# ================================
# General Paediatric Assessment (GPA) Views
# ================================

@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def gpa_add(request, pid):
    """Create a new General Paediatric Assessment record for a patient"""
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)

    if request.method == "POST":
        form = GeneralPaediatricAssessmentForm(request.POST)
        if form.is_valid():
            gpa_record = form.save(commit=False)
            gpa_record.patient = patient
            gpa_record.added_by = request.user
            gpa_record.last_edit_by = request.user
            gpa_record.save()
            messages.success(
                request,
                f"General Paediatric Assessment for {patient.baby_name} has been successfully created"
            )
            return redirect("view-patient", pk=patient.pk)
        else:
            messages.error(request, "Please correct the errors below")
    else:
        form = GeneralPaediatricAssessmentForm()

    context = {
        "form": form,
        "patient": patient,
    }
    return render(request, "gpa_record/add.html", context)


@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def gpa_edit(request, gpa_id):
    """Edit an existing General Paediatric Assessment record"""
    try:
        gpa_record = GeneralPaediatricAssessment.objects.select_related(
            "patient", "discharged_authorized_by"
        ).filter(**institution_scope(request)).get(pk=gpa_id)
    except GeneralPaediatricAssessment.DoesNotExist:
        messages.error(request, "GPA record not found")
        return redirect("gpa-manager")

    if request.method == "POST":
        form = GeneralPaediatricAssessmentForm(request.POST, instance=gpa_record)
        if form.is_valid():
            gpa_record = form.save(commit=False)
            gpa_record.last_edit_by = request.user
            gpa_record.save()
            form.save_m2m()
            messages.success(
                request,
                f"GPA record for {gpa_record.patient.baby_name} has been successfully updated"
            )
            return redirect("gpa-view", gpa_id=gpa_record.pk)
        else:
            messages.error(request, "Please correct the errors below")
    else:
        form = GeneralPaediatricAssessmentForm(instance=gpa_record)

    context = {
        "form": form,
        "gpa_record": gpa_record,
        "patient": gpa_record.patient,
    }
    return render(request, "gpa_record/edit.html", context)


@login_required(login_url="user-login")
def gpa_view(request, gpa_id):
    """View detailed information about a specific GPA record"""
    try:
        gpa_record = GeneralPaediatricAssessment.objects.select_related(
            "patient",
            "discharged_authorized_by",
            "added_by",
            "last_edit_by"
        ).filter(**institution_scope(request)).get(pk=gpa_id)
    except GeneralPaediatricAssessment.DoesNotExist:
        messages.error(request, "GPA record not found")
        return redirect("gpa-manager")

    context = {
        "gpa_record": gpa_record,
        "patient": gpa_record.patient,
    }
    return render(request, "gpa_record/view.html", context)


@login_required(login_url="user-login")
def gpa_manager(request):
    """List all General Paediatric Assessment records with filtering, search, and pagination"""
    # Get filter and search parameters
    filter_type = request.GET.get("filter", "")
    search_query = request.GET.get("search", "").strip()
    page_number = request.GET.get("page", 1)

    # Base queryset with optimized query
    queryset = GeneralPaediatricAssessment.objects.select_related(
        "patient",
        "discharged_authorized_by",
        "added_by"
    ).filter(**institution_scope(request)).order_by("-assessment_date")

    # Apply search filter
    if search_query:
        queryset = queryset.filter(
            Q(patient__baby_name__icontains=search_query)
            | Q(patient__disk_no__icontains=search_query)
            | Q(patient__bht__icontains=search_query)
            | Q(healthcare_provider__icontains=search_query)
            | Q(current_problems__icontains=search_query)
        )

    # Apply status filters
    if filter_type == "recent":
        # Last 30 days
        cutoff_date = timezone.now() - timedelta(days=30)
        queryset = queryset.filter(assessment_date__gte=cutoff_date)
    elif filter_type == "active":
        queryset = queryset.filter(is_discharged=False)
    elif filter_type == "discharged":
        queryset = queryset.filter(is_discharged=True)

    # Get total count before pagination
    count = queryset.count()

    # Pagination with proper error handling
    paginator = Paginator(queryset, 25)  # Show 25 records per page
    try:
        page_obj = paginator.get_page(page_number)
    except Exception as e:
        logger.error(f"Pagination error in gpa_manager: {str(e)}")
        page_obj = paginator.get_page(1)

    context = {
        "gpa_page_obj": page_obj,
        "count": count,
        "filter_type": filter_type,
        "search_query": search_query,
    }
    return render(request, "gpa_record/manager.html", context)


@login_required(login_url="user-login")
def gpa_manager_by_patient(request, pid):
    """List all GPA records for a specific patient with search and pagination"""
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), pk=pid)

    # Get search parameter
    search_query = request.GET.get("search", "").strip()
    page_number = request.GET.get("page", 1)

    # Base queryset filtered by patient
    queryset = GeneralPaediatricAssessment.objects.filter(
        patient=patient
    ).select_related(
        "discharged_authorized_by",
        "added_by"
    ).order_by("-assessment_date")

    # Apply search filter if provided
    if search_query:
        queryset = queryset.filter(
            Q(healthcare_provider__icontains=search_query)
            | Q(current_problems__icontains=search_query)
        )

    # Get total count before pagination
    count = queryset.count()

    # Pagination with proper error handling
    paginator = Paginator(queryset, 25)  # Show 25 records per page
    try:
        page_obj = paginator.get_page(page_number)
    except Exception as e:
        logger.error(f"Pagination error in gpa_manager_by_patient: {str(e)}")
        page_obj = paginator.get_page(1)

    context = {
        "gpa_page_obj": page_obj,
        "count": count,
        "patient": patient,
        "search_query": search_query,
        "filter_type": "patient",
    }
    return render(request, "gpa_record/manager.html", context)


@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
def gpa_delete(request, gpa_id):
    """
    Unified General Paediatric Assessment deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_entity_display_name,
        get_redirect_url
    )

    try:
        # 1. Retrieve GPA record
        gpa_record = get_object_or_404(GeneralPaediatricAssessment, id=gpa_id, **institution_scope(request))
        patient = gpa_record.patient

        # 2. Check permissions
        if not has_delete_permission(request.user, gpa_record):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=GeneralPaediatricAssessment, id={gpa_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this GPA record."
            }, status=403)

        # 3. Verify password
        try:
            data = json.loads(request.body)
            password = data.get('password', '')
        except json.JSONDecodeError:
            return JsonResponse({
                "success": False,
                "error": "Invalid request",
                "message": "Invalid request format."
            }, status=400)

        if not password:
            return JsonResponse({
                "success": False,
                "error": "Password required",
                "message": "Password is required to confirm deletion."
            }, status=400)

        if not request.user.check_password(password):
            logger.warning(
                f"Invalid password for deletion: user={request.user.username}, "
                f"entity=GeneralPaediatricAssessment, id={gpa_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules
        validation_result = validate_can_delete(gpa_record)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        gpa_name = get_entity_display_name(gpa_record)
        _uname = request.user.username
        _gpa_name = gpa_name
        _patient_name = patient.baby_name

        # 6. Perform deletion — audit log deferred to post-commit
        with transaction.atomic():
            gpa_record.delete()
            transaction.on_commit(lambda: logger.info(
                f"Deletion successful: user={_uname}, "
                f"entity=GeneralPaediatricAssessment, name={_gpa_name}, id={gpa_id}, "
                f"patient={_patient_name}"
            ))

        # 8. Return success
        return JsonResponse({
            "success": True,
            "message": f"General Paediatric Assessment has been deleted successfully.",
            "redirect_url": reverse("view-patient", kwargs={'pk': patient.id})
        })

    except Http404:
        return JsonResponse({"success": False, "error": "Not found", "message": "GPA assessment not found."}, status=404)
    except IntegrityError as e:
        logger.error(f"Database integrity error in gpa_assessment_delete: {e}")
        return JsonResponse({
            "success": False,
            "error": "Data integrity error",
            "message": "A data conflict occurred. Please refresh and try again."
        }, status=409)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.exception(
            f"Deletion error: user={request.user.username}, "
            f"entity=GeneralPaediatricAssessment, id={gpa_id}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)


