import secrets
import string
from decimal import Decimal
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.backends import resolve_user_by_identifier
from accounts.decorators import admin_required
from accounts.forms import (
    AddHunterForm,
    EditHunterForm,
    ForcedPasswordChangeForm,
    LoginForm,
    SystemSettingsForm,
)
from accounts.models import SystemSettings, User
from audit.models import AuditLog
from audit.utils import (
    check_login_lockout,
    clear_login_lockout_for_user,
    get_user_lockout_status,
    log_audit_event,
)
from commissions.models import CommissionPayout
from communications.models import ChatThread, Notification, SMSLog
from communications.services.sms import SMSService
from leads.models import Lead, LeadActivity


def _generate_temporary_password(length: int = 14) -> str:
    # Exclude visually ambiguous characters (0, O, o, 1, l, I) to avoid transcription errors.
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    symbols = "!@#$%&*"
    alphabet = upper + lower + digits + symbols
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(length))
        if (
            any(c in lower for c in pwd)
            and any(c in upper for c in pwd)
            and any(c in digits for c in pwd)
            and any(c in symbols for c in pwd)
        ):
            return pwd


def login_view(request):
    if request.user.is_authenticated:
        return redirect("leads:dashboard")

    form = LoginForm(request.POST or None)
    lockout_error = None

    if request.method == "POST" and form.is_valid():
        raw_identifier = form.cleaned_data["username"].strip()
        password = form.cleaned_data["password"]

        matched_user = resolve_user_by_identifier(raw_identifier)
        lockout_identifiers = [raw_identifier]
        if matched_user is not None:
            lockout_identifiers.append(matched_user.username)
            if matched_user.email:
                lockout_identifiers.append(matched_user.email)

        is_locked, remaining_mins = check_login_lockout(request, lockout_identifiers)
        if is_locked:
            lockout_error = (
                f"Too many failed login attempts. Access temporarily locked for ~{remaining_mins} minute(s)."
            )
            log_audit_event(
                action=AuditLog.Action.FAILED_LOGIN,
                request=request,
                user=matched_user,
                target_object=matched_user.username if matched_user else raw_identifier,
                metadata={
                    "username": (matched_user.username if matched_user else raw_identifier).lower(),
                    "raw_identifier": raw_identifier.lower(),
                    "reason": "lockout_active",
                },
            )
            return render(
                request,
                "accounts/login.html",
                {"form": form, "lockout_error": lockout_error},
                status=429,
            )

        login_username = matched_user.username if matched_user is not None else raw_identifier
        user = authenticate(request, username=login_username, password=password)

        # Tolerate accidental leading/trailing whitespace when pasting one-time temporary passwords
        if (
            user is None
            and matched_user is not None
            and matched_user.must_change_password
            and password != password.strip()
        ):
            user = authenticate(request, username=login_username, password=password.strip())

        if user is None:
            # Distinguish deactivated accounts (ModelBackend returns None when is_active=False)
            if (
                matched_user is not None
                and (
                    matched_user.check_password(password)
                    or (matched_user.must_change_password and matched_user.check_password(password.strip()))
                )
                and (not matched_user.is_active or (matched_user.is_hunter_role and not matched_user.is_active_hunter))
            ):
                log_audit_event(
                    action=AuditLog.Action.FAILED_LOGIN,
                    request=request,
                    user=matched_user,
                    target_object=matched_user.username,
                    metadata={"username": matched_user.username.lower(), "reason": "account_deactivated"},
                )
                messages.error(request, "This account has been deactivated. Contact FaizanSoft Labs Admin.")
            else:
                log_audit_event(
                    action=AuditLog.Action.FAILED_LOGIN,
                    request=request,
                    user=matched_user,
                    target_object=raw_identifier,
                    metadata={
                        "username": (matched_user.username if matched_user else raw_identifier).lower(),
                        "raw_identifier": raw_identifier.lower(),
                        "reason": "invalid_credentials",
                    },
                )
                messages.error(request, "Invalid credentials. Please verify your username/email and password.")
        elif not user.is_active or (user.is_hunter_role and not user.is_active_hunter):
            log_audit_event(
                action=AuditLog.Action.FAILED_LOGIN,
                request=request,
                user=user,
                target_object=user.username,
                metadata={"username": user.username.lower(), "reason": "account_deactivated"},
            )
            messages.error(request, "This account has been deactivated. Contact FaizanSoft Labs Admin.")
        else:
            login(request, user)
            request.session["_fslab_last_activity_ts"] = int(timezone.now().timestamp())
            log_audit_event(
                action=AuditLog.Action.LOGIN,
                request=request,
                user=user,
                target_object=user.username,
                metadata={"role": user.role},
            )
            if user.must_change_password:
                return redirect("accounts:force_password_change")
            next_url = request.GET.get("next") or request.POST.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect("leads:dashboard")

    return render(
        request,
        "accounts/login.html",
        {"form": form, "lockout_error": lockout_error},
    )


@login_required
@require_POST
def logout_view(request):
    user = request.user
    log_audit_event(
        action=AuditLog.Action.LOGOUT,
        request=request,
        user=user,
        target_object=user.username,
    )
    logout(request)
    messages.info(request, "You have been securely signed out.")
    return redirect("accounts:login")


@login_required
def force_password_change_view(request):
    form = ForcedPasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.must_change_password = False
        user.save()
        update_session_auth_hash(request, user)
        log_audit_event(
            action=AuditLog.Action.PASSWORD_CHANGED,
            request=request,
            user=user,
            target_object=user.username,
        )
        messages.success(request, "Password updated successfully. Welcome to FSLab Desk.")
        return redirect("leads:dashboard")
    return render(
        request,
        "accounts/forced_password_change.html",
        {"form": form},
    )


@admin_required
def hunters_list_view(request):
    hunters_qs = (
        User.objects.filter(role=User.Role.HUNTER)
        .annotate(
            total_leads=Count("assigned_leads", filter=Q(assigned_leads__is_archived=False), distinct=True),
            active_leads=Count(
                "assigned_leads",
                filter=Q(assigned_leads__is_archived=False)
                & ~Q(assigned_leads__status__in=[Lead.Status.WON, Lead.Status.LOST]),
                distinct=True,
            ),
            won_leads=Count(
                "assigned_leads",
                filter=Q(assigned_leads__is_archived=False, assigned_leads__status=Lead.Status.WON),
                distinct=True,
            ),
            won_value_usd=Coalesce(
                Sum(
                    Coalesce("assigned_leads__final_value_usd", "assigned_leads__estimated_value_usd"),
                    filter=Q(assigned_leads__is_archived=False, assigned_leads__status=Lead.Status.WON),
                ),
                Value(Decimal("0.00")),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            ),
            unpaid_commission_usd=Coalesce(
                Sum(
                    "commission_payouts__commission_amount_usd",
                    filter=Q(commission_payouts__payout_status=CommissionPayout.PayoutStatus.UNPAID),
                ),
                Value(Decimal("0.00")),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            ),
            paid_commission_usd=Coalesce(
                Sum(
                    "commission_payouts__commission_amount_usd",
                    filter=Q(commission_payouts__payout_status=CommissionPayout.PayoutStatus.PAID),
                ),
                Value(Decimal("0.00")),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            ),
        )
        .order_by("-is_active_hunter", "-won_value_usd", "first_name")
    )

    hunters = list(hunters_qs)
    for hunter in hunters:
        is_locked, remaining_mins, failed_count = get_user_lockout_status(hunter)
        hunter.is_locked_out = is_locked
        hunter.lockout_remaining_mins = remaining_mins
        hunter.recent_failed_logins = failed_count

    reassignment_targets = User.objects.filter(
        Q(role=User.Role.ADMIN) | Q(role=User.Role.HUNTER, is_active_hunter=True, is_active=True)
    ).order_by("role", "first_name", "username")

    created_hunter_creds = request.session.pop("newly_created_hunter_creds", None)
    add_form = AddHunterForm()

    context = {
        "hunters": hunters,
        "reassignment_targets": reassignment_targets,
        "add_form": add_form,
        "created_hunter_creds": created_hunter_creds,
        "active_nav": "hunters",
    }
    return render(request, "accounts/hunters_list.html", context)


@admin_required
@require_POST
def hunter_create_view(request):
    form = AddHunterForm(request.POST)
    if form.is_valid():
        temp_password = _generate_temporary_password()
        with transaction.atomic():
            hunter = form.save(commit=False)
            hunter.role = User.Role.HUNTER
            hunter.is_active = True
            hunter.is_active_hunter = True
            hunter.must_change_password = True
            hunter.set_password(temp_password)
            hunter.save()

            # Clear any stale lockout attempts for this username/email (e.g. recreated account)
            clear_login_lockout_for_user(hunter)

            ChatThread.objects.get_or_create(
                thread_type=ChatThread.ThreadType.DIRECT,
                hunter=hunter,
                defaults={
                    "admin_user": request.user,
                    "subject": f"Direct · {hunter.display_name}",
                },
            )

            log_audit_event(
                action=AuditLog.Action.HUNTER_ADDED,
                request=request,
                target_object=f"User:{hunter.username}",
                metadata={
                    "hunter_id": hunter.pk,
                    "email": hunter.email,
                    "commission_rate": str(hunter.commission_rate),
                },
            )

            if hunter.phone:
                SMSService.send_sms(
                    to_phone=hunter.phone,
                    body=(
                        f"Welcome to FSLab Desk, {hunter.display_name}! "
                        f"Username: {hunter.username}. Check with Admin for your temporary password."
                    ),
                    recipient_user=hunter,
                )

        request.session["newly_created_hunter_creds"] = {
            "heading": f"One-Time Credentials Generated for {hunter.display_name}",
            "name": hunter.display_name,
            "username": hunter.username,
            "email": hunter.email,
            "temp_password": temp_password,
            "commission_rate": str(hunter.commission_rate),
            "login_url": request.build_absolute_uri("/accounts/login/"),
        }
        messages.success(
            request,
            f"Hunter '{hunter.display_name}' created. Temporary password generated (forced reset on first login).",
        )
    else:
        for field, errs in form.errors.items():
            for err in errs:
                messages.error(request, f"{field}: {err}")
    return redirect("accounts:hunters_list")


@admin_required
@require_POST
def hunter_update_view(request, hunter_id: int):
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    form = EditHunterForm(request.POST, instance=hunter)
    if form.is_valid():
        old_rate = str(hunter.commission_rate)
        updated = form.save()
        log_audit_event(
            action=AuditLog.Action.HUNTER_UPDATED,
            request=request,
            target_object=f"User:{updated.username}",
            metadata={
                "hunter_id": updated.pk,
                "old_commission_rate": old_rate,
                "new_commission_rate": str(updated.commission_rate),
            },
        )
        messages.success(request, f"Updated profile for {updated.display_name}.")
    else:
        for field, errs in form.errors.items():
            for err in errs:
                messages.error(request, f"{field}: {err}")
    return redirect("accounts:hunters_list")


@admin_required
@require_POST
def hunter_deactivate_view(request, hunter_id: int):
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    reassign_to_id = request.POST.get("reassign_to")
    reassigned_count = 0

    with transaction.atomic():
        hunter.is_active_hunter = False
        hunter.is_active = False
        hunter.save(update_fields=["is_active_hunter", "is_active"])

        if reassign_to_id:
            target_user = User.objects.filter(pk=reassign_to_id, is_active=True).exclude(pk=hunter.pk).first()
            if target_user:
                active_leads = list(
                    Lead.objects.filter(assigned_hunter=hunter, is_archived=False).exclude(
                        status__in=[Lead.Status.WON, Lead.Status.LOST]
                    )
                )
                for lead in active_leads:
                    lead.assigned_hunter = target_user
                    lead.save(update_fields=["assigned_hunter", "updated_at"])
                    LeadActivity.objects.create(
                        lead=lead,
                        actor=request.user,
                        action_type=LeadActivity.ActionType.REASSIGNED,
                        old_value=hunter.display_name,
                        new_value=target_user.display_name,
                    )
                reassigned_count = len(active_leads)
                if reassigned_count > 0:
                    Notification.objects.create(
                        recipient=target_user,
                        notification_type=Notification.NotificationType.LEAD_ASSIGNED,
                        title=f"{reassigned_count} lead(s) reassigned to you",
                        message=f"Admin reassigned {reassigned_count} active lead(s) from deactivated hunter {hunter.display_name}.",
                        target_url="/leads/",
                    )

        log_audit_event(
            action=AuditLog.Action.HUNTER_REMOVED,
            request=request,
            target_object=f"User:{hunter.username}",
            metadata={
                "hunter_id": hunter.pk,
                "reassigned_leads": reassigned_count,
                "reassign_to_id": reassign_to_id or None,
            },
        )

    msg = f"Hunter '{hunter.display_name}' deactivated and login access revoked immediately."
    if reassigned_count:
        msg += f" {reassigned_count} active lead(s) reassigned."
    messages.warning(request, msg)
    return redirect("accounts:hunters_list")


@admin_required
@require_POST
def hunter_reactivate_view(request, hunter_id: int):
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    hunter.is_active_hunter = True
    hunter.is_active = True
    hunter.save(update_fields=["is_active_hunter", "is_active"])
    clear_login_lockout_for_user(hunter)
    log_audit_event(
        action=AuditLog.Action.HUNTER_REACTIVATED,
        request=request,
        target_object=f"User:{hunter.username}",
        metadata={"hunter_id": hunter.pk},
    )
    messages.success(request, f"Hunter '{hunter.display_name}' reactivated.")
    return redirect("accounts:hunters_list")


@admin_required
@require_POST
def hunter_unlock_view(request, hunter_id: int):
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    cleared_count = clear_login_lockout_for_user(hunter)
    log_audit_event(
        action=AuditLog.Action.HUNTER_UPDATED,
        request=request,
        target_object=f"User:{hunter.username}",
        metadata={
            "event": "login_lockout_cleared",
            "hunter_id": hunter.pk,
            "cleared_entries": cleared_count,
        },
    )
    if cleared_count:
        messages.success(
            request,
            f"Cleared {cleared_count} recent failed login attempt(s) for '{hunter.display_name}' (@{hunter.username}). They can log in immediately.",
        )
    else:
        messages.info(request, f"No active failed login lockouts found for '{hunter.display_name}'.")
    return redirect("accounts:hunters_list")


@admin_required
@require_POST
def hunter_reset_password_view(request, hunter_id: int):
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    temp_password = _generate_temporary_password()
    with transaction.atomic():
        hunter.set_password(temp_password)
        hunter.must_change_password = True
        hunter.save(update_fields=["password", "must_change_password"])
        cleared_count = clear_login_lockout_for_user(hunter)
        log_audit_event(
            action=AuditLog.Action.PASSWORD_CHANGED,
            request=request,
            target_object=f"User:{hunter.username}",
            metadata={
                "event": "admin_temp_password_reset",
                "hunter_id": hunter.pk,
                "cleared_lockouts": cleared_count,
            },
        )

    request.session["newly_created_hunter_creds"] = {
        "heading": f"New Temporary Password Generated for {hunter.display_name}",
        "name": hunter.display_name,
        "username": hunter.username,
        "email": hunter.email,
        "temp_password": temp_password,
        "commission_rate": str(hunter.commission_rate),
        "login_url": request.build_absolute_uri("/accounts/login/"),
    }
    messages.success(
        request,
        f"Temporary password reset for '{hunter.display_name}' and any active login lockouts cleared.",
    )
    return redirect("accounts:hunters_list")


@admin_required
@require_POST
def hunter_reassign_leads_view(request, hunter_id: int):
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    target_id = request.POST.get("target_user_id")
    target_user = get_object_or_404(User, pk=target_id, is_active=True)
    if target_user.pk == hunter.pk:
        messages.error(request, "Cannot reassign leads to the same hunter.")
        return redirect("accounts:hunters_list")

    scope = request.POST.get("scope", "active")
    qs = Lead.objects.filter(assigned_hunter=hunter, is_archived=False)
    if scope == "active":
        qs = qs.exclude(status__in=[Lead.Status.WON, Lead.Status.LOST])

    with transaction.atomic():
        leads_to_move = list(qs)
        for lead in leads_to_move:
            lead.assigned_hunter = target_user
            lead.save(update_fields=["assigned_hunter", "updated_at"])
            LeadActivity.objects.create(
                lead=lead,
                actor=request.user,
                action_type=LeadActivity.ActionType.REASSIGNED,
                old_value=hunter.display_name,
                new_value=target_user.display_name,
            )

        if leads_to_move:
            Notification.objects.create(
                recipient=target_user,
                notification_type=Notification.NotificationType.LEAD_ASSIGNED,
                title=f"{len(leads_to_move)} lead(s) assigned to you",
                message=f"Admin reassigned {len(leads_to_move)} lead(s) from {hunter.display_name}.",
                target_url="/leads/",
            )

        log_audit_event(
            action=AuditLog.Action.LEADS_REASSIGNED,
            request=request,
            target_object=f"User:{hunter.username} -> User:{target_user.username}",
            metadata={"count": len(leads_to_move), "scope": scope},
        )

    messages.success(
        request,
        f"Reassigned {len(leads_to_move)} lead(s) from {hunter.display_name} to {target_user.display_name}.",
    )
    return redirect("accounts:hunters_list")


@admin_required
@require_POST
def hunter_delete_view(request, hunter_id: int):
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    confirm_text = (request.POST.get("confirm_username") or "").strip()
    reassign_to_id = request.POST.get("reassign_to")

    if confirm_text != hunter.username:
        messages.error(
            request,
            f"Hard-delete cancelled. Type exact username '{hunter.username}' to confirm permanent deletion.",
        )
        return redirect("accounts:hunters_list")

    target_user = request.user
    if reassign_to_id:
        candidate = User.objects.filter(pk=reassign_to_id, is_active=True).exclude(pk=hunter.pk).first()
        if candidate:
            target_user = candidate

    with transaction.atomic():
        remaining_leads = list(Lead.objects.filter(assigned_hunter=hunter))
        for lead in remaining_leads:
            lead.assigned_hunter = target_user
            lead.save(update_fields=["assigned_hunter", "updated_at"])
            LeadActivity.objects.create(
                lead=lead,
                actor=request.user,
                action_type=LeadActivity.ActionType.REASSIGNED,
                old_value=f"{hunter.display_name} (deleted)",
                new_value=target_user.display_name,
            )

        deleted_username = hunter.username
        deleted_name = hunter.display_name
        deleted_id = hunter.pk
        hunter.delete()

        log_audit_event(
            action=AuditLog.Action.HUNTER_DELETED,
            request=request,
            target_object=f"User:{deleted_username}",
            metadata={
                "deleted_hunter_id": deleted_id,
                "reassigned_leads_count": len(remaining_leads),
                "reassigned_to": target_user.username,
            },
        )

    messages.warning(
        request,
        f"Hunter '{deleted_name}' permanently deleted. {len(remaining_leads)} lead(s) transferred to {target_user.display_name}; historical commission & payment records preserved.",
    )
    return redirect("accounts:hunters_list")


@admin_required
def system_settings_view(request):
    solo = SystemSettings.get_solo()
    form = SystemSettingsForm(request.POST or None, instance=solo)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.updated_by = request.user
        obj.save()
        log_audit_event(
            action=AuditLog.Action.SETTINGS_UPDATED,
            request=request,
            target_object="SystemSettings",
            metadata={
                "mask_hunter_contacts": obj.mask_hunter_contacts,
                "default_hunter_commission_rate": str(obj.default_hunter_commission_rate),
                "sms_alerts_enabled": obj.sms_alerts_enabled,
            },
        )
        messages.success(request, "System security & CRM settings updated.")
        return redirect("accounts:system_settings")

    recent_sms_logs = SMSLog.objects.select_related("recipient_user")[:25]
    context = {
        "form": form,
        "solo": solo,
        "env_sms_enabled": getattr(settings, "SMS_ENABLED", False),
        "env_sms_provider": getattr(settings, "SMS_PROVIDER", "twilio"),
        "recent_sms_logs": recent_sms_logs,
        "active_nav": "settings",
    }
    return render(request, "accounts/settings.html", context)
