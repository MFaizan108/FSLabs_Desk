from datetime import timedelta
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone

from accounts.decorators import admin_required
from accounts.models import User
from audit.models import AuditLog


@admin_required
def audit_logs_view(request):
    qs = AuditLog.objects.select_related("user").all()

    action_filter = (request.GET.get("action") or "").strip()
    user_filter = (request.GET.get("user") or "").strip()
    q = (request.GET.get("q") or "").strip()

    if action_filter:
        qs = qs.filter(action=action_filter)
    if user_filter and user_filter.isdigit():
        qs = qs.filter(user_id=int(user_filter))
    if q:
        qs = qs.filter(
            Q(target_object__icontains=q)
            | Q(ip_address__icontains=q)
            | Q(user__username__icontains=q)
            | Q(user_agent__icontains=q)
        )

    now = timezone.now()
    last_24h = now - timedelta(hours=24)
    last_7d = now - timedelta(days=7)

    security_stats = {
        "logins_24h": AuditLog.objects.filter(action=AuditLog.Action.LOGIN, timestamp__gte=last_24h).count(),
        "failed_logins_24h": AuditLog.objects.filter(action=AuditLog.Action.FAILED_LOGIN, timestamp__gte=last_24h).count(),
        "access_denied_7d": AuditLog.objects.filter(action=AuditLog.Action.ACCESS_DENIED, timestamp__gte=last_7d).count(),
        "exports_7d": AuditLog.objects.filter(action=AuditLog.Action.EXPORT_ATTEMPT, timestamp__gte=last_7d).count(),
    }

    paginator = Paginator(qs, 30)
    page_obj = paginator.get_page(request.GET.get("page"))
    users_list = User.objects.all().order_by("role", "username")

    context = {
        "page_obj": page_obj,
        "action_choices": AuditLog.Action.choices,
        "users_list": users_list,
        "action_filter": action_filter,
        "user_filter": user_filter,
        "q": q,
        "security_stats": security_stats,
        "active_nav": "audit",
    }
    return render(request, "audit/logs.html", context)
