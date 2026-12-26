"""
Institution context middleware: the per-institution counterpart of
users.middleware.SubscriptionCheckMiddleware, which runs just before it.
"""
import logging
from django.utils.deprecation import MiddlewareMixin
from django.shortcuts import redirect
from django.urls import reverse
from django.contrib import messages
from django.conf import settings
from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme

logger = logging.getLogger(__name__)

# URLs that bypass institution context resolution entirely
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
    '/admin/',
]

NO_INSTITUTION_MESSAGE = (
    'Your account is not assigned to an institution. Please contact an administrator.'
)
DEACTIVATED_INSTITUTION_MESSAGE = (
    'Your institution has been deactivated. Please contact an administrator.'
)


def get_access_denial_message(user):
    """
    Return why `user` may not use the system, or None if access is allowed.

    A non-superuser needs an active institution. Always None when
    MULTI_INSTITUTION_ENABLED=False.
    """
    from ndas.custom_codes.choice import UserType

    if not getattr(settings, 'MULTI_INSTITUTION_ENABLED', False):
        return None
    if user.is_superuser or user.user_type == UserType.SUPERADMIN:
        return None
    if user.institution is None:
        return NO_INSTITUTION_MESSAGE
    if not user.institution.is_active:
        return DEACTIVATED_INSTITUTION_MESSAGE
    return None


class InstitutionContextMiddleware(MiddlewareMixin):
    """
    Phase 2 institution context middleware.

    MULTI_INSTITUTION_ENABLED=False: does nothing; SubscriptionCheckMiddleware,
    just before this one, checks the global subscription.
    MULTI_INSTITUTION_ENABLED=True: resolves request.institution from user or session.
    """

    def process_request(self, request):
        if not getattr(settings, 'MULTI_INSTITUTION_ENABLED', False):
            return None

        if not hasattr(request, 'user') or not request.user.is_authenticated:
            return None

        if any(request.path.startswith(url) for url in EXEMPT_URLS):
            return None

        return self._resolve_institution_context(request)

    # ─── Phase 2: Institution Context Resolution ───────────────────────────────

    def _resolve_institution_context(self, request):
        from ndas.custom_codes.choice import UserType
        from institution.models import Institution

        user_type = getattr(request.user, 'user_type', UserType.USER)

        if user_type == UserType.SUPERADMIN:
            response = self._resolve_superadmin_context(request, Institution)
            # These pages include the selector itself, so they open without an
            # active institution.
            return None if request.path.startswith('/institution/') else response
        else:
            return self._resolve_user_context(request)

    def _resolve_superadmin_context(self, request, Institution):
        active_id = request.session.get('active_institution_id')
        if active_id:
            # Per-request cache: avoid repeated DB hits within a single request cycle.
            # F1 FIX: Compare cached pk against session id — middleware can be called multiple
            # times per request, and the session could have changed between calls.
            cached = getattr(request, '_institution_cache', None)
            if cached is not None and cached.pk == active_id:
                request.institution = cached
                return None
            try:
                request.institution = Institution.objects.get(pk=active_id, is_active=True)
                request._institution_cache = request.institution
            except Institution.DoesNotExist:
                request.session.pop('active_institution_id', None)
                return redirect(reverse('institution:institution-selector'))
            except Institution.MultipleObjectsReturned:
                # PK collision is a data-integrity error — log it before redirecting
                logger.error(
                    "Data integrity error: multiple Institution rows with pk=%s. "
                    "Clearing session context for user=%s.",
                    active_id,
                    getattr(request.user, 'username', '?'),
                )
                request.session.pop('active_institution_id', None)
                return redirect(reverse('institution:institution-selector'))
        else:
            return redirect(reverse('institution:institution-selector'))
        return None

    def _resolve_user_context(self, request):
        denied = self._check_institution_access(request)
        if denied is not None:
            return denied
        # None only for an is_superuser account whose user_type is not SUPERADMIN.
        request.institution = request.user.institution
        return self._check_subscription(request)

    def _check_institution_access(self, request):
        """Log out a user whose institution is missing or deactivated."""
        denial_message = get_access_denial_message(request.user)
        if denial_message is None:
            return None

        from django.contrib.auth import logout as auth_logout
        institution = request.user.institution
        logger.warning(
            "Blocked access without an active institution: user=%s, institution=%s",
            request.user.username,
            institution.slug if institution else None,
        )
        auth_logout(request)
        # Discard pending messages, so a blocked login does not also report success.
        list(messages.get_messages(request))
        messages.error(request, denial_message)
        return redirect(reverse('user-login'))

    def _check_subscription(self, request):
        """Enforce per-institution subscription for ADMIN/USER (Phase 2 mode)."""
        if request.institution is None:
            return None

        from ndas.custom_codes.choice import SubscriptionStatus

        sub_status = request.institution.current_subscription_status

        if sub_status == SubscriptionStatus.EXPIRED:
            from django.contrib.auth import logout as auth_logout
            logger.warning(
                f"Blocked EXPIRED institution access: user={request.user.username}, "
                f"institution={request.institution.slug}"
            )
            username = request.user.username
            auth_logout(request)
            request.session['expired_username'] = username  # after logout(): it flushes the session
            messages.error(
                request,
                'Your institution subscription has expired. Please contact your administrator.'
            )
            return redirect(reverse('subscription-info'))

        if sub_status == SubscriptionStatus.GRACE:
            if request.method != 'GET' and not request.path.startswith('/referral/'):
                # Block writes during grace period (FR48).
                # /referral/ URLs are exempt — active referrals continue to completion.
                # New ones are refused by referral_initiate().
                messages.warning(
                    request,
                    'Your institution is in a grace period. Only read access is permitted. '
                    'Active referrals continue normally. Contact your administrator to renew.'
                )
                referer = request.META.get('HTTP_REFERER', '/')
                if not url_has_allowed_host_and_scheme(
                    referer,
                    allowed_hosts={request.get_host()},
                    require_https=request.is_secure(),
                ):
                    referer = '/'
                return HttpResponseRedirect(referer)

        return None
