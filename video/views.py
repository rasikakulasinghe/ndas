"""
Enhanced video views with complete upload and processing functionality.
"""

import json
import logging
from datetime import datetime
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django_ratelimit.decorators import ratelimit
from django.http import JsonResponse, HttpResponseForbidden, Http404
from django.core.paginator import Paginator
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse
from django.core.exceptions import PermissionDenied, ValidationError

from institution.media_move import rehome_if_moved
from patients.models import Bookmark, Patient
from users.models import CustomUser
from . import metadata_jobs
from .models import Video
from ndas.custom_codes.custom_methods import get_scoped_institution, institution_scope
from .forms import DUPLICATE_VIDEO_MESSAGE, VideoForm
from ndas.custom_codes.error_handlers import handle_view_errors

logger = logging.getLogger(__name__)


def _add_save_error(form, error):
    """Show why the model refused the save, at the field if the form has it."""
    if hasattr(error, 'error_dict'):
        for field, field_errors in error.error_dict.items():
            form.add_error(field if field in form.fields else None, field_errors)
    else:
        form.add_error(None, error)


def _add_integrity_error(form, error):
    """Another request may store the same video after this form was checked."""
    if form.is_duplicate():
        form.add_error('title', DUPLICATE_VIDEO_MESSAGE)
    else:
        logger.error("Integrity error while saving a video: %s", error)
        form.add_error(None, "The video could not be saved. Please try again.")


@handle_view_errors(redirect_url='video:manager', error_message='Error adding video')
@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def video_add(request, patient_id):
    """Enhanced video upload with proper form handling and progress tracking"""
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=patient_id)

    if request.method == "POST":
        # The patient is set first: the form checks the birth date and duplicates
        form = VideoForm(request.POST, request.FILES, instance=Video(patient=patient))

        if form.is_valid():
            try:
                video = form.save(commit=False)
                video.added_by = request.user
                video.last_edit_by = request.user
                video.save()
                # The patient may have been moved while the file was uploading
                rehome_if_moved(video)
                metadata_jobs.schedule(video.id)

                logger.info(f"Video uploaded successfully: {video.id} by user {request.user.id}")

                # Prepare response data
                response_data = {
                    "success": True,
                    "msg": "Video uploaded successfully!",
                    "f_id": video.id,
                    "video_title": video.title,
                    "file_size": video.file_size_mb,
                    "redirect_url": reverse("video:view", kwargs={"video_id": video.id}),
                }

                # For AJAX requests, return JSON response
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse(response_data)
                else:
                    # For regular form submissions, redirect with success message
                    messages.success(request, response_data["msg"])
                    return redirect("video:view", video_id=video.id)

            except ValidationError as e:
                logger.error(f"Validation error in video upload: {e}")
                _add_save_error(form, e)
            except IntegrityError as e:
                _add_integrity_error(form, e)
            except Exception as e:
                logger.error(f"Unexpected error in video upload: {e}")
                form.add_error(None, "An unexpected error occurred during upload.")

        # Form has errors
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            # Convert form errors to a more readable format for AJAX
            errors = {}
            for field, error_list in form.errors.items():
                if field == '__all__':
                    errors['general'] = error_list
                else:
                    errors[field] = error_list
            
            return JsonResponse({
                "success": False, 
                "errors": errors,
                "msg": "Please correct the errors and try again."
            })
        else:
            for error in form.non_field_errors():
                messages.error(request, error)
            messages.error(request, "Please correct the errors below.")
    else:
        # GET request - show the upload form
        form = VideoForm()

    context = {
        "patient": patient,
        "today": timezone.now().strftime("%Y-%m-%d"),
        "video_form": form,
        "page_title": f"Upload Video - {patient.baby_name}",
    }
    return render(request, "video/add.html", context)


@login_required(login_url="user-login")
def video_view(request, video_id):
    """View video details and player: open to everyone in the patient's institution"""
    video = get_object_or_404(Video.objects.with_assessment_status(), id=video_id, **institution_scope(request))

    # Check for existing bookmark
    bookmark = Bookmark.get_for_object(video, "Video", request.user)

    # Video is new when no GM assessment uses it (annotated by with_assessment_status)
    is_new_file = not video.is_assessed

    context = {
        "video": video,
        "file": video,  # For backward compatibility with template
        "patient": video.patient,
        "bookmark": bookmark,
        "is_new_file": is_new_file,
        "page_title": f"Video: {video.title}",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Patient", "url": reverse("view-patient", args=[video.patient.id])},
            {"name": "Video", "url": None},
        ],
    }

    return render(request, "video/view.html", context)


@handle_view_errors(redirect_url='video:manager', error_message='Error editing video')
@ratelimit(key='user', rate='10/m', method='POST')
@ratelimit(key='ip', rate='20/m', method='POST')
@login_required(login_url="user-login")
def video_edit(request, video_id):
    """Edit video details with enhanced validation and error handling"""
    video = get_object_or_404(Video, id=video_id, **institution_scope(request))

    # Check permissions
    if not request.user.is_superuser and video.added_by != request.user:
        messages.error(request, "You do not have permission to edit this video.")
        return redirect("manage-patients")

    if request.method == "POST":
        # Read before the form is built: validation assigns the upload to
        # `video.video_file`, after which the old name is gone.
        old_file_name = video.video_file.name if video.video_file else None
        old_file_storage = video.video_file.storage if video.video_file else None
        form = VideoForm(request.POST, request.FILES, instance=video)

        if form.is_valid():
            try:
                updated_video = form.save(commit=False)
                updated_video.last_edit_by = request.user

                if 'video_file' in request.FILES:
                    updated_video.save()
                    rehome_if_moved(updated_video)
                    metadata_jobs.schedule(updated_video.id)
                    # Delete the superseded file once the new one is stored
                    if old_file_name and old_file_name != updated_video.video_file.name:
                        try:
                            if old_file_storage.exists(old_file_name):
                                old_file_storage.delete(old_file_name)
                        except Exception:
                            logger.warning("Could not delete superseded video file %s", old_file_name, exc_info=True)
                else:
                    # Only what this page changes: a patient move renames the
                    # file, and the metadata job writes the length and status
                    updated_video.save(update_fields=[
                        'title', 'recorded_on', 'description', 'last_edit_by', 'updated_at',
                    ])

                logger.info(f"Video updated successfully: {video.id} by user {request.user.id}")
                messages.success(request, "Video information updated successfully.")
                
                # Return JSON for AJAX requests
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({
                        "success": True,
                        "msg": "Video updated successfully!",
                        "redirect_url": reverse("video:view", kwargs={"video_id": video.id}),
                    })
                
                return redirect("video:view", video_id=video.id)
                
            except ValidationError as e:
                logger.error(f"Validation error in video edit: {e}")
                _add_save_error(form, e)
            except IntegrityError as e:
                _add_integrity_error(form, e)
            except Exception as e:
                logger.error(f"Unexpected error in video edit: {e}")
                form.add_error(None, "An unexpected error occurred during update.")

        # Return JSON errors for AJAX requests
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            errors = {}
            for field, error_list in form.errors.items():
                if field == '__all__':
                    errors['general'] = error_list
                else:
                    errors[field] = error_list
            
            return JsonResponse({
                "success": False, 
                "errors": errors,
                "msg": "Please correct the errors and try again."
            })
        for error in form.non_field_errors():
            messages.error(request, error)
        messages.error(request, "Please correct the errors below.")
        # The form wrote the refused values to `video`; the page shows the saved ones
        video.refresh_from_db()
    else:
        form = VideoForm(instance=video)

    context = {
        "video": video,
        "file": video,  # For backward compatibility
        "patient": video.patient,
        "video_form": form,
        "page_title": f"Edit Video - {video.title}",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Patient", "url": reverse("view-patient", args=[video.patient.id])},
            {"name": "Video", "url": reverse("video:view", args=[video.id])},
            {"name": "Edit", "url": None},
        ],
    }

    return render(request, "video/edit.html", context)


def _parse_date(request, name, label):
    """The date in GET parameter `name`, or None (with a warning if it is not a date)."""
    value = request.GET.get(name, "")
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        logger.warning("Invalid %s format: %s", name, value)
        messages.warning(request, f"Invalid '{label}' date format. Please use YYYY-MM-DD format.")
        return None


def _render_video_list(request, list_url, context, patient=None, new_only=False):
    """
    The three video lists: all videos, one patient's videos and new videos.

    They share the page, so they share its filters. `list_url` is the list
    without filters.
    """
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    videos = Video.objects.with_assessment_status().filter(
        patient__in=Patient.objects.for_institution(get_scoped_institution(request))
    )
    if patient is not None:
        videos = videos.filter(patient=patient)
    if new_only:
        videos = videos.filter(is_assessed=False)

    # Everyone who uploaded a video of this list, for the filter dropdown
    uploaders = (
        CustomUser.objects.filter(pk__in=videos.order_by().values("added_by"))
        .only("id", "username", "first_name", "last_name")
        .order_by("first_name", "last_name")
    )

    search_query = request.GET.get("search", "").strip()
    if search_query:
        matches = Q(title__icontains=search_query) | Q(description__icontains=search_query)
        if patient is None:
            matches |= Q(patient__baby_name__icontains=search_query)
            matches |= Q(patient__disk_no__icontains=search_query)
        videos = videos.filter(matches)

    # The list of new videos has no status filter
    status_filter = "" if new_only else request.GET.get("status", "")
    if status_filter in ("new", "assessed"):
        videos = videos.filter(is_assessed=(status_filter == "assessed"))

    uploader_filter = request.GET.get("uploader", "")
    if uploader_filter:
        try:
            videos = videos.filter(added_by_id=int(uploader_filter))
        except ValueError:
            logger.warning("Invalid uploader filter value: %s", uploader_filter)
            messages.warning(request, "Invalid uploader filter. Showing all uploaders.")

    date_from = _parse_date(request, "date_from", "from")
    if date_from:
        videos = videos.filter(recorded_on__date__gte=date_from)
    date_to = _parse_date(request, "date_to", "to")
    if date_to:
        videos = videos.filter(recorded_on__date__lte=date_to)

    bookmarked_filter = request.GET.get("bookmarked_only", "")
    if bookmarked_filter:
        videos = videos.filter(
            id__in=Bookmark.get_by_user(request.user, "Video").values_list("object_id", flat=True)
        )

    paginator = Paginator(
        videos.select_related("patient", "added_by", "last_edit_by")
        .order_by("-recorded_on", "-created_at"),
        25,
    )
    page_obj = paginator.get_page(request.GET.get("page", 1))
    Bookmark.attach_for_user(page_obj, "Video", request.user)

    return render(request, "video/manager.html", {
        "file_list": page_obj,  # Keep for template compatibility
        "videos": page_obj,
        "patient": patient,
        "new_only": new_only,
        "list_url": list_url,
        "search_query": search_query,
        "status_filter": status_filter,
        "uploader_filter": uploader_filter,
        "date_from": request.GET.get("date_from", ""),
        "date_to": request.GET.get("date_to", ""),
        "bookmarked_filter": bookmarked_filter,
        "uploaders": uploaders,
        "total_count": paginator.count,
        **context,
    })


@login_required(login_url="user-login")
def video_manager(request):
    """All videos of the institution"""
    return _render_video_list(request, reverse("video:manager"), {
        "page_title": "Video Manager",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Video Manager", "url": None},
        ],
    })


@login_required(login_url="user-login")
def video_manager_new_only(request):
    """Only videos that no assessment uses"""
    return _render_video_list(request, reverse("video:manager-new-only"), {
        "page_title": "New Videos Manager",
        "subtitle": "Videos not yet used in assessments",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Video Manager", "url": reverse("video:manager")},
            {"name": "New Videos", "url": None},
        ],
    }, new_only=True)


@login_required(login_url="user-login")
def video_manager_by_patient(request, patient_id):
    """The videos of one patient"""
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    patient = get_object_or_404(Patient.objects.for_institution(get_scoped_institution(request)), id=patient_id)
    return _render_video_list(request, reverse("video:manager-by-patient", args=[patient.id]), {
        "page_title": f"Videos for {patient.baby_name}",
        "subtitle": f"Disk No: {patient.disk_no or 'N/A'}",
        "breadcrumbs": [
            {"name": "Dashboard", "url": reverse("home")},
            {"name": "Patient Manager", "url": reverse("manage-patients")},
            {
                "name": patient.baby_name,
                "url": reverse("view-patient", args=[patient.id]),
            },
            {"name": "Videos", "url": None},
        ],
    }, patient=patient)


@handle_view_errors(redirect_url='video:manager', error_message='Error loading delete confirmation')
@login_required(login_url="user-login")
def video_delete_confirm(request, video_id):
    """Video delete confirmation page"""
    try:
        video = get_object_or_404(Video, id=video_id, **institution_scope(request))

        # Check permissions
        if not request.user.is_superuser and video.added_by != request.user:
            messages.error(request, "You do not have permission to delete this video.")
            return redirect("video:manager")

        # Check if video is used in assessments
        from patients.models import GMAssessment

        assessments_count = GMAssessment.objects.filter(video_file=video).count()

        context = {
            "video": video,
            "patient": video.patient,
            "assessments_count": assessments_count,
            "can_delete": assessments_count == 0,
        }

        return render(request, "video/delete-confirm.html", context)

    except (Http404, PermissionDenied):
        raise
    except Exception as e:
        logger.error(f"Error in video_delete_confirm: {str(e)}")
        messages.error(request, "An error occurred while loading the video.")
        return redirect("video:manager")


@handle_view_errors(redirect_url='video:manager', error_message='Error deleting video')
@ratelimit(key='user', rate='5/m', method='DELETE')
@ratelimit(key='ip', rate='10/m', method='DELETE')
@login_required(login_url="user-login")
@require_http_methods(["DELETE"])
def video_delete(request, video_id):
    """
    Unified video deletion endpoint with password verification
    Part of refactor-delete-confirmation change

    Accepts: DELETE method with JSON payload {password: str}
    Returns: JSON {success: bool, message: str, redirect_url: str}
    """
    from ndas.custom_codes.delete_helpers import (
        has_delete_permission,
        validate_can_delete,
        get_redirect_url
    )

    try:
        # 1. Retrieve video
        video = get_object_or_404(Video, id=video_id, **institution_scope(request))

        # 2. Check permissions
        if not has_delete_permission(request.user, video):
            logger.warning(
                f"Unauthorized deletion attempt: user={request.user.username}, "
                f"entity=Video, id={video_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Permission denied",
                "message": "You do not have permission to delete this video."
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
                f"entity=Video, id={video_id}"
            )
            return JsonResponse({
                "success": False,
                "error": "Invalid password",
                "message": "Incorrect password. Please try again."
            }, status=401)

        # 4. Check business rules (video used in assessments)
        validation_result = validate_can_delete(video)
        if not validation_result['can_delete']:
            return JsonResponse({
                "success": False,
                "error": "Cannot delete",
                "message": validation_result['reason']
            }, status=400)

        # 5. Store info for logging and response
        video_title = video.title or 'Unknown'

        # 6. Delete the row first; remove the stored file only after commit,
        # so a failed delete never leaves a row pointing at a missing file.
        file_field = video.video_file
        file_name = file_field.name if file_field else None
        file_storage = file_field.storage if file_field else None

        def _remove_video_file():
            if not file_name:
                return
            try:
                file_storage.delete(file_name)
            except Exception as e:
                logger.warning(f"Failed to delete video file {file_name}: {e}")

        # 7. Perform deletion
        with transaction.atomic():
            video.delete()
            transaction.on_commit(_remove_video_file)

        # 8. Audit log
        logger.info(
            f"Deletion successful: user={request.user.username}, "
            f"entity=Video, id={video_id}"
        )

        # 9. Return success
        return JsonResponse({
            "success": True,
            "message": f"Video '{video_title}' has been deleted successfully.",
            "redirect_url": get_redirect_url('Video')
        })

    except Http404:
        return JsonResponse({
            "success": False,
            "error": "Not found",
            "message": "Video not found."
        }, status=404)
    except PermissionDenied:
        raise
    except Exception as e:
        logger.error(
            f"Deletion error: user={request.user.username}, "
            f"entity=Video, id={video_id}, error={str(e)}"
        )
        return JsonResponse({
            "success": False,
            "error": "Server error",
            "message": "An unexpected error occurred. Please try again."
        }, status=500)
