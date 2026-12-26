from functools import wraps
from django.shortcuts import redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from ndas.custom_codes.choice import UserType


def is_user_admin(user):
    """Whether `user` may administer accounts: a superuser, or ADMIN/SUPERADMIN user_type; plain is_staff is not enough."""
    return user.is_superuser or user.user_type in (UserType.ADMIN, UserType.SUPERADMIN)


def admin_required(view_func):
    """Decorator to require admin access (see is_user_admin)."""
    @wraps(view_func)
    @login_required(login_url='user-login')
    def wrapper(request, *args, **kwargs):
        if not is_user_admin(request.user):
            messages.error(request, 'You do not have permission to access this area.')
            return redirect('user-view', pk=request.user.pk)
        return view_func(request, *args, **kwargs)
    return wrapper


def superuser_required(view_func):
    """Decorator to require superuser access."""
    @wraps(view_func)
    @login_required(login_url='user-login')
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            messages.error(request, 'You do not have permission to access this area.')
            return redirect('user-view', pk=request.user.pk)
        return view_func(request, *args, **kwargs)
    return wrapper
