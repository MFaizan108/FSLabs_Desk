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


def _normalize_identifiers(username_or_identifiers) -> set[str]:
    if username_or_identifiers is None:
        return set()
    if isinstance(username_or_identifiers, str):
        raw_items = [username_or_identifiers]
    else:
        raw_items = list(username_or_identifiers)
    normalized = set()
    for item in raw_items:
        val = (item or "").strip().lower()
        if val:
            normalized.add(val)
    return normalized


def _build_identifier_filters(identifiers: set[str], user=None) -> Q:
    filters = Q()
    if user is not None and getattr(user, "pk", None):
        filters |= Q(user=user)
    for ident in identifiers:
        filters |= Q(metadata_json__username=ident)
        filters |= Q(metadata_json__raw_identifier=ident)
        filters |= Q(target_object__iexact=ident)
    return filters


def check_login_lockout(request, username_or_identifiers) -> tuple[bool, int]:
    """
    Checks recent FAILED_LOGIN attempts in AuditLog within the lockout window
    for either the IP address or attempted username/email.
    Attempts logged with reason='lockout_active' do NOT extend the lockout window.
    Returns (is_locked, remaining_minutes).
    """
    max_attempts = getattr(settings, "LOGIN_MAX_FAILED_ATTEMPTS", 5)
    lockout_minutes = getattr(settings, "LOGIN_LOCKOUT_MINUTES", 15)
    window_start = timezone.now() - timedelta(minutes=lockout_minutes)
    ip_address = get_client_ip(request)
    identifiers = _normalize_identifiers(username_or_identifiers)

    filters = _build_identifier_filters(identifiers)
    if ip_address:
        filters |= Q(ip_address=ip_address)

    if not filters:
        return False, 0

    recent_failures = list(
        AuditLog.objects.filter(
            action=AuditLog.Action.FAILED_LOGIN,
            timestamp__gte=window_start,
        )
        .filter(filters)
        .order_by("-timestamp")
    )

    counted_failures = [
        entry
        for entry in recent_failures
        if (entry.metadata_json or {}).get("reason") != "lockout_active"
    ]

    if len(counted_failures) >= max_attempts:
        latest = counted_failures[0]
        unlock_at = latest.timestamp + timedelta(minutes=lockout_minutes)
        remaining = max(1, int((unlock_at - timezone.now()).total_seconds() // 60) + 1)
        return True, remaining
    return False, 0


def get_user_lockout_status(user) -> tuple[bool, int, int]:
    """
    Returns (is_locked, remaining_minutes, recent_failure_count) for a given User
    within the active login lockout window.
    """
    max_attempts = getattr(settings, "LOGIN_MAX_FAILED_ATTEMPTS", 5)
    lockout_minutes = getattr(settings, "LOGIN_LOCKOUT_MINUTES", 15)
    window_start = timezone.now() - timedelta(minutes=lockout_minutes)

    identifiers = _normalize_identifiers([user.username, user.email])
    filters = _build_identifier_filters(identifiers, user=user)
    if not filters:
        return False, 0, 0

    recent_failures = list(
        AuditLog.objects.filter(
            action=AuditLog.Action.FAILED_LOGIN,
            timestamp__gte=window_start,
        )
        .filter(filters)
        .order_by("-timestamp")
    )

    # Also include failed attempts from any IP that failed on this user's credentials
    related_ips = {e.ip_address for e in recent_failures if e.ip_address}
    if related_ips:
        recent_failures = list(
            AuditLog.objects.filter(
                action=AuditLog.Action.FAILED_LOGIN,
                timestamp__gte=window_start,
            )
            .filter(filters | Q(ip_address__in=related_ips))
            .order_by("-timestamp")
        )

    counted_failures = [
        entry
        for entry in recent_failures
        if (entry.metadata_json or {}).get("reason") != "lockout_active"
    ]
    count = len(counted_failures)
    if count >= max_attempts:
        latest = counted_failures[0]
        unlock_at = latest.timestamp + timedelta(minutes=lockout_minutes)
        remaining = max(1, int((unlock_at - timezone.now()).total_seconds() // 60) + 1)
        return True, remaining, count
    return False, 0, count


def clear_login_lockout_for_user(user=None, extra_identifiers=None, include_related_ips: bool = True) -> int:
    """
    Clears recent FAILED_LOGIN lockout entries within the active lockout window
    for a user (matching user FK, username, email, extra_identifiers, and optionally
    related client IPs that failed on this user).
    Returns the number of AuditLog entries deleted.
    """
    lockout_minutes = getattr(settings, "LOGIN_LOCKOUT_MINUTES", 15)
    window_start = timezone.now() - timedelta(minutes=lockout_minutes)

    raw_idents = list(extra_identifiers or [])
    if user is not None:
        raw_idents.extend([user.username, user.email])
    identifiers = _normalize_identifiers(raw_idents)

    filters = _build_identifier_filters(identifiers, user=user)
    if not filters:
        return 0

    qs = AuditLog.objects.filter(
        action=AuditLog.Action.FAILED_LOGIN,
        timestamp__gte=window_start,
    ).filter(filters)

    if include_related_ips:
        related_ips = list(
            qs.exclude(ip_address__isnull=True).values_list("ip_address", flat=True).distinct()
        )
        if related_ips:
            qs = AuditLog.objects.filter(
                action=AuditLog.Action.FAILED_LOGIN,
                timestamp__gte=window_start,
            ).filter(filters | Q(ip_address__in=related_ips))

    deleted_count, _ = qs.delete()
    return deleted_count


def clear_all_login_lockouts() -> int:
    """Clears all FAILED_LOGIN entries within the active lockout window."""
    lockout_minutes = getattr(settings, "LOGIN_LOCKOUT_MINUTES", 15)
    window_start = timezone.now() - timedelta(minutes=lockout_minutes)
    deleted_count, _ = AuditLog.objects.filter(
        action=AuditLog.Action.FAILED_LOGIN,
        timestamp__gte=window_start,
    ).delete()
    return deleted_count
