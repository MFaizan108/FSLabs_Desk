from decimal import Decimal
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import active_staff_required, admin_required
from accounts.models import User
from audit.models import AuditLog
from audit.utils import log_audit_event
from commissions.forms import DealPaymentForm, PayoutUpdateForm, StandalonePaymentForm
from commissions.models import CommissionPayout, DealPayment
from communications.models import Notification
from communications.services.sms import SMSService
from leads.models import Lead, LeadActivity


@active_staff_required
def commissions_ledger_view(request):
    user = request.user
    payouts_qs = CommissionPayout.objects.select_related(
        "hunter", "lead", "deal_payment"
    )
    payments_qs = DealPayment.objects.select_related(
        "lead", "lead__assigned_hunter", "recorded_by", "commission_payout"
    )

    if user.is_hunter_role:
        payouts_qs = payouts_qs.filter(hunter=user)
        payments_qs = payments_qs.filter(lead__assigned_hunter=user)

    status_filter = (request.GET.get("status") or "").strip()
    hunter_filter = (request.GET.get("hunter") or "").strip()

    if status_filter:
        payouts_qs = payouts_qs.filter(payout_status=status_filter)
    if user.is_admin_role and hunter_filter and hunter_filter.isdigit():
        payouts_qs = payouts_qs.filter(hunter_id=int(hunter_filter))
        payments_qs = payments_qs.filter(lead__assigned_hunter_id=int(hunter_filter))

    totals = payouts_qs.aggregate(
        unpaid_total=Coalesce(
            Sum("commission_amount_usd", filter=Q(payout_status=CommissionPayout.PayoutStatus.UNPAID)),
            Value(Decimal("0.00")),
        ),
        scheduled_total=Coalesce(
            Sum("commission_amount_usd", filter=Q(payout_status=CommissionPayout.PayoutStatus.SCHEDULED)),
            Value(Decimal("0.00")),
        ),
        paid_total=Coalesce(
            Sum("commission_amount_usd", filter=Q(payout_status=CommissionPayout.PayoutStatus.PAID)),
            Value(Decimal("0.00")),
        ),
        lifetime_total=Coalesce(Sum("commission_amount_usd"), Value(Decimal("0.00"))),
    )

    cleared_payments_total = payments_qs.filter(is_cleared=True).aggregate(
        total=Coalesce(Sum("amount_received_usd"), Value(Decimal("0.00")))
    )["total"]

    paginator = Paginator(payouts_qs, getattr(settings, "DEFAULT_PAGE_SIZE", 20))
    page_obj = paginator.get_page(request.GET.get("page"))

    hunters_list = None
    standalone_payment_form = None
    if user.is_admin_role:
        hunters_list = User.objects.filter(role=User.Role.HUNTER).order_by("first_name", "username")
        standalone_payment_form = StandalonePaymentForm()

    context = {
        "page_obj": page_obj,
        "recent_payments": payments_qs[:15],
        "totals": totals,
        "cleared_payments_total": cleared_payments_total,
        "payout_statuses": CommissionPayout.PayoutStatus.choices,
        "hunters_list": hunters_list,
        "standalone_payment_form": standalone_payment_form,
        "status_filter": status_filter,
        "hunter_filter": hunter_filter,
        "active_nav": "commissions",
    }
    return render(request, "commissions/ledger.html", context)


@admin_required
@require_POST
def record_payment_view(request, lead_id: int | None = None):
    if lead_id is not None:
        lead = get_object_or_404(Lead.objects.select_related("assigned_hunter"), pk=lead_id)
        form = DealPaymentForm(request.POST)
        redirect_target = ("leads:detail", {"lead_id": lead.pk})
    else:
        form = StandalonePaymentForm(request.POST)
        lead = None
        redirect_target = ("commissions:ledger", {})

    if form.is_valid():
        with transaction.atomic():
            payment = form.save(commit=False)
            if lead is not None:
                payment.lead = lead
            else:
                lead = payment.lead
            payment.recorded_by = request.user
            payment.save()

            LeadActivity.objects.create(
                lead=lead,
                actor=request.user,
                action_type=LeadActivity.ActionType.PAYMENT_ADDED,
                new_value=f"${payment.amount_received_usd:,.2f} ({payment.get_payment_method_display()})",
            )

            log_audit_event(
                action=AuditLog.Action.PAYMENT_RECORDED,
                request=request,
                target_object=f"DealPayment:{payment.pk}",
                metadata={
                    "lead_id": lead.pk,
                    "amount_usd": str(payment.amount_received_usd),
                    "is_cleared": payment.is_cleared,
                },
            )

            if payment.is_cleared and lead.assigned_hunter and lead.assigned_hunter_id != request.user.id:
                payout = CommissionPayout.objects.filter(deal_payment=payment).first()
                comm_str = f"${payout.commission_amount_usd:,.2f}" if payout else "$0.00"
                Notification.objects.create(
                    recipient=lead.assigned_hunter,
                    notification_type=Notification.NotificationType.PAYMENT_CLEARED,
                    title=f"Payment cleared on {lead.company_name}",
                    message=f"${payment.amount_received_usd:,.2f} cleared. Your commission ({comm_str}) has been added to your ledger.",
                    target_url=reverse("commissions:ledger"),
                )
                if lead.assigned_hunter.phone:
                    SMSService.send_sms(
                        to_phone=lead.assigned_hunter.phone,
                        body=f"FSLab Desk: Payment of ${payment.amount_received_usd:,.2f} cleared for {lead.company_name}. Commission earned: {comm_str}.",
                        recipient_user=lead.assigned_hunter,
                    )

        messages.success(
            request,
            f"Recorded ${payment.amount_received_usd:,.2f} payment for {lead.company_name}. Commission auto-calculated.",
        )
    else:
        for field, errs in form.errors.items():
            for err in errs:
                messages.error(request, f"{field}: {err}")

    return redirect(redirect_target[0], **redirect_target[1])


@admin_required
@require_POST
def update_payout_status_view(request, payout_id: int):
    payout = get_object_or_404(
        CommissionPayout.objects.select_related("hunter", "lead"), pk=payout_id
    )
    form = PayoutUpdateForm(request.POST, instance=payout)
    if form.is_valid():
        old_status = payout.payout_status
        updated = form.save(commit=False)
        if updated.payout_status == CommissionPayout.PayoutStatus.PAID and not updated.paid_at:
            updated.paid_at = timezone.now()
        elif updated.payout_status != CommissionPayout.PayoutStatus.PAID:
            updated.paid_at = None
        updated.save()

        log_audit_event(
            action=AuditLog.Action.PAYOUT_UPDATED,
            request=request,
            target_object=f"CommissionPayout:{updated.pk}",
            metadata={
                "old_status": old_status,
                "new_status": updated.payout_status,
                "reference": updated.payout_reference,
                "amount_usd": str(updated.commission_amount_usd),
            },
        )

        if updated.hunter and updated.payout_status == CommissionPayout.PayoutStatus.PAID and old_status != CommissionPayout.PayoutStatus.PAID:
            Notification.objects.create(
                recipient=updated.hunter,
                notification_type=Notification.NotificationType.PAYMENT_CLEARED,
                title=f"Commission paid: ${updated.commission_amount_usd:,.2f}",
                message=f"Your commission for {updated.lead.company_name} has been marked PAID (Ref: {updated.payout_reference or 'N/A'}).",
                target_url=reverse("commissions:ledger"),
            )

        messages.success(request, f"Commission payout #{updated.pk} updated to {updated.get_payout_status_display()}.")
    else:
        messages.error(request, "Invalid payout status update.")

    return redirect("commissions:ledger")
