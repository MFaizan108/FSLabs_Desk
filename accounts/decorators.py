from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse


def admin_required(view_func):
    """Strictly restricts a view to authenticated ADMIN users. Returns 403 for Hunters."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_admin_role:
            if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.path.startswith("/api/"):
                return JsonResponse({"error": "Forbidden: Admin privileges required."}, status=403)
            raise PermissionDenied("Admin privileges required.")
        return view_func(request, *args, **kwargs)

    return _wrapped


def active_staff_required(view_func):
    """Requires authenticated user who is either ADMIN or an active hunter."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_active or (user.is_hunter_role and not user.is_active_hunter):
            raise PermissionDenied("Account is deactivated.")
        return view_func(request, *args, **kwargs)

    return _wrapped
