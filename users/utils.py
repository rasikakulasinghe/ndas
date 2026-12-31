"""
Utility functions for user management, email verification, and activity tracking.
"""

from importlib import import_module

from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from django.conf import settings
from django.contrib import messages
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from .models import UserActivityLog, UserSession
from ndas.custom_codes.custom_methods import get_ip_address
import logging

logger = logging.getLogger(__name__)
User = get_user_model()


def get_enhanced_device_details(request):
    """
    Get enhanced device details from request with improved parsing.
    """
    user_agent = request.META.get('HTTP_USER_AGENT', '')
    ip_address = get_ip_address(request)
    
    # Parse user agent using django-user-agents
    ua = request.user_agent
    
    device_info = {
        'ip_address': ip_address,
        'user_agent': user_agent,
        'browser_name': ua.browser.family if ua.browser else 'Unknown',
        'browser_version': ua.browser.version_string if ua.browser else 'Unknown',
        'operating_system': ua.os.family if ua.os else 'Unknown',
        'device_type': _get_device_type(ua),
        'device_brand': ua.device.brand if ua.device and ua.device.brand else 'Unknown',
        'device_model': ua.device.model if ua.device and ua.device.model else 'Unknown',
        'is_mobile': ua.is_mobile,
        'is_tablet': ua.is_tablet,
        'is_touch_capable': ua.is_touch_capable,
        'is_pc': ua.is_pc,
        'is_bot': ua.is_bot,
    }
    
    return device_info


def _get_device_type(ua):
    """
    Determine device type from user agent.
    """
    if ua.is_mobile:
        return 'Mobile'
    elif ua.is_tablet:
        return 'Tablet'
    elif ua.is_pc:
        return 'Desktop'
    elif ua.is_bot:
        return 'Bot'
    else:
        return 'Unknown'


def describe_device(device_info):
    """One line for a device, e.g. "Chrome on Windows (Desktop)"."""
    return f"{device_info['browser_name']} on {device_info['operating_system']} ({device_info['device_type']})"


def end_django_session(session_key):
    """
    Delete the real Django session behind a UserSession row, so its cookie is
    no longer authenticated. Goes through the configured SESSION_ENGINE's
    SessionStore, so it works for the db, cached_db and cache backends.
    """
    if not session_key:
        return
    engine = import_module(settings.SESSION_ENGINE)
    engine.SessionStore(session_key=session_key).delete()


def log_user_activity(request, user=None, login_status=UserActivityLog.LOGIN_SUCCESS, 
                     attempted_username='', failed_reason=''):
    """
    Log user activity with enhanced device and security information.
    """
    device_info = get_enhanced_device_details(request)
    
    # Create activity log
    activity_log = UserActivityLog.objects.create(
        user=user,
        login_status=login_status,
        attempted_username=attempted_username or (user.username if user else ''),
        ip_address=device_info['ip_address'],
        user_agent=device_info['user_agent'],
        browser_name=device_info['browser_name'],
        browser_version=device_info['browser_version'],
        operating_system=device_info['operating_system'],
        device_type=device_info['device_type'],
        device_brand=device_info['device_brand'],
        device_model=device_info['device_model'],
        is_mobile=device_info['is_mobile'],
        is_tablet=device_info['is_tablet'],
        is_touch_capable=device_info['is_touch_capable'],
        is_pc=device_info['is_pc'],
        is_bot=device_info['is_bot'],
        session_key=request.session.session_key or '',
        failed_login_reason=failed_reason[:200],
        data_retention_date=timezone.now() + timezone.timedelta(days=90),  # GDPR compliance
    )
    
    # Check for suspicious activity
    if activity_log.is_suspicious_activity():
        username = attempted_username or (user.username if user else 'Unknown')
        logger.warning(f"Suspicious activity detected for user {username}")
    
    return activity_log


def log_subscription_change(request, subscription):
    """Audit row for a change of the setting that can lock out every normal user."""
    log_user_activity(
        request, request.user, UserActivityLog.ADMIN_ACTION,
        failed_reason=(
            f"Admin action: Changed global subscription: {subscription.get_subscription_type_display()}, "
            f"{subscription.get_status_display()}, until {subscription.expiration_date}"
        ),
    )


def create_or_update_user_session(request, user):
    """
    Create or update user session tracking.
    """
    device_info = get_enhanced_device_details(request)
    device_summary = describe_device(device_info)[:200]
    
    session, created = UserSession.objects.update_or_create(
        session_key=request.session.session_key or '',
        defaults={
            'user': user,
            'ip_address': device_info['ip_address'],
            'user_agent': device_info['user_agent'],
            'device_summary': device_summary,
            'is_active': True,
        }
    )
    
    return session


def log_logout_activity(request, user):
    """
    Log logout activity and update session duration.
    """
    # Log logout activity
    log_user_activity(request, user, UserActivityLog.LOGOUT)
    
    # Update the most recent login activity with logout timestamp
    try:
        last_login = UserActivityLog.objects.filter(
            user=user,
            login_status=UserActivityLog.LOGIN_SUCCESS,
            session_key=request.session.session_key or ''
        ).latest('login_timestamp')
        
        last_login.logout_timestamp = timezone.now()
        last_login.calculate_session_duration()
        last_login.save(update_fields=['logout_timestamp', 'session_duration'])
        
    except UserActivityLog.DoesNotExist:
        logger.warning(f"No login record found for logout of user {user.username}")
    
    # Deactivate user session
    try:
        session_key = request.session.session_key or ''
        if session_key:
            user_session = UserSession.objects.get(session_key=session_key)
            user_session.deactivate()
    except UserSession.DoesNotExist:
        logger.warning(f"No session record found for user {user.username}")


def send_email_verification(user, request):
    """
    Send email verification to user.
    """
    # Generate verification token
    token = user.generate_email_verification_token()
    
    # Build verification URL
    verification_url = request.build_absolute_uri(
        f'/users/verify-email/{token}/'
    )
    
    # Email context
    context = {
        'user': user,
        'verification_url': verification_url,
        'site_name': 'NDAS System',
        'expiry_hours': settings.EMAIL_VERIFICATION_TOKEN_EXPIRY_HOURS,
    }
    
    # Render email template
    html_message = render_to_string('users/emails/verify_email.html', context)
    plain_message = strip_tags(html_message)
    
    # Send email
    try:
        send_mail(
            subject='Verify Your Email Address - NDAS System',
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            html_message=html_message,
            fail_silently=False,
        )
        return True
    except Exception as e:
        logger.error(f"Failed to send verification email to user id={user.pk}: {e}")
        # Nothing was sent, so do not make the user wait to ask again.
        user.email_verification_sent_at = None
        user.save(update_fields=['email_verification_sent_at'])
        return False


def request_email_verification(request, user):
    """
    Mail a verification link to an account that cannot log in without one, and
    tell the person who made or changed the account what happens next.
    """
    if not check_email_verification_required(user):
        return
    if send_email_verification(user, request):
        messages.info(
            request,
            f'A verification link was sent to {user.email}. '
            f'"{user.username}" can log in after opening it.'
        )
    else:
        messages.warning(
            request,
            f'The verification email to {user.email} could not be sent. "{user.username}" cannot '
            'log in until the address is verified: use "Resend verification email" on the login '
            'page, or ask an administrator to tick "Email Verified" on the edit page of the user.'
        )


def is_new_device(user, device_info):
    """
    True if this account has logged in before, but never with this browser,
    system and kind of device. Call it before the login is recorded.

    Versions and the IP address do not count: they change on the same computer.
    `last_login_device` still knows the last device when the log rows are purged.
    """
    if user.last_login_device == describe_device(device_info)[:255]:
        return False
    logins = UserActivityLog.objects.filter(user=user, login_status=UserActivityLog.LOGIN_SUCCESS)
    if logins.filter(
        browser_name=device_info['browser_name'],
        operating_system=device_info['operating_system'],
        device_type=device_info['device_type'],
    ).exists():
        return False
    return bool(user.last_login_device) or logins.exists()


def send_login_alert_email(request, user, device_info):
    """
    Tell the owner of an account about a login from a new device.
    """
    if not user.email:
        return False

    context = {
        'user': user,
        'device_info': device_info,
        'login_time': timezone.now(),
        'site_name': 'NDAS System',
        'change_password_url': request.build_absolute_uri(reverse('user-change-password')),
        'contact_url': request.build_absolute_uri(reverse('developer-contact')),
    }

    try:
        send_mail(
            subject='New Device Login Alert - NDAS System',
            message=render_to_string('users/emails/login_alert.txt', context),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            html_message=render_to_string('users/emails/login_alert.html', context),
            fail_silently=False,
        )
        return True
    except Exception as e:
        logger.error(f"Failed to send login alert to user id={user.pk}: {type(e).__name__}")
        return False


def check_email_verification_required(user):
    """
    Check if email verification is required for user.
    """
    if not settings.EMAIL_VERIFICATION_REQUIRED:
        return False

    # Skip verification for superusers and staff (optional)
    if user.is_superuser or user.is_staff:
        return False
    
    return not user.is_email_verified


def get_user_activity_summary(user, days=30):
    """
    Get user activity summary for the last N days.
    """
    from datetime import timedelta
    
    cutoff_date = timezone.now() - timedelta(days=days)
    
    activities = UserActivityLog.objects.filter(
        user=user,
        login_timestamp__gte=cutoff_date
    )
    
    summary = {
        'total_logins': activities.filter(login_status=UserActivityLog.LOGIN_SUCCESS).count(),
        'failed_attempts': activities.filter(login_status=UserActivityLog.LOGIN_FAILED).count(),
        'unique_ips': activities.values('ip_address').distinct().count(),
        'unique_devices': activities.values('device_type', 'browser_name', 'operating_system').distinct().count(),
        'last_login': activities.filter(login_status=UserActivityLog.LOGIN_SUCCESS).first(),
        'recent_activities': activities[:10],
    }
    
    return summary


def cleanup_user_data():
    """
    Cleanup old user data for privacy compliance.
    """
    # Cleanup old activity logs (older than 90 days)
    deleted_logs = UserActivityLog.cleanup_old_records(days=90)
    
    # Sessions that timed out stop being listed; old rows go entirely
    ended_sessions = UserSession.deactivate_expired()
    deleted_sessions = UserSession.cleanup_expired_sessions()

    logger.info(
        f"Cleaned up {deleted_logs[0]} activity logs and {deleted_sessions[0]} sessions; "
        f"marked {ended_sessions} sessions inactive"
    )

    return {
        'deleted_logs': deleted_logs[0],
        'ended_sessions': ended_sessions,
        'deleted_sessions': deleted_sessions[0],
    }
