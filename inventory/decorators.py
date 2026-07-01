from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from .models import UserProfile


def is_admin(user):
    return user.is_superuser or getattr(getattr(user, 'profile', None), 'role', None) == UserProfile.ADMIN


def is_staff_role(user):
    return is_admin(user) or getattr(getattr(user, 'profile', None), 'role', None) == UserProfile.STAFF


def role_required(*roles):
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if request.user.is_superuser:
                return view_func(request, *args, **kwargs)
            profile_role = getattr(getattr(request.user, 'profile', None), 'role', None)
            if profile_role in roles:
                return view_func(request, *args, **kwargs)
            messages.error(request, 'You do not have permission to access that page.')
            return redirect('dashboard')
        return wrapper
    return decorator
