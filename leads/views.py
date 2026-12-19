from datetime import timedelta
from decimal import Decimal
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import active_staff_required, admin_required
from accounts.models import User
from audit.models import AuditLog
from audit.utils import log_audit_event
from commissions.forms import DealPaymentForm
from commissions.models import CommissionPayout, DealPayment
from communications.models import ChatThread, Notification
from communications.views import get_counterparty_presence, mark_thread_messages_read
from leads.forms import LeadForm, LeadNoteForm
from leads.models import Lead, LeadActivity, LeadNote
from leads.services import export_leads_csv, export_leads_xlsx


def get_scoped_leads_qs(user):
    qs = Lead.objects.select_related("assigned_hunter").filter(is_archived=False)
    if user.is_admin_role:
        return qs
    return qs.filter(assigned_hunter=user)


def get_lead_or_403(request, lead_id: int) -> Lead:
    lead = get_object_or_404(Lead.objects.select_related("assigned_hunter"), pk=lead_id)
    if request.user.is_hunter_role and lead.assigned_hunter_id != request.user.id:
        log_audit_event(
            action=AuditLog.Action.ACCESS_DENIED,
            request=request,
            target_object=f"Lead:{lead.pk}",
            metadata={"reason": "idor_lead_access_blocked"},
        )
        raise PermissionDenied("You do not have permission to access this lead.")
    return lead


@active_staff_required
def dashboard_view(request):
    user = request.user
    now = timezone.now()
    today_end = now.replace(hour=23, minute=59, second=59, microsecond=999999)

    leads_qs = get_scoped_leads_qs(user)

    metrics = leads_qs.aggregate(
        active_leads=Count("id", filter=~Q(status__in=[Lead.Status.WON, Lead.Status.LOST])),
        followups_due_today=Count(
            "id",
            filter=Q(next_followup_at__isnull=False, next_followup_at__lte=today_end)
            & ~Q(status__in=[Lead.Status.WON, Lead.Status.LOST]),
        ),
        overdue_followups=Count(
            "id",
            filter=Q(next_followup_at__isnull=False, next_followup_at__lt=now)
            & ~Q(status__in=[Lead.Status.WON, Lead.Status.LOST]),
        ),
        pipeline_value_usd=Coalesce(
            Sum(
                Coalesce("final_value_usd", "estimated_value_usd"),
                filter=~Q(status__in=[Lead.Status.WON, Lead.Status.LOST]),
            ),
            Value(Decimal("0.00")),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        ),
        won_deals_count=Count("id", filter=Q(status=Lead.Status.WON)),
        won_value_usd=Coalesce(
            Sum(
                Coalesce("final_value_usd", "estimated_value_usd"),
                filter=Q(status=Lead.Status.WON),
            ),
            Value(Decimal("0.00")),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        ),
    )

    payouts_qs = CommissionPayout.objects.all()
    if user.is_hunter_role:
        payouts_qs = payouts_qs.filter(hunter=user)
    unpaid_commissions = payouts_qs.filter(
        payout_status__in=[
            CommissionPayout.PayoutStatus.UNPAID,
            CommissionPayout.PayoutStatus.SCHEDULED,
        ]
    ).aggregate(
        total=Coalesce(Sum("commission_amount_usd"), Value(Decimal("0.00")))
    )["total"]

    # Stage breakdown for clean pipeline distribution bar
    stage_counts_raw = leads_qs.values("status").annotate(
        count=Count("id"),
        value=Coalesce(
            Sum(Coalesce("final_value_usd", "estimated_value_usd")),
            Value(Decimal("0.00")),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        ),
    )
    stage_map = {row["status"]: row for row in stage_counts_raw}
    stage_breakdown = [
        {
            "code": code,
            "label": label,
            "count": stage_map.get(code, {}).get("count", 0),
            "value": stage_map.get(code, {}).get("value", Decimal("0.00")),
        }
        for code, label in Lead.Status.choices
    ]

    # Follow-ups due today / overdue
    urgent_followups = (
        leads_qs.filter(next_followup_at__isnull=False, next_followup_at__lte=today_end)
        .exclude(status__in=[Lead.Status.WON, Lead.Status.LOST])
        .order_by("next_followup_at")[:8]
    )

    # Recent activity feed (strictly scoped)
    activities_qs = LeadActivity.objects.select_related("lead", "actor")
    if user.is_hunter_role:
        activities_qs = activities_qs.filter(lead__assigned_hunter=user)
    recent_activities = activities_qs[:12]

    # Hunter leaderboard — STRICTLY ADMIN ONLY
    hunter_leaderboard = None
    if user.is_admin_role:
        hunter_leaderboard = (
            User.objects.filter(role=User.Role.HUNTER, is_active_hunter=True)
            .annotate(
                active_count=Count(
                    "assigned_leads",
                    filter=Q(assigned_leads__is_archived=False)
                    & ~Q(assigned_leads__status__in=[Lead.Status.WON, Lead.Status.LOST]),
                    distinct=True,
                ),
                won_count=Count(
                    "assigned_leads",
                    filter=Q(assigned_leads__is_archived=False, assigned_leads__status=Lead.Status.WON),
                    distinct=True,
                ),
                won_value=Coalesce(
                    Sum(
                        Coalesce("assigned_leads__final_value_usd", "assigned_leads__estimated_value_usd"),
                        filter=Q(assigned_leads__is_archived=False, assigned_leads__status=Lead.Status.WON),
                    ),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                ),
                unpaid_comm=Coalesce(
                    Sum(
                        "commission_payouts__commission_amount_usd",
                        filter=Q(commission_payouts__payout_status=CommissionPayout.PayoutStatus.UNPAID),
                    ),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                ),
            )
            .order_by("-won_value", "-won_count", "-active_count")[:10]
        )

    context = {
        "metrics": metrics,
        "unpaid_commissions": unpaid_commissions,
        "stage_breakdown": stage_breakdown,
        "urgent_followups": urgent_followups,
        "recent_activities": recent_activities,
        "hunter_leaderboard": hunter_leaderboard,
        "now": now,
        "active_nav": "dashboard",
    }
    return render(request, "leads/dashboard.html", context)


def _apply_lead_filters(request, qs):
    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()
    service = (request.GET.get("service") or "").strip()
    source = (request.GET.get("source") or "").strip()
    priority = (request.GET.get("priority") or "").strip()
    followup = (request.GET.get("followup") or "").strip()
    hunter_id = (request.GET.get("hunter") or "").strip()

    if q:
        qs = qs.filter(
            Q(company_name__icontains=q)
            | Q(contact_name__icontains=q)
            | Q(email__icontains=q)
            | Q(niche__icontains=q)
            | Q(country__icontains=q)
            | Q(website_url__icontains=q)
        )
    if status:
        qs = qs.filter(status=status)
    if service:
        qs = qs.filter(service_needed=service)
    if source:
        qs = qs.filter(source=source)
    if priority:
        qs = qs.filter(priority=priority)

    now = timezone.now()
    today_end = now.replace(hour=23, minute=59, second=59, microsecond=999999)
    if followup == "overdue":
        qs = qs.filter(next_followup_at__lt=now).exclude(status__in=[Lead.Status.WON, Lead.Status.LOST])
    elif followup == "due_today":
        qs = qs.filter(next_followup_at__lte=today_end).exclude(status__in=[Lead.Status.WON, Lead.Status.LOST])
    elif followup == "upcoming":
        qs = qs.filter(next_followup_at__gt=today_end, next_followup_at__lte=now + timedelta(days=7))
    elif followup == "none":
        qs = qs.filter(next_followup_at__isnull=True)

    # Hunter filter strictly restricted to Admin
    if request.user.is_admin_role and hunter_id:
        if hunter_id == "unassigned":
            qs = qs.filter(assigned_hunter__isnull=True)
        elif hunter_id.isdigit():
            qs = qs.filter(assigned_hunter_id=int(hunter_id))

    sort = (request.GET.get("sort") or "updated").strip()
    sort_map = {
        "updated": "-updated_at",
        "created": "-created_at",
        "company": "company_name",
        "value_desc": "-estimated_value_usd",
        "value_asc": "estimated_value_usd",
        "followup": "next_followup_at",
    }
    qs = qs.order_by(sort_map.get(sort, "-updated_at"))
    return qs


@active_staff_required
def pipeline_view(request):
    view_mode = request.GET.get("view", "table")
    if view_mode not in {"table", "kanban"}:
        view_mode = "table"

    base_qs = get_scoped_leads_qs(request.user)
    filtered_qs = _apply_lead_filters(request, base_qs)

    summary = filtered_qs.aggregate(
        total_count=Count("id"),
        total_value=Coalesce(
            Sum(Coalesce("final_value_usd", "estimated_value_usd")),
            Value(Decimal("0.00")),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        ),
    )

    page_obj = None
    kanban_columns = None

    if view_mode == "kanban":
        # Fetch up to 250 leads cleanly in a single query for Kanban rendering
        all_leads = list(filtered_qs[:250])
        grouped = {code: [] for code, _ in Lead.Status.choices}
        for lead in all_leads:
            grouped.setdefault(lead.status, []).append(lead)
        kanban_columns = []
        for code, label in Lead.Status.choices:
            col_leads = grouped.get(code, [])
            col_total = sum((l.deal_value_usd for l in col_leads), Decimal("0.00"))
            kanban_columns.append(
                {
                    "code": code,
                    "label": label,
                    "leads": col_leads,
                    "count": len(col_leads),
                    "total_value": col_total,
                }
            )
    else:
        paginator = Paginator(filtered_qs, getattr(settings, "DEFAULT_PAGE_SIZE", 20))
        page_obj = paginator.get_page(request.GET.get("page"))

    hunters_filter_list = None
    if request.user.is_admin_role:
        hunters_filter_list = User.objects.filter(is_active=True).order_by("role", "first_name", "username")

    context = {
        "view_mode": view_mode,
        "page_obj": page_obj,
        "kanban_columns": kanban_columns,
        "summary": summary,
        "status_choices": Lead.Status.choices,
        "service_choices": Lead.ServiceNeeded.choices,
        "source_choices": Lead.Source.choices,
        "priority_choices": Lead.Priority.choices,
        "hunters_filter_list": hunters_filter_list,
        "filters": {
            "q": request.GET.get("q", ""),
            "status": request.GET.get("status", ""),
            "service": request.GET.get("service", ""),
            "source": request.GET.get("source", ""),
            "priority": request.GET.get("priority", ""),
            "followup": request.GET.get("followup", ""),
            "hunter": request.GET.get("hunter", ""),
            "sort": request.GET.get("sort", "updated"),
        },
        "now": timezone.now(),
        "active_nav": "leads",
    }
    return render(request, "leads/pipeline.html", context)


@active_staff_required
def lead_create_view(request):
    form = LeadForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            lead = form.save(commit=False)
            if request.user.is_hunter_role:
                lead.assigned_hunter = request.user
            elif not lead.assigned_hunter:
                lead.assigned_hunter = request.user
            lead.save()

            LeadActivity.objects.create(
                lead=lead,
                actor=request.user,
                action_type=LeadActivity.ActionType.CREATED,
                new_value=f"{lead.get_status_display()} · ${lead.estimated_value_usd}",
            )

            # Auto-create lead-specific discussion thread
            ChatThread.objects.get_or_create(
                thread_type=ChatThread.ThreadType.LEAD,
                lead=lead,
                defaults={
                    "hunter": lead.assigned_hunter if lead.assigned_hunter and lead.assigned_hunter.is_hunter_role else None,
                    "subject": f"{lead.company_name} ({lead.lead_code})",
                },
            )

            if lead.assigned_hunter and lead.assigned_hunter_id != request.user.id:
                Notification.objects.create(
                    recipient=lead.assigned_hunter,
                    notification_type=Notification.NotificationType.LEAD_ASSIGNED,
                    title=f"New lead assigned: {lead.company_name}",
                    message=f"{request.user.display_name} assigned {lead.lead_code} ({lead.contact_name}) to you.",
                    target_url=reverse("leads:detail", kwargs={"lead_id": lead.pk}),
                )

            log_audit_event(
                action=AuditLog.Action.LEAD_CREATE,
                request=request,
                target_object=f"Lead:{lead.pk}",
                metadata={"company": lead.company_name, "status": lead.status},
            )

        messages.success(request, f"Lead {lead.lead_code} ({lead.company_name}) created.")
        return redirect("leads:detail", lead_id=lead.pk)

    return render(
        request,
        "leads/lead_form.html",
        {"form": form, "is_edit": False, "active_nav": "leads"},
    )


@active_staff_required
def lead_detail_view(request, lead_id: int):
    lead = get_lead_or_403(request, lead_id)

    log_audit_event(
        action=AuditLog.Action.LEAD_VIEW,
        request=request,
        target_object=f"Lead:{lead.pk}",
        metadata={"lead_code": lead.lead_code},
    )

    notes = lead.notes.select_related("author").all()
    activities = lead.activities.select_related("actor").all()[:50]
    payments = lead.payments.select_related("recorded_by", "commission_payout", "commission_payout__hunter").all()

    payment_totals = payments.aggregate(
        cleared_usd=Coalesce(Sum("amount_received_usd", filter=Q(is_cleared=True)), Value(Decimal("0.00"))),
        pending_usd=Coalesce(Sum("amount_received_usd", filter=Q(is_cleared=False)), Value(Decimal("0.00"))),
    )
    commission_totals = lead.commission_payouts.aggregate(
        total_comm=Coalesce(Sum("commission_amount_usd"), Value(Decimal("0.00"))),
        paid_comm=Coalesce(
            Sum("commission_amount_usd", filter=Q(payout_status=CommissionPayout.PayoutStatus.PAID)),
            Value(Decimal("0.00")),
        ),
    )

    chat_thread, _ = ChatThread.objects.get_or_create(
        thread_type=ChatThread.ThreadType.LEAD,
        lead=lead,
        defaults={
            "hunter": lead.assigned_hunter if lead.assigned_hunter and lead.assigned_hunter.is_hunter_role else None,
            "subject": f"{lead.company_name} ({lead.lead_code})",
        },
    )
    mark_thread_messages_read(chat_thread, request.user)
    chat_messages = list(chat_thread.messages.select_related("sender").all())
    chat_counterparty_presence = get_counterparty_presence(request.user, chat_thread)

    note_form = LeadNoteForm()
    payment_form = DealPaymentForm() if request.user.is_admin_role else None

    context = {
        "lead": lead,
        "notes": notes,
        "activities": activities,
        "payments": payments,
        "payment_totals": payment_totals,
        "commission_totals": commission_totals,
        "chat_thread": chat_thread,
        "chat_messages": chat_messages,
        "chat_counterparty_presence": chat_counterparty_presence,
        "note_form": note_form,
        "payment_form": payment_form,
        "status_choices": Lead.Status.choices,
        "now": timezone.now(),
        "active_nav": "leads",
    }
    return render(request, "leads/lead_detail.html", context)


@active_staff_required
def lead_edit_view(request, lead_id: int):
    lead = get_lead_or_403(request, lead_id)
    old_status = lead.status
    old_est = lead.estimated_value_usd
    old_final = lead.final_value_usd
    old_hunter_id = lead.assigned_hunter_id
    old_hunter_name = lead.assigned_hunter.display_name if lead.assigned_hunter else "Unassigned"
    old_followup = lead.next_followup_at

    form = LeadForm(request.POST or None, instance=lead, user=request.user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            updated = form.save(commit=False)
            if request.user.is_hunter_role:
                updated.assigned_hunter_id = old_hunter_id
            updated.save()

            if updated.status != old_status:
                LeadActivity.objects.create(
                    lead=updated,
                    actor=request.user,
                    action_type=LeadActivity.ActionType.STATUS_CHANGE,
                    old_value=dict(Lead.Status.choices).get(old_status, old_status),
                    new_value=updated.get_status_display(),
                )
            if updated.estimated_value_usd != old_est or updated.final_value_usd != old_final:
                LeadActivity.objects.create(
                    lead=updated,
                    actor=request.user,
                    action_type=LeadActivity.ActionType.VALUE_UPDATE,
                    old_value=f"Est ${old_est} / Final ${old_final or 0}",
                    new_value=f"Est ${updated.estimated_value_usd} / Final ${updated.final_value_usd or 0}",
                )
            if updated.assigned_hunter_id != old_hunter_id:
                new_hunter_name = updated.assigned_hunter.display_name if updated.assigned_hunter else "Unassigned"
                LeadActivity.objects.create(
                    lead=updated,
                    actor=request.user,
                    action_type=LeadActivity.ActionType.REASSIGNED,
                    old_value=old_hunter_name,
                    new_value=new_hunter_name,
                )
                if updated.assigned_hunter and updated.assigned_hunter_id != request.user.id:
                    Notification.objects.create(
                        recipient=updated.assigned_hunter,
                        notification_type=Notification.NotificationType.LEAD_ASSIGNED,
                        title=f"Lead assigned: {updated.company_name}",
                        message=f"{request.user.display_name} assigned {updated.lead_code} to you.",
                        target_url=reverse("leads:detail", kwargs={"lead_id": updated.pk}),
                    )
            if updated.next_followup_at != old_followup:
                LeadActivity.objects.create(
                    lead=updated,
                    actor=request.user,
                    action_type=LeadActivity.ActionType.FOLLOWUP_UPDATED,
                    old_value=old_followup.strftime("%Y-%m-%d %H:%M") if old_followup else "None",
                    new_value=updated.next_followup_at.strftime("%Y-%m-%d %H:%M") if updated.next_followup_at else "Cleared",
                )

            log_audit_event(
                action=AuditLog.Action.LEAD_UPDATE,
                request=request,
                target_object=f"Lead:{updated.pk}",
                metadata={"lead_code": updated.lead_code, "status": updated.status},
            )

        messages.success(request, f"Saved changes to {updated.lead_code} ({updated.company_name}).")
        return redirect("leads:detail", lead_id=updated.pk)

    return render(
        request,
        "leads/lead_form.html",
        {"form": form, "lead": lead, "is_edit": True, "active_nav": "leads"},
    )


@active_staff_required
@require_POST
def lead_status_update_view(request, lead_id: int):
    lead = get_lead_or_403(request, lead_id)
    new_status = (request.POST.get("status") or "").strip()
    valid_statuses = {code for code, _ in Lead.Status.choices}
    if new_status not in valid_statuses:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"error": "Invalid status"}, status=400)
        messages.error(request, "Invalid lead status.")
        return redirect("leads:detail", lead_id=lead.pk)

    if new_status != lead.status:
        old_label = lead.get_status_display()
        lead.status = new_status
        if new_status in {Lead.Status.CONTACTED, Lead.Status.REPLIED, Lead.Status.PROPOSAL_SENT}:
            lead.last_contacted_at = timezone.now()
        lead.save(update_fields=["status", "last_contacted_at", "updated_at"])

        LeadActivity.objects.create(
            lead=lead,
            actor=request.user,
            action_type=LeadActivity.ActionType.STATUS_CHANGE,
            old_value=old_label,
            new_value=lead.get_status_display(),
        )
        log_audit_event(
            action=AuditLog.Action.LEAD_UPDATE,
            request=request,
            target_object=f"Lead:{lead.pk}",
            metadata={"field": "status", "old": old_label, "new": lead.get_status_display()},
        )

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(
            {
                "ok": True,
                "lead_id": lead.pk,
                "status": lead.status,
                "status_label": lead.get_status_display(),
            }
        )
    messages.success(request, f"Status updated to {lead.get_status_display()}.")
    return redirect("leads:detail", lead_id=lead.pk)


@active_staff_required
@require_POST
def lead_note_create_view(request, lead_id: int):
    lead = get_lead_or_403(request, lead_id)
    form = LeadNoteForm(request.POST)
    if form.is_valid():
        note = form.save(commit=False)
        note.lead = lead
        note.author = request.user
        note.save()

        lead.last_contacted_at = timezone.now()
        lead.save(update_fields=["last_contacted_at", "updated_at"])

        LeadActivity.objects.create(
            lead=lead,
            actor=request.user,
            action_type=LeadActivity.ActionType.NOTE_ADDED,
            new_value=note.content[:140],
        )
        log_audit_event(
            action=AuditLog.Action.LEAD_UPDATE,
            request=request,
            target_object=f"Lead:{lead.pk}",
            metadata={"note_id": note.pk},
        )
        messages.success(request, "Note added to lead timeline.")
    else:
        messages.error(request, "Note cannot be empty.")
    return redirect("leads:detail", lead_id=lead.pk)


@active_staff_required
@require_POST
def lead_delete_view(request, lead_id: int):
    if not request.user.is_admin_role:
        log_audit_event(
            action=AuditLog.Action.ACCESS_DENIED,
            request=request,
            target_object=f"Lead:{lead_id}",
            metadata={"reason": "hunter_delete_lead_blocked"},
        )
        raise PermissionDenied("Only administrators can permanently delete leads.")

    lead = get_object_or_404(Lead, pk=lead_id)
    code = lead.lead_code
    company = lead.company_name
    lead.delete()

    log_audit_event(
        action=AuditLog.Action.LEAD_DELETE,
        request=request,
        target_object=f"Lead:{lead_id}",
        metadata={"lead_code": code, "company_name": company},
    )
    messages.warning(request, f"Lead {code} ({company}) permanently deleted.")
    return redirect("leads:pipeline")


@active_staff_required
@require_GET
def lead_export_view(request):
    export_format = (request.GET.get("format") or "csv").strip().lower()
    if not request.user.is_admin_role:
        log_audit_event(
            action=AuditLog.Action.EXPORT_ATTEMPT,
            request=request,
            target_object="LeadsExport",
            metadata={"allowed": False, "format": export_format},
        )
        raise PermissionDenied("Bulk export is restricted to administrators.")

    qs = _apply_lead_filters(request, get_scoped_leads_qs(request.user))
    log_audit_event(
        action=AuditLog.Action.EXPORT_ATTEMPT,
        request=request,
        target_object="LeadsExport",
        metadata={"allowed": True, "format": export_format, "count": qs.count()},
    )
    if export_format == "xlsx":
        return export_leads_xlsx(qs)
    return export_leads_csv(qs)


@active_staff_required
@require_GET
def duplicate_check_api(request):
    email = (request.GET.get("email") or "").strip()
    website_url = (request.GET.get("website_url") or "").strip()
    exclude_pk = request.GET.get("exclude_id")
    exclude_id = int(exclude_pk) if exclude_pk and exclude_pk.isdigit() else None

    dup, matched_by = Lead.find_duplicate(
        email=email, website_url=website_url, exclude_pk=exclude_id
    )
    if not dup:
        return JsonResponse({"duplicate": False})

    # Zero-Data-Leak response for hunters
    if request.user.is_admin_role:
        owner = dup.assigned_hunter.display_name if dup.assigned_hunter else "Unassigned"
        return JsonResponse(
            {
                "duplicate": True,
                "matched_by": matched_by,
                "message": f"Existing lead {dup.lead_code} ({dup.company_name}) owned by {owner} matches this {matched_by}.",
                "lead_url": reverse("leads:detail", kwargs={"lead_id": dup.pk}),
            }
        )
    if dup.assigned_hunter_id == request.user.id:
        return JsonResponse(
            {
                "duplicate": True,
                "matched_by": matched_by,
                "message": f"You already have an active lead ({dup.lead_code} · {dup.company_name}) with this {matched_by}.",
                "lead_url": reverse("leads:detail", kwargs={"lead_id": dup.pk}),
            }
        )
    return JsonResponse(
        {
            "duplicate": True,
            "matched_by": matched_by,
            "message": f"Blocked: another team member already owns a lead matching this {matched_by}.",
        }
    )


@active_staff_required
@require_GET
def global_search_api(request):
    q = (request.GET.get("q") or "").strip()
    if len(q) < 2:
        return JsonResponse({"results": []})

    leads = get_scoped_leads_qs(request.user).filter(
        Q(company_name__icontains=q)
        | Q(contact_name__icontains=q)
        | Q(email__icontains=q)
        | Q(niche__icontains=q)
    )[:7]

    results = [
        {
            "type": "Lead",
            "title": f"{lead.company_name} — {lead.contact_name}",
            "subtitle": f"{lead.lead_code} · {lead.get_status_display()} · ${lead.deal_value_usd:,.0f}",
            "url": reverse("leads:detail", kwargs={"lead_id": lead.pk}),
        }
        for lead in leads
    ]

    if request.user.is_admin_role:
        hunters = User.objects.filter(role=User.Role.HUNTER).filter(
            Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(username__icontains=q) | Q(email__icontains=q)
        )[:3]
        for h in hunters:
            results.append(
                {
                    "type": "Hunter",
                    "title": h.display_name,
                    "subtitle": f"@{h.username} · {h.commission_rate}% commission",
                    "url": reverse("accounts:hunters_list"),
                }
            )

    return JsonResponse({"results": results})
