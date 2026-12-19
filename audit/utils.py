from datetime import timedelta
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from audit.models import AuditLog


def get_client_ip(request) -> str:
    """Extract client IP safely behind Cloudflare + Nginx."""
    if request is None:
        return ""
    cf_ip = request.META.get("HTTP_CF_CONNECTING_IP")
    if cf_ip:
        return cf_ip.strip()
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return (request.META.get("REMOTE_ADDR") or "").strip()


def get_user_agent(request) -> str:
    if request is None:
        return ""
    return (request.META.get("HTTP_USER_AGENT") or "")[:500]


def log_audit_event(
    *,
    action: str,
    request=None,
    user=None,
    target_object: str = "",
    metadata: dict | None = None,
) -> AuditLog:
    resolved_user = user
    if resolved_user is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        resolved_user = request.user

    ip_address = get_client_ip(request) or None
    return AuditLog.objects.create(
        user=resolved_user,
        action=action,
        ip_address=ip_address,
        user_agent=get_user_agent(request),
        target_object=target_object[:255],
        metadata_json=metadata or {},
    )


def check_login_lockout(request, username: str) -> tuple[bool, int]:
    """
    Checks recent FAILED_LOGIN attempts in AuditLog within the lockout window
    for either the IP address or attempted username.
    Returns (is_locked, remaining_minutes).
    """
    max_attempts = getattr(settings, "LOGIN_MAX_FAILED_ATTEMPTS", 5)
    lockout_minutes = getattr(settings, "LOGIN_LOCKOUT_MINUTES", 15)
    window_start = timezone.now() - timedelta(minutes=lockout_minutes)
    ip_address = get_client_ip(request)
    normalized_username = (username or "").strip().lower()

    filters = Q()
    if ip_address:
        filters |= Q(ip_address=ip_address)
    if normalized_username:
        filters |= Q(metadata_json__username=normalized_username)

    if not filters:
        return False, 0

    recent_failures = AuditLog.objects.filter(
        action=AuditLog.Action.FAILED_LOGIN,
        timestamp__gte=window_start,
    ).filter(filters)

    count = recent_failures.count()
    if count >= max_attempts:
        latest = recent_failures.order_by("-timestamp").first()
        if latest:
            unlock_at = latest.timestamp + timedelta(minutes=lockout_minutes)
            remaining = max(1, int((unlock_at - timezone.now()).total_seconds() // 60) + 1)
            return True, remaining
        return True, lockout_minutes
    return False, 0
