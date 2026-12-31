"""
Middleware for tracking user activity and managing sessions.
"""

import time
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import logout
from django.utils.deprecation import MiddlewareMixin
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse
from django.contrib import messages
from users.utils import (
    create_or_update_user_session,
    describe_device,
    get_enhanced_device_details,
    is_new_device,
    log_logout_activity,
    log_user_activity,
    send_login_alert_email,
)
from users.models import CustomUser, UserActivityLog, UserSession
from django.utils import timezone
import logging

logger = logging.getLogger(__name__)


# Views that open pages poll by themselves. Add every new polled view: a poll is
# not a sign that somebody is at the computer.
BACKGROUND_VIEWS = {
    'referral:notification-count',
    'backup:backup-status',
    'backup:restore-status-fragment',
    'reports:export-status',
    'institution:superadmin-export-status',
}
# Time of the last request a person made, in the session.
LAST_ACTIVITY_KEY = 'last_user_activity'


def is_background_request(request):
    """
    True for a request the page sent by itself.

    The notification poll says with X-User-Active that somebody typed, moved the
    pointer or was uploading since the last poll (static/js/event-handlers.js).
    Without that, a long form or upload would end in a timed-out session.
    """
    if request.headers.get('X-User-Active') == '1':
        return False
    if 'auto_refresh' in request.GET:
        return True
    try:
        return resolve(request.path_info).view_name in BACKGROUND_VIEWS
    except Resolver404:
        return False


class UserActivityMiddleware(MiddlewareMixin):
    """
    Middleware to track user activity and update session information.

    Ends a session after SESSION_COOKIE_AGE without user activity. Django alone
    cannot: every request renews the session, and open pages poll for ever.
    """

    def process_request(self, request):
        """
        Process incoming requests to update session activity.
        Throttled to update once per minute to reduce database load.
        """
        # Update session activity for authenticated users
        if hasattr(request, 'user') and request.user.is_authenticated:
            last_activity = request.session.get(LAST_ACTIVITY_KEY)
            if last_activity is not None and time.time() - last_activity > settings.SESSION_COOKIE_AGE:
                logout(request)
                return None
            request.is_background = is_background_request(request)
            if request.is_background:
                return None
            try:
                session_key = request.session.session_key
                if session_key:
                    # Throttle updates to once per minute per user session
                    from django.core.cache import cache
                    cache_key = f"user_session_update_{request.user.id}_{session_key}"
                    if cache.add(cache_key, True, 60):
                        # Update session activity
                        UserSession.objects.filter(
                            user=request.user,
                            session_key=session_key,
                            is_active=True
                        ).update(last_activity=timezone.now())
            except Exception:
                # Fail silently to avoid breaking the application
                pass

        return None

    def process_response(self, request, response):
        # At the end of the request, so that a long upload counts to its end.
        if hasattr(request, 'user') and request.user.is_authenticated and (
            not getattr(request, 'is_background', False)
            or LAST_ACTIVITY_KEY not in request.session
        ):
            request.session[LAST_ACTIVITY_KEY] = int(time.time())

        # htmx follows a redirect and swaps the whole target page into its
        # fragment. Send the browser there instead.
        if request.headers.get('HX-Request') and response.status_code in (301, 302):
            target = response.headers['Location']
            del response.headers['Location']
            login_path = reverse('user-login')
            if urlsplit(target).path == login_path:
                target = login_path  # `next` would be the address of a fragment
            response.status_code = 204
            response.headers['HX-Redirect'] = target
        return response


class SubscriptionCheckMiddleware(MiddlewareMixin):
    """
    Middleware to check user subscription status and enforce access control.
    Redirects expired users to subscription information page.
    
    SECURITY: This middleware enforces subscription restrictions STRICTLY.
    """
    
    # URLs exempt from subscription check
    EXEMPT_URLS = [
        '/users/login/',
        '/users/logout/',
        '/users/subscription/info/',
        '/users/reset_password/',
        '/users/reset_password_sent/',
        '/users/reset/',
        '/users/reset_password_complete/',
        '/static/',
        '/media/',
        '/admin/',  # Admin users should be able to access admin panel
    ]
    
    def process_request(self, request):
        """
        Check subscription status for authenticated users.
        
        CRITICAL: This enforces subscription expiration strictly.
        """
        # Phase 2: InstitutionContextMiddleware replaces this check with
        # per-institution subscriptions; a global expiry must not log out
        # institutions whose own subscription is active.
        if getattr(settings, 'MULTI_INSTITUTION_ENABLED', False):
            return None

        # Skip check for unauthenticated users
        if not hasattr(request, 'user') or not request.user.is_authenticated:
            return None
        
        # Skip check for exempt URLs
        if any(request.path.startswith(url) for url in self.EXEMPT_URLS):
            return None
        
        # Skip check ONLY for superusers (as per requirements)
        # Staff users are subject to subscription like regular users
        if request.user.is_superuser:
            return None
        
        try:
            # Get the global subscription that applies to all non-superuser users
            # SECURITY: Use global subscription, not per-user subscriptions
            from users.models import Subscription
            subscription = Subscription.get_global_subscription()

            # PERFORMANCE: Only update status once per minute (avoid updating on every request)
            from django.core.cache import cache
            update_cache_key = f'subscription_last_update_{subscription.pk}'
            if cache.add(update_cache_key, True, 60):
                # Update subscription status (uses date calculations)
                subscription.update_status()

            # CRITICAL CHECK: Block access ONLY if fully expired (past grace period)
            # SECURITY: Allow access during grace period with warnings, block after grace period ends
            if subscription.is_expired:
                # Log the blocked access attempt
                logger.warning(
                    f"Blocked access for user {request.user.username} with fully expired subscription. "
                    f"Expiration: {subscription.expiration_date}, Grace period ended: {subscription.grace_period_end_date}, Status: {subscription.status}"
                )

                username = request.user.username

                # SECURITY: Force logout BEFORE redirect to prevent inconsistent state
                from django.contrib.auth import logout
                logout(request)

                # logout() flushes the session, so store the username for the expired page after it
                request.session['expired_username'] = username

                # Add message after logout
                messages.error(
                    request,
                    f'Your subscription expired on {subscription.expiration_date} and grace period ended on {subscription.grace_period_end_date}. '
                    'Please contact support to renew your subscription.'
                )

                # Redirect to subscription info page (no login required)
                return redirect(reverse('subscription-info'))

            # SECURITY: Show warning banner during grace period (after expiration but before full expiry)
            # This warning appears on every page request during grace period
            if subscription.is_grace_period:
                from datetime import date
                days_until_lockout = (subscription.grace_period_end_date - date.today()).days

                # Only show warning once per session to avoid spam (check session flag)
                session_key = f'grace_warning_shown_{subscription.pk}'
                if not request.session.get(session_key, False):
                    messages.warning(
                        request,
                        f'URGENT: Your subscription expired on {subscription.expiration_date}. '
                        f'You have {days_until_lockout} days remaining before account lockout. '
                        'Please contact support immediately to renew your subscription.'
                    )
                    # Mark that we've shown the warning in this session
                    request.session[session_key] = True
        
        except Exception as e:
            # SECURITY: Log unexpected errors and deny access (fail closed)
            # This should rarely happen since get_global_subscription() always creates if missing
            logger.error(
                f"Unexpected subscription check error for user {request.user.username}: {type(e).__name__}: {str(e)}",
                exc_info=True
            )

            username = request.user.username

            # In production, fail closed (deny access on errors)
            from django.contrib.auth import logout
            logout(request)
            request.session['expired_username'] = username  # after logout(): it flushes the session

            messages.error(
                request,
                'Unable to verify subscription status. Please contact support.'
            )
            return redirect(reverse('subscription-info'))

        return None


def _is_web_request(request):
    """False for None and for the bare HttpRequest of Client.force_login()."""
    return hasattr(request, 'user_agent')


@receiver(user_logged_in)
def track_user_login(sender, request, user, **kwargs):
    """
    Audit row, device and session row for every login, whichever view did it,
    and a mail to the owner when the device is new.
    A failure here must not break the login.
    """
    if not _is_web_request(request):
        return
    try:
        # The rows need the key, and the session may not be stored yet.
        if not request.session.session_key:
            request.session.save()
        device_info = get_enhanced_device_details(request)
        new_device = is_new_device(user, device_info)
        user.last_login_device = describe_device(device_info)[:255]
        user.save(update_fields=['last_login_device'])
        log_user_activity(request, user, UserActivityLog.LOGIN_SUCCESS)
        create_or_update_user_session(request, user)
        # Last: a slow or broken mail server must not cost the audit rows.
        if new_device:
            send_login_alert_email(request, user, device_info)
    except Exception as e:
        logger.error(f"Error tracking login of {user.username}: {e}")


@receiver(user_login_failed)
def track_failed_login(sender, credentials, request=None, **kwargs):
    """
    Audit row for a refused login. It names the account when one exists, so its
    owner and admins see the attempt; the visitor still gets a generic answer.
    """
    if not _is_web_request(request):
        return
    username = str(credentials.get('username') or '')[:150]
    try:
        log_user_activity(
            request,
            CustomUser.objects.filter(username=username).first(),
            UserActivityLog.LOGIN_FAILED,
            attempted_username=username,
            failed_reason="Invalid credentials",
        )
    except Exception as e:
        logger.error(f"Error logging failed login attempt: {e}")


@receiver(user_logged_out)
def log_user_logout(sender, request, user, **kwargs):
    """
    Signal handler for user logout.
    """
    try:
        if user:
            log_logout_activity(request, user)
    except Exception as e:
        # Log the error but don't break the logout process
        logger.error(f"Error logging logout activity for {user.username if user else 'unknown'}: {e}")
