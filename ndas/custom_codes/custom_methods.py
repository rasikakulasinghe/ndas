from datetime import timedelta
from django.db.models.functions import TruncMonth
from django.db.models import Count, Q, Exists, OuterRef
from dateutil.relativedelta import relativedelta
import ipaddress
import os, math
from django.utils.timezone import localtime, now
from django.utils import timezone
from django.utils.text import slugify
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
from django.core.validators import validate_ipv46_address
from .ndas_enums import PtStatus
from .validators import sanitize_filename
import logging

logger = logging.getLogger(__name__)


_ALLOWED_SCOPE_FIELDS = frozenset({
    'patient__institution',
    'owner__institution',
    'institution',
})


def get_scoped_institution(request):
    """Return the institution to scope this request's data access to.

    None in Phase 1 (MULTI_INSTITUTION_ENABLED=False, institution context not in
    use) or for a superuser's unfiltered aggregate view. With the flag on, raises
    PermissionDenied for a non-superuser
    who has an institution assigned but whose request.institution failed to
    resolve — that combination indicates a middleware misconfiguration, not
    a legitimate "no institution" state, and must never silently fall back
    to an unfiltered (cross-institution) query or export.
    """
    inst = getattr(request, 'institution', None)
    if not getattr(settings, 'MULTI_INSTITUTION_ENABLED', False):
        # Phase 1: InstitutionContextMiddleware never sets request.institution, so
        # its absence is not a misconfiguration and there is nothing to scope to.
        return inst
    if inst is None and not request.user.is_superuser:
        if getattr(request.user, 'institution_id', None) is not None:
            logger.warning(
                "get_scoped_institution: non-superuser %s has institution assigned but no request context — denying to prevent silent cross-institution exposure.",
                request.user.username,
            )
            raise PermissionDenied("Institution context required.")
    return inst


def institution_scope(request, field='patient__institution'):
    """Return ORM filter kwargs for institution scoping; {} in Phase 1 (institution is None)."""
    if field not in _ALLOWED_SCOPE_FIELDS:
        raise ImproperlyConfigured(
            f"institution_scope: unrecognised field path '{field}'. "
            "Add to _ALLOWED_SCOPE_FIELDS if intentional."
        )
    inst = get_scoped_institution(request)
    return {field: inst} if inst is not None else {}


def visible_bookmarks(request):
    """Bookmarks this request's user may list or open.

    Own bookmarks always. Another user's only if it is public and its owner is
    in the active institution; a superuser also sees private ones there (and
    everything when no institution is active).
    """
    from patients.models import Bookmark

    scope = institution_scope(request, 'owner__institution')
    own = Q(owner=request.user)
    if request.user.is_superuser:
        return Bookmark.objects.filter(own | Q(**scope)) if scope else Bookmark.objects.all()
    if not scope:
        # Must be explicit: an empty scope would otherwise expose public
        # bookmarks from every institution.
        return Bookmark.objects.filter(own)
    return Bookmark.objects.filter(own | Q(is_public=True, **scope))


def get_gma_diagnosis_data(institution=None):
    from patients.models import GMAssessment, Patient
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    _pts = Patient.objects.for_institution(institution)
    # Use annotate to get a count of patients for each diagnosis title
    data = GMAssessment.objects.filter(patient__in=_pts).values('diagnosis__abr').annotate(patient_count=Count('patient', distinct=True))

    # Create a dictionary mapping diagnosis titles to patient counts
    diagnosis_data = {}
    for item in data:
        diagnosis_abr = item['diagnosis__abr']
        patient_count = item['patient_count']
        diagnosis_data[diagnosis_abr] = patient_count
    
    return diagnosis_data

def get_all_diagnosis_data(institution=None):
    from patients.models import GMAssessment, HINEAssessment, DevelopmentalAssessment, Patient
    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    _pts = Patient.objects.for_institution(institution)

    def _patients(queryset):
        # One child with two abnormal results is one patient.
        return queryset.filter(patient__in=_pts).aggregate(n=Count('patient', distinct=True))['n']

    dx_gma_data = _patients(GMAssessment.objects.filter(diagnosis_conclusion='ABNORMAL'))
    dx_hine_data = _patients(HINEAssessment.objects.filter(score__lte=73))
    dx_da_data = _patients(DevelopmentalAssessment.objects.filter(is_dx_normal=False))

    # Create a dictionary mapping diagnosis titles to patient counts
    diagnosis_data = {'GMA': dx_gma_data,
        'HINE': dx_hine_data,
        'DA': dx_da_data}

    return diagnosis_data

def get_userStats(institution=None):
    from patients.models import GMAssessment, HINEAssessment, DevelopmentalAssessment, Patient, CDICRecord, Attachment, Bookmark
    from video.models import Video
    from users.models import CustomUser

    def _counts(qs, field='added_by_id'):
        return {row[field]: row['count'] for row in qs.values(field).annotate(count=Count('id'))}

    # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
    _pts = Patient.objects.for_institution(institution)
    pt_counts         = _counts(_pts)
    video_counts      = _counts(Video.objects.filter(patient__in=_pts))
    gma_counts        = _counts(GMAssessment.objects.filter(patient__in=_pts))
    hine_counts       = _counts(HINEAssessment.objects.filter(patient__in=_pts))
    da_counts         = _counts(DevelopmentalAssessment.objects.filter(patient__in=_pts))
    cdic_counts       = _counts(CDICRecord.objects.filter(patient__in=_pts))
    attachment_counts = _counts(Attachment.objects.filter(patient__in=_pts))
    if institution:
        bookmark_counts = _counts(
            Bookmark.objects.filter(owner__institution=institution),
            field='owner_id',
        )
    else:
        bookmark_counts = {
            row['owner_id']: row['count']
            for row in Bookmark.objects.values('owner_id').annotate(count=Count('id'))
        }

    # Note: superuser contributions (institution=None) are excluded from this breakdown.
    # Dashboard total counts above remain correct; only the per-user breakdown is affected.
    _users_qs = CustomUser.objects.filter(institution=institution).only('id', 'username') if institution else CustomUser.objects.only('id', 'username')
    user_stats = {}
    for user in _users_qs:
        uid = user.id
        user_stats[user.username] = {
            'Patient':    pt_counts.get(uid, 0),
            'Video':      video_counts.get(uid, 0),
            'GMA':        gma_counts.get(uid, 0),
            'HINE':       hine_counts.get(uid, 0),
            'DA':         da_counts.get(uid, 0),
            'CDIC':       cdic_counts.get(uid, 0),
            'Attachment': attachment_counts.get(uid, 0),
            'Bookmark':   bookmark_counts.get(uid, 0),
        }
    return user_stats

def date_range_start(date_range):
    """Start of a list page's date filter, in local time; None for an unknown name."""
    now_local = timezone.localtime()
    if date_range == 'today':
        return now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    days = {'week': 7, 'month': 30, 'quarter': 90, 'year': 365}.get(date_range)
    return now_local - timedelta(days=days) if days else None


def get_registrations_data_barchart(institution=None):
    """Patients added per month: this month and the five before it."""
    from patients.models import Patient

    first_month = date_range_start('today').replace(day=1) - relativedelta(months=5)

    registrations = (
        # institution=None -> unfiltered across all institutions (Phase 1 safe, deliberate)
        Patient.objects.for_institution(institution)
        .filter(created_at__gte=first_month)
        .annotate(month=TruncMonth('created_at'))
        .values('month')
        .annotate(count=Count('id'))
        .order_by('month')
    )

    months = []
    counts = []
    
    for registration in registrations:
        months.append(registration['month'].strftime('%b %Y'))
        counts.append(registration['count'])

    return {
        'labels': months,
        'data': counts,
    }

def getCurrentDateTime():
    # return datetime.now()
    return localtime(now())

UNKNOWN_IP_ADDRESS = '0.0.0.0'


def get_ip_address(request):
    """
    Return the client IP for audit rows and rate limits; always a valid address.

    Reads settings.CLIENT_IP_META_KEY, then REMOTE_ADDR. A value that is not a
    single IP address (such as a comma-separated list) is skipped. With no
    usable address it returns UNKNOWN_IP_ADDRESS rather than None, because the
    audit columns are NOT NULL and logging must not break login or logout.
    """
    for key in (settings.CLIENT_IP_META_KEY, 'REMOTE_ADDR'):
        ip = (request.META.get(key) or '').strip()
        try:
            validate_ipv46_address(ip)
        except ValidationError:
            continue
        # A dual-stack listener reports IPv4 clients as ::ffff:a.b.c.d; ratelimit
        # masks any address with ':' to /64, so every IPv4 client would share one
        # limit. Unwrap to the plain IPv4 address.
        try:
            parsed = ipaddress.ip_address(ip)
        except ValueError:
            return ip
        if parsed.version == 6 and parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return ip

    logger.warning(
        "No valid client IP address in %s or REMOTE_ADDR; using %s. Behind a "
        "proxy or unix socket, set CLIENT_IP_META_KEY to a header the proxy "
        "overwrites.",
        settings.CLIENT_IP_META_KEY, UNKNOWN_IP_ADDRESS,
    )
    return UNKNOWN_IP_ADDRESS

# get device details
def getFullDeviceDetails(request):
    ua = request.user_agent
    return {'browser': ua.browser, 'os': ua.os, 'device': ua.device, 'ipaddress' : get_ip_address(request),
            'is_mobile': ua.is_mobile, 'is_tablet': ua.is_tablet, 'is_touch_capable': ua.is_touch_capable, 'is_pc': ua.is_pc, 'is_bot': ua.is_bot}

# set uploaded video name
def get_video_path_file_name(instance, filename):
    """
    Enhanced video file naming with proper organization and security.

    Security: Sanitizes filename and extension to prevent path traversal.
    """
    import os
    from django.utils.text import slugify
    from django.utils import timezone

    # Sanitize filename first, then extract extension safely
    sanitized = sanitize_filename(filename)
    ext = os.path.splitext(sanitized)[1].lower()
    if not ext:
        ext = '.mp4'  # Default to mp4 if no extension

    patient_name = slugify(instance.patient.baby_name) if instance.patient else 'unknown'
    title = slugify(instance.title) if hasattr(instance, 'title') and instance.title else slugify(instance.caption if hasattr(instance, 'caption') else 'video')

    # Create organized folder structure: videos/YYYY/MM/patient_name/
    now = timezone.now()
    year = now.strftime('%Y')
    month = now.strftime('%m')

    # Generate unique filename
    timestamp = now.strftime('%Y%m%d_%H%M%S')
    filename = f"{patient_name}_{title}_original_{timestamp}{ext}"

    return os.path.join('videos', year, month, patient_name, filename)


def get_compressed_video_path(instance, filename):
    """
    Generate path for compressed video files with security sanitization.

    Security: Sanitizes filename to prevent path traversal.
    Note: Always uses .mp4 for compressed videos regardless of input.
    """
    import os
    from django.utils.text import slugify
    from django.utils import timezone

    # Sanitize input filename (defensive, even though we override extension)
    sanitized = sanitize_filename(filename)

    # Always use .mp4 for all compressed videos for consistency
    compressed_ext = '.mp4'

    patient_name = slugify(instance.patient.baby_name) if instance.patient else 'unknown'
    title = slugify(instance.title) if hasattr(instance, 'title') and instance.title else slugify(instance.caption if hasattr(instance, 'caption') else 'video')

    # Create organized folder structure
    now = timezone.now()
    year = now.strftime('%Y')
    month = now.strftime('%m')

    timestamp = now.strftime('%Y%m%d_%H%M%S')
    filename = f"{patient_name}_{title}_compressed_{timestamp}{compressed_ext}"

    return os.path.join('videos', year, month, patient_name, 'compressed', filename)


def get_video_thumbnail_path(instance, filename):
    """
    Generate path for video thumbnail images with security sanitization.

    Security: Sanitizes filename to prevent path traversal.
    Note: Always uses .jpg for thumbnails regardless of input.
    """
    import os
    from django.utils.text import slugify
    from django.utils import timezone

    # Sanitize input filename (defensive, even though we override extension)
    sanitized = sanitize_filename(filename)

    patient_name = slugify(instance.patient.baby_name) if instance.patient else 'unknown'
    title = slugify(instance.title) if hasattr(instance, 'title') and instance.title else slugify(instance.caption if hasattr(instance, 'caption') else 'video')

    # Create organized folder structure
    now = timezone.now()
    year = now.strftime('%Y')
    month = now.strftime('%m')

    timestamp = now.strftime('%Y%m%d_%H%M%S')
    filename = f"{patient_name}_{title}_thumb_{timestamp}.jpg"

    return os.path.join('videos', year, month, patient_name, 'thumbnails', filename)

# set uploaded attachment name
def get_attachment_path_file_name(instance, filename):
    """
    Generate secure file path for attachment uploads with sanitization.

    Security measures:
    - Sanitizes instance.title to prevent path traversal
    - Sanitizes original filename and extension
    - Ensures filename is filesystem-safe

    Args:
        instance: Attachment model instance
        filename: Original uploaded filename

    Returns:
        str: Secure file path for storage
    """
    # Sanitize the original filename first to get a safe extension
    sanitized_original = sanitize_filename(filename)
    ext = os.path.splitext(sanitized_original)[1].lower()

    # If no valid extension, try to get from original (but sanitized)
    if not ext:
        ext = '.bin'  # Default extension for unknown types

    # Sanitize the title (user input) to prevent path traversal
    safe_title = sanitize_filename(instance.title, max_length=50)

    # Build filename components (all safe at this point)
    attachment_type = getAttachmentType(filename)
    timestamp = getCurrentDateTime().strftime('%Y%m%d_%H%M%S')

    # Handle added_by which may be None during initial save (before middleware runs)
    user_identifier = str(instance.added_by.id) if instance.added_by else 'system'

    # Combine into final filename
    filename_parts = [safe_title, attachment_type, user_identifier, timestamp]
    base_name = '_'.join(filename_parts)

    # Final sanitization of complete filename (defensive)
    final_filename = sanitize_filename(f"{base_name}{ext}", max_length=200)

    return os.path.join('attachments/', final_filename)

# get attachment type according to file extension
def getAttachmentType(var_attachment):
    """Get attachment type based on file extension - updated for new model choices"""
    extension = os.path.splitext(str(var_attachment))[1].lower()

    # Updated to match ATTACHMENT_TYPE_CHOICES in choice.py
    if extension in ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp']:
        return 'image'  # lowercase to match new choices
    elif extension in ['.pdf']:
        return 'pdf'    # lowercase to match new choices
    elif extension in ['.mp4', '.mov', '.avi', '.mkv', '.webm']:
        return 'video'  # lowercase to match new choices
    elif extension in ['.doc', '.docx', '.txt', '.rtf', '.odt']:
        return 'document'
    else:
        return 'other'  # matches new choices
    
# get file size in mega bites
def getFileSizeInMb(file):
        return math.ceil(file.size / (1024 * 1024))  # round up to the nearest whole number

# function to check recommendation parameter Display value True or False
def checkRCState(variable):
    if 'display' in variable and isinstance(variable['display'], bool):
        return variable['display']
    else:
        return None  # Or you can return a default value if the 'display' key is missing or not a boolean

def getCountZeroIfNone(var_value):
    if var_value == None:
        return 0
    else:
        return var_value.count()


_FORMULA_TRIGGER_CHARS = ('=', '+', '-', '@', '\t', '\r')


def escape_excel_formula(value):
    """
    Neutralize spreadsheet formula injection in a single cell value.

    openpyxl (and Excel/LibreOffice on open) treats any string cell whose
    first character is =, +, -, or @ as a live formula. Free-text fields
    written into an exported spreadsheet (patient names, problem notes, etc.)
    are user-controlled, so a value like '=HYPERLINK("http://evil/",A1)'
    would execute as a formula for whoever opens the file. Prefixing with a
    single quote forces Excel to treat it as literal text; openpyxl does not
    do this for us. Per OWASP CSV-injection guidance, a leading tab or
    carriage return is included alongside =/+/-/@ since some spreadsheet
    importers treat those as formula-triggering too.

    Non-string values (numbers, dates, None, bool) can't carry a formula and
    are returned unchanged.
    """
    if isinstance(value, str) and value[:1] in _FORMULA_TRIGGER_CHARS:
        return "'" + value
    return value


def escape_excel_row(row):
    """Apply escape_excel_formula to every cell in a data row before ws.append()."""
    return [escape_excel_formula(v) for v in row]


def extract_video_metadata(video_file_path):
    """
    Extract video metadata including duration using multiple methods

    Args:
        video_file_path (str): Path to the video file

    Returns:
        dict: Video metadata containing duration_seconds, resolution, etc.
        Returns None if extraction fails
    """
    if not os.path.exists(video_file_path):
        logger.error(f"Video file not found: {video_file_path}")
        return None

    # Method 1: Try moviepy first (already in requirements)
    try:
        try:
            from moviepy import VideoFileClip  # moviepy 2.x
        except ImportError:
            from moviepy.editor import VideoFileClip  # moviepy 1.x

        with VideoFileClip(video_file_path) as clip:
            duration_seconds = int(clip.duration) if clip.duration else None

            # Get resolution
            width, height = clip.size if hasattr(clip, 'size') else (None, None)
            resolution = f"{width}x{height}" if width and height else None

            return {
                'duration_seconds': duration_seconds,
                'resolution': resolution,
                'width': width,
                'height': height,
                'fps': getattr(clip, 'fps', None),
            }

    except ImportError:
        logger.warning("moviepy not available, trying ffprobe")
    except Exception as e:
        logger.warning(f"moviepy failed for {video_file_path}: {str(e)}, trying ffprobe")

    # Method 2: Fallback to ffprobe if moviepy fails
    try:
        import subprocess
        import json

        # Use ffprobe to extract video metadata
        cmd = [
            'ffprobe',
            '-v', 'quiet',
            '-print_format', 'json',
            '-show_format',
            '-show_streams',
            video_file_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)

        if result.returncode != 0:
            logger.warning(f"ffprobe failed for {video_file_path}: {result.stderr}")
            return None

        metadata = json.loads(result.stdout)

        # Extract video stream information
        video_stream = None
        for stream in metadata.get('streams', []):
            if stream.get('codec_type') == 'video':
                video_stream = stream
                break

        if not video_stream:
            logger.warning(f"No video stream found in {video_file_path}")
            return None

        # Extract duration and other metadata
        duration_seconds = None
        format_info = metadata.get('format', {})

        # Try to get duration from format first, then from video stream
        if 'duration' in format_info:
            duration_seconds = int(float(format_info['duration']))
        elif 'duration' in video_stream:
            duration_seconds = int(float(video_stream['duration']))

        # Extract resolution
        width = video_stream.get('width')
        height = video_stream.get('height')
        resolution = f"{width}x{height}" if width and height else None

        return {
            'duration_seconds': duration_seconds,
            'resolution': resolution,
            'width': width,
            'height': height,
            'codec': video_stream.get('codec_name'),
            'bitrate': format_info.get('bit_rate'),
        }

    except subprocess.TimeoutExpired:
        logger.error(f"ffprobe timeout for {video_file_path}")
        return None
    except FileNotFoundError:
        logger.warning("ffprobe not found. Install ffmpeg for better metadata extraction.")
        return None
    except Exception as e:
        logger.error(f"Error extracting video metadata with ffprobe: {str(e)}")
        return None


def simple_video_duration_estimate(video_file_path):
    """
    Provide a basic duration estimate when advanced tools are not available.
    This is a fallback that assumes typical video properties for medical videos.

    Args:
        video_file_path (str): Path to the video file

    Returns:
        dict: Basic metadata estimate or None
    """
    try:
        if not os.path.exists(video_file_path):
            return None

        # Get file size in bytes
        file_size = os.path.getsize(video_file_path)

        # Basic estimation for medical videos (typical bitrates 1-5 Mbps)
        # This is a rough estimate and will not be perfectly accurate

        # Assume average bitrate of 2 Mbps for estimation
        estimated_bitrate_mbps = 2.0
        estimated_bitrate_bps = estimated_bitrate_mbps * 1024 * 1024

        # Duration = file_size_bits / bitrate_bps
        file_size_bits = file_size * 8
        estimated_duration = file_size_bits / estimated_bitrate_bps

        logger.info(f"Estimated duration for {video_file_path}: {estimated_duration:.0f} seconds (file size: {file_size} bytes)")

        return {
            'duration_seconds': int(estimated_duration),
            'resolution': None,  # Cannot estimate resolution from file size
            'width': None,
            'height': None,
            'estimated': True,  # Mark this as an estimate
        }

    except Exception as e:
        logger.error(f"Error estimating video duration: {str(e)}")
        return None


def calculate_age_string(start_date, end_date, format_type="detailed"):
    """
    Calculate age string between two dates with flexible formatting options.

    Args:
        start_date (date): The starting date (e.g., birth date, recording date)
        end_date (date): The ending date (e.g., recording date, current date)
        format_type (str): Format type - "detailed", "medical", or "simple"

    Returns:
        str: Formatted age string

    Examples:
        >>> calculate_age_string(date(2023,1,1), date(2023,1,5), "detailed")
        "4 days"
        >>> calculate_age_string(date(2023,1,1), date(2024,2,15), "medical")
        "1 year and 1 month"
    """
    # Input validation
    if not start_date or not end_date:
        return "Unknown"
        
    if end_date < start_date:
        return "Invalid: End date before start date"
        
    total_days = (end_date - start_date).days
    # Calendar arithmetic: a month is not 30 days and a year is not 365, and
    # the 30/365 approximation printed "12 months" for 360-364 days.
    rd = relativedelta(end_date, start_date)
    years, months = rd.years, rd.months

    def plural(n, unit):
        return f"{n} {unit}{'s' if n != 1 else ''}"

    # Same day
    if total_days == 0:
        return "Same day" if format_type != "medical" else "0 days"

    # Less than a week
    elif total_days < 7 and years == 0 and months == 0:
        return plural(total_days, "day")

    # Less than a month (detailed breakdown for medical purposes)
    elif years == 0 and months == 0:
        weeks, days = divmod(total_days, 7)
        if days == 0 or format_type == "simple":
            return plural(weeks, "week")
        return f"{plural(weeks, 'week')} and {plural(days, 'day')}"

    # Less than a year
    elif years == 0:
        weeks, days = divmod(rd.days, 7)

        if format_type == "simple":
            return plural(months, "month")
        elif weeks == 0 and days == 0:
            return plural(months, "month")
        elif days == 0 and weeks > 0:
            return f"{plural(months, 'month')} and {plural(weeks, 'week')}"
        return f"{plural(months, 'month')} and {plural(days, 'day')}"

    # One year or more
    else:
        if format_type == "simple" or months == 0:
            return plural(years, "year")
        return f"{plural(years, 'year')} and {plural(months, 'month')}"


def getPatientList(pts_type, institution=None):
    """
    Get filtered patient queryset based on patient status type.

    The list page needs only the annotations, so no related records are loaded.

    Args:
        pts_type (PtStatus): Patient status filter type from PtStatus enum:
            - PtStatus.ALL: All patients
            - PtStatus.NEW: Patients without videos
            - PtStatus.DISCHARGED: Patients whose latest CDIC record is a discharge
            - PtStatus.DIAGNOSED: Patients with any abnormal diagnosis
            - PtStatus.DX_NORMAL: Patients with a GMA, HINE or DA result, none of them abnormal
              (the patients with a NORMAL badge in the list)
            - PtStatus.DX_GMA_NORMAL: Patients with normal GMA diagnosis
            - PtStatus.DX_GMA_ABNORMAL: Patients with abnormal GMA diagnosis
            - PtStatus.DX_HINE: Patients with HINE score <= 73 (normal is > 73)
            - PtStatus.DX_DA_NORMAL: Patients with normal DA
            - PtStatus.DX_DA_ABNORMAL: Patients with abnormal DA
        institution: Institution to scope the queryset to (None = all institutions,
            Phase 1 backward-compatible). Uses InstitutionScopedManager.for_institution().

    Returns:
        QuerySet: Patient queryset with status annotations

    Example:
        >>> all_patients = getPatientList(PtStatus.ALL, institution=request.institution)
        >>> diagnosed = getPatientList(PtStatus.DIAGNOSED)
    """
    from patients.models import Patient, DevelopmentalAssessment, GMAssessment, HINEAssessment

    var_ptl = Patient.objects.for_institution(institution).select_related(
        'added_by', 'last_edit_by'
    )

    # Add status annotations that model properties will use (eliminates N+1 in list views).
    var_ptl = var_ptl.with_status_annotations()

    from video.models import Video

    # Add filter-specific annotations (used for queryset filtering below, not duplicated from with_status_annotations)
    var_ptl = var_ptl.annotate(
        is_gma_abnormal_ann=Exists(GMAssessment.objects.filter(patient=OuterRef('pk'), diagnosis_conclusion='ABNORMAL')),
        is_hine_abnormal_ann=Exists(HINEAssessment.objects.filter(patient=OuterRef('pk'), score__lte=73)),
        is_da_abnormal_ann=Exists(DevelopmentalAssessment.objects.filter(patient=OuterRef('pk'), is_dx_normal=False)),
        has_gma_ann=Exists(GMAssessment.objects.filter(patient=OuterRef('pk'))),
        has_hine_ann=Exists(HINEAssessment.objects.filter(patient=OuterRef('pk'))),
        # An incomplete DA has no result, so it does not make a patient "assessed".
        has_da_ann=Exists(DevelopmentalAssessment.objects.filter(patient=OuterRef('pk'), is_dx_normal__isnull=False)),
    )

    if pts_type == PtStatus.ALL:
        return var_ptl
    elif pts_type == PtStatus.NEW:
        # _has_videos provided by with_status_annotations() above
        return var_ptl.filter(_has_videos=False)
    elif pts_type == PtStatus.DISCHARGED:
        return var_ptl.filter(_is_discharged=True)
    elif pts_type == PtStatus.DIAGNOSED:
        return var_ptl.filter(Q(gm_assessments__diagnosis_conclusion='ABNORMAL') | Q(hine_assessments__score__lte = 73) | Q(developmental_assessments__is_dx_normal=False)).distinct()
    elif pts_type == PtStatus.DX_NORMAL:
        # The same rule as the NORMAL badge in templates/patients/manager.html.
        # Combine Q objects with `|`, never `or`: `or` keeps only the first one.
        return var_ptl.filter(
            Q(has_gma_ann=True) | Q(has_hine_ann=True) | Q(has_da_ann=True),
            is_gma_abnormal_ann=False,
            is_hine_abnormal_ann=False,
            is_da_abnormal_ann=False,
        )
    elif pts_type == PtStatus.DX_GMA_ABNORMAL:
        return var_ptl.filter(gm_assessments__diagnosis_conclusion='ABNORMAL').distinct()
    elif pts_type == PtStatus.DX_GMA_NORMAL:
        return var_ptl.filter(gm_assessments__diagnosis_conclusion='NORMAL').distinct()
    elif pts_type == PtStatus.DX_DA_NORMAL:
        return var_ptl.filter(developmental_assessments__is_dx_normal=True).distinct()
    elif pts_type == PtStatus.DX_DA_ABNORMAL:
        return var_ptl.filter(developmental_assessments__is_dx_normal=False).distinct()
    elif pts_type == PtStatus.DX_HINE:
        return var_ptl.filter(Q(hine_assessments__score__lte = 73)).distinct()
    else:
        # Unknown status: an empty list, not None, so callers can keep chaining
        return var_ptl.none()

