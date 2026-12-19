from datetime import timedelta
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

UserModel = get_user_model()


class SessionInactivityMiddleware:
    """Logs out authenticated users after configured inactivity period."""

    SESSION_KEY = "_fslab_last_activity_ts"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            timeout = getattr(settings, "SESSION_INACTIVITY_TIMEOUT_SECONDS", 28800)
            now_ts = int(timezone.now().timestamp())
            last_ts = request.session.get(self.SESSION_KEY)
            if last_ts is not None and (now_ts - int(last_ts)) > timeout:
                logout(request)
                messages.warning(request, "Your session expired due to inactivity. Please sign in again.")
                return redirect("accounts:login")
            request.session[self.SESSION_KEY] = now_ts
        return self.get_response(request)


class ActiveHunterEnforcementMiddleware:
    """Immediately revokes active sessions if an Admin deactivates a hunter."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.is_hunter_role and not user.is_active_hunter:
            logout(request)
            messages.error(request, "Your hunter account has been deactivated by an administrator.")
            return redirect("accounts:login")
        return self.get_response(request)


class ForcedPasswordChangeMiddleware:
    """Forces newly added hunters with temporary passwords to set a new password on first login."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and getattr(user, "must_change_password", False):
            allowed_paths = {
                reverse("accounts:force_password_change"),
                reverse("accounts:logout"),
                "/favicon.ico",
            }
            if request.path not in allowed_paths and not request.path.startswith("/static/"):
                return redirect("accounts:force_password_change")
        return self.get_response(request)


class LastSeenMiddleware:
    """Updates user.last_seen_at throttled to once per 25 seconds to avoid write amplification."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated:
            user.touch_last_seen()
        return self.get_response(request)
