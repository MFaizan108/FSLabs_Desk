import os
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Max, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import active_staff_required, admin_required
from accounts.models import User
from audit.models import AuditLog
from audit.utils import log_audit_event
from communications.models import (
    ChatMessage,
    ChatThread,
    Notification,
    validate_chat_attachment,
)


def _get_accessible_threads_qs(user):
    qs = ChatThread.objects.select_related("lead", "hunter", "admin_user")
    if user.is_hunter_role:
        qs = qs.filter(
            Q(thread_type=ChatThread.ThreadType.DIRECT, hunter=user)
            | Q(thread_type=ChatThread.ThreadType.LEAD, lead__assigned_hunter=user)
        )
    return qs.annotate(
        unread_count=Count(
            "messages",
            filter=Q(messages__is_read=False) & ~Q(messages__sender=user),
            distinct=True,
        ),
        last_message_at=Max("messages__created_at"),
    ).order_by("-updated_at")


def _get_thread_or_403(request, thread_id: int) -> ChatThread:
    thread = get_object_or_404(
        ChatThread.objects.select_related("lead", "hunter", "admin_user"),
        pk=thread_id,
    )
    if not thread.can_user_access(request.user):
        log_audit_event(
            action=AuditLog.Action.ACCESS_DENIED,
            request=request,
            target_object=f"ChatThread:{thread.pk}",
            metadata={"reason": "idor_chat_thread_blocked"},
        )
        raise PermissionDenied("You do not have permission to access this conversation.")
    return thread


def mark_user_messages_delivered(user: User) -> int:
    """Mark all undelivered incoming messages in threads accessible to user as delivered."""
    now = timezone.now()
    qs = ChatMessage.objects.filter(delivered_at__isnull=True).exclude(sender=user)
    if user.is_hunter_role:
        qs = qs.filter(
            Q(thread__thread_type=ChatThread.ThreadType.DIRECT, thread__hunter=user)
            | Q(thread__thread_type=ChatThread.ThreadType.LEAD, thread__lead__assigned_hunter=user)
        )
    return qs.update(delivered_at=now)


def mark_thread_messages_read(thread: ChatThread, reader: User) -> int:
    """Mark incoming messages in thread as delivered + read, keeping is_read synced."""
    now = timezone.now()
    incoming = thread.messages.exclude(sender=reader)
    incoming.filter(delivered_at__isnull=True).update(delivered_at=now)
    return incoming.filter(Q(is_read=False) | Q(read_at__isnull=True)).update(
        is_read=True,
        read_at=now,
    )


def serialize_presence(target_user: User | None) -> dict | None:
    if not target_user:
        return None
    return {
        "is_online": target_user.is_online,
        "label": target_user.last_seen_display,
        "last_seen_iso": target_user.last_seen_at.isoformat() if target_user.last_seen_at else None,
    }


def _resolve_active_admin(preferred_admin: User | None = None) -> User | None:
    """Return the most recently active Admin user (for hunter-facing presence only)."""
    most_recent = (
        User.objects.filter(role=User.Role.ADMIN, is_active=True)
        .order_by("-last_seen_at", "pk")
        .first()
    )
    if most_recent and most_recent.last_seen_at:
        return most_recent
    if preferred_admin and preferred_admin.is_admin_role and preferred_admin.is_active:
        return preferred_admin
    return most_recent


def get_counterparty_presence(
    viewer: User,
    thread: ChatThread | None,
    active_admin: User | None = None,
) -> dict | None:
    """
    Return presence info for a thread's counterparty with strict privacy isolation:
    - Admins may view the thread's hunter presence.
    - Hunters may ONLY ever view Admin's online/last-seen status, never other hunters.
    """
    if not viewer or not viewer.is_authenticated or not thread:
        return None
    if viewer.is_admin_role:
        target = None
        if thread.thread_type == ChatThread.ThreadType.DIRECT:
            target = thread.hunter
        elif thread.thread_type == ChatThread.ThreadType.LEAD and thread.lead:
            candidate = thread.lead.assigned_hunter
            if candidate and candidate.pk != viewer.pk:
                target = candidate
        return serialize_presence(target)

    # Hunter: strictly restricted to Admin presence only
    admin_target = active_admin or _resolve_active_admin(thread.admin_user)
    return serialize_presence(admin_target)


def _serialize_message(msg: ChatMessage, current_user) -> dict:
    attachment_url = None
    if msg.attachment:
        attachment_url = reverse("communications:attachment_download", kwargs={"message_id": msg.pk})
    return {
        "id": msg.pk,
        "sender_id": msg.sender_id,
        "sender_name": msg.sender.display_name if msg.sender else "System",
        "sender_initials": msg.sender.initials if msg.sender else "SY",
        "sender_role": msg.sender.role if msg.sender else "SYSTEM",
        "is_own": msg.sender_id == current_user.id,
        "body": msg.body,
        "attachment_url": attachment_url,
        "attachment_name": msg.attachment_original_name or (os.path.basename(msg.attachment.name) if msg.attachment else ""),
        "created_at": msg.created_at.strftime("%b %d, %H:%M"),
        "created_at_iso": msg.created_at.isoformat(),
        "is_read": bool(msg.is_read),
        "delivery_status": msg.delivery_status,
        "delivered_at": msg.delivered_at.strftime("%b %d, %H:%M") if msg.delivered_at else None,
        "delivered_at_iso": msg.delivered_at.isoformat() if msg.delivered_at else None,
        "read_at": msg.read_at.strftime("%b %d, %H:%M") if msg.read_at else None,
        "read_at_iso": msg.read_at.isoformat() if msg.read_at else None,
    }


def _serialize_outgoing_receipts(thread: ChatThread, current_user) -> dict:
    """Return compact delivery/read receipt map for recent outgoing messages sent by current_user."""
    recent_own = (
        thread.messages.filter(sender=current_user)
        .order_by("-pk")
        .only("id", "is_read", "delivered_at", "read_at")[:100]
    )
    receipts = {}
    for m in recent_own:
        receipts[str(m.pk)] = {
            "status": m.delivery_status,
            "delivered_at": m.delivered_at.strftime("%b %d, %H:%M") if m.delivered_at else None,
            "read_at": m.read_at.strftime("%b %d, %H:%M") if m.read_at else None,
        }
    return receipts


@active_staff_required
def chat_inbox_view(request):
    user = request.user

    # Ensure every hunter always has a Direct thread with Admin ready to use
    if user.is_hunter_role:
        admin_user = User.objects.filter(role=User.Role.ADMIN, is_active=True).first()
        ChatThread.objects.get_or_create(
            thread_type=ChatThread.ThreadType.DIRECT,
            hunter=user,
            defaults={
                "admin_user": admin_user,
                "subject": f"Direct · {user.display_name}",
            },
        )

    # Opening chat inbox marks all incoming messages across user's accessible threads as delivered
    mark_user_messages_delivered(user)

    threads = list(_get_accessible_threads_qs(user))
    direct_threads = [t for t in threads if t.thread_type == ChatThread.ThreadType.DIRECT]
    lead_threads = [t for t in threads if t.thread_type == ChatThread.ThreadType.LEAD]

    selected_thread = None
    thread_id_param = request.GET.get("thread")
    if thread_id_param and thread_id_param.isdigit():
        selected_thread = _get_thread_or_403(request, int(thread_id_param))
    elif threads:
        selected_thread = threads[0]

    thread_messages = []
    if selected_thread:
        mark_thread_messages_read(selected_thread, user)
        thread_messages = list(selected_thread.messages.select_related("sender").all())
        for t in threads:
            if t.pk == selected_thread.pk:
                t.unread_count = 0

    active_admin = _resolve_active_admin() if user.is_hunter_role else None
    for t in direct_threads:
        t.presence = get_counterparty_presence(user, t, active_admin=active_admin)

    selected_thread_presence = get_counterparty_presence(
        user, selected_thread, active_admin=active_admin
    )

    available_hunters = None
    if user.is_admin_role:
        available_hunters = User.objects.filter(
            role=User.Role.HUNTER, is_active=True
        ).order_by("first_name", "username")

    context = {
        "direct_threads": direct_threads,
        "lead_threads": lead_threads,
        "selected_thread": selected_thread,
        "selected_thread_presence": selected_thread_presence,
        "thread_messages": thread_messages,
        "available_hunters": available_hunters,
        "active_nav": "chat",
    }
    return render(request, "communications/inbox.html", context)


@admin_required
@require_POST
def start_direct_thread_view(request):
    hunter_id = request.POST.get("hunter_id")
    hunter = get_object_or_404(User, pk=hunter_id, role=User.Role.HUNTER)
    thread, _ = ChatThread.objects.get_or_create(
        thread_type=ChatThread.ThreadType.DIRECT,
        hunter=hunter,
        defaults={
            "admin_user": request.user,
            "subject": f"Direct · {hunter.display_name}",
        },
    )
    return redirect(f"{reverse('communications:inbox')}?thread={thread.pk}")


@active_staff_required
@require_GET
def thread_messages_api(request, thread_id: int):
    request.user.touch_last_seen()
    thread = _get_thread_or_403(request, thread_id)
    after_id = request.GET.get("after_id", "0")
    after_pk = int(after_id) if after_id.isdigit() else 0

    # Mark incoming messages in this active thread as delivered + read
    mark_thread_messages_read(thread, request.user)

    qs = thread.messages.select_related("sender").filter(pk__gt=after_pk)
    msgs = list(qs)

    return JsonResponse(
        {
            "thread_id": thread.pk,
            "messages": [_serialize_message(m, request.user) for m in msgs],
            "receipts": _serialize_outgoing_receipts(thread, request.user),
            "counterparty_presence": get_counterparty_presence(request.user, thread),
        }
    )


@active_staff_required
@require_POST
def send_message_api(request, thread_id: int):
    thread = _get_thread_or_403(request, thread_id)
    body = (request.POST.get("body") or "").strip()
    upload = request.FILES.get("attachment")

    if not body and not upload:
        return JsonResponse({"error": "Message body or attachment is required."}, status=400)

    if upload:
        try:
            validate_chat_attachment(upload)
        except ValidationError as exc:
            return JsonResponse({"error": exc.messages[0]}, status=400)

    msg = ChatMessage.objects.create(
        thread=thread,
        sender=request.user,
        body=body,
        attachment=upload if upload else None,
        attachment_original_name=upload.name[:250] if upload else "",
        is_read=False,
    )
    ChatThread.objects.filter(pk=thread.pk).update(updated_at=timezone.now())

    # Dispatch in-app notification to counterparty
    if request.user.is_admin_role:
        recipient = None
        if thread.thread_type == ChatThread.ThreadType.DIRECT:
            recipient = thread.hunter
        elif thread.thread_type == ChatThread.ThreadType.LEAD and thread.lead:
            recipient = thread.lead.assigned_hunter
        if recipient and recipient.pk != request.user.pk:
            Notification.objects.create(
                recipient=recipient,
                notification_type=Notification.NotificationType.UNREAD_CHAT,
                title=f"New message from {request.user.display_name}",
                message=(body[:140] if body else f"Sent attachment: {msg.attachment_original_name}"),
                target_url=f"{reverse('communications:inbox')}?thread={thread.pk}",
            )
    else:
        admins = User.objects.filter(role=User.Role.ADMIN, is_active=True)
        for admin in admins:
            Notification.objects.create(
                recipient=admin,
                notification_type=Notification.NotificationType.UNREAD_CHAT,
                title=f"Message from {request.user.display_name} ({thread.display_title})",
                message=(body[:140] if body else f"Sent attachment: {msg.attachment_original_name}"),
                target_url=f"{reverse('communications:inbox')}?thread={thread.pk}",
            )

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "message": _serialize_message(msg, request.user)}, status=201)

    next_url = request.POST.get("next")
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(f"{reverse('communications:inbox')}?thread={thread.pk}")


@active_staff_required
@require_GET
def attachment_download_view(request, message_id: int):
    msg = get_object_or_404(
        ChatMessage.objects.select_related("thread", "thread__lead", "thread__hunter"),
        pk=message_id,
    )
    if not msg.thread.can_user_access(request.user):
        log_audit_event(
            action=AuditLog.Action.ACCESS_DENIED,
            request=request,
            target_object=f"ChatAttachment:{msg.pk}",
            metadata={"reason": "idor_attachment_download_blocked"},
        )
        raise PermissionDenied("You do not have permission to download this attachment.")

    if not msg.attachment:
        raise Http404("Attachment not found.")

    try:
        file_handle = msg.attachment.open("rb")
    except FileNotFoundError as exc:
        raise Http404("Attachment file is missing from storage.") from exc

    download_name = msg.attachment_original_name or os.path.basename(msg.attachment.name)
    response = FileResponse(file_handle, as_attachment=True, filename=download_name)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@active_staff_required
def notifications_list_view(request):
    notifications = Notification.objects.filter(recipient=request.user)[:60]
    return render(
        request,
        "communications/notifications.html",
        {"notifications": notifications, "active_nav": "notifications"},
    )


@active_staff_required
@require_POST
def notifications_mark_all_read_view(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    messages.success(request, "All notifications marked as read.")
    return redirect("communications:notifications")


@active_staff_required
@require_GET
def unread_counts_api(request):
    user = request.user
    user.touch_last_seen()
    mark_user_messages_delivered(user)

    unread_notifs = Notification.objects.filter(recipient=user, is_read=False).count()
    thread_presence = {}

    if user.is_admin_role:
        unread_chat = ChatMessage.objects.filter(is_read=False).exclude(sender=user).count()
        direct_threads = ChatThread.objects.filter(
            thread_type=ChatThread.ThreadType.DIRECT,
            hunter__isnull=False,
        ).select_related("hunter")
        for t in direct_threads:
            thread_presence[str(t.pk)] = serialize_presence(t.hunter)
    else:
        unread_chat = (
            ChatMessage.objects.filter(
                Q(thread__thread_type=ChatThread.ThreadType.DIRECT, thread__hunter=user)
                | Q(thread__thread_type=ChatThread.ThreadType.LEAD, thread__lead__assigned_hunter=user),
                is_read=False,
            )
            .exclude(sender=user)
            .count()
        )
        # Strict privacy: Hunter only receives Admin's online status for their own direct thread(s)
        admin_presence = serialize_presence(_resolve_active_admin())
        if admin_presence:
            own_direct_ids = ChatThread.objects.filter(
                thread_type=ChatThread.ThreadType.DIRECT,
                hunter=user,
            ).values_list("pk", flat=True)
            for tid in own_direct_ids:
                thread_presence[str(tid)] = admin_presence

    return JsonResponse(
        {
            "unread_chat": unread_chat,
            "unread_notifications": unread_notifs,
            "thread_presence": thread_presence,
        }
    )
