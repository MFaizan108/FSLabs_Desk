from django.db.models import Q

from accounts.models import SystemSettings
from communications.models import ChatMessage, ChatThread, Notification


def fslab_global_context(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {
            "unread_chat_count": 0,
            "unread_notifications_count": 0,
            "contact_masking_active": False,
            "fslab_settings": None,
        }

    fslab_settings = SystemSettings.get_solo()
    unread_notifications_count = Notification.objects.filter(
        recipient=user, is_read=False
    ).count()

    if user.is_admin_role:
        unread_chat_count = (
            ChatMessage.objects.filter(is_read=False)
            .exclude(sender=user)
            .count()
        )
    else:
        accessible_thread_filter = Q(
            thread__thread_type=ChatThread.ThreadType.DIRECT,
            thread__hunter=user,
        ) | Q(
            thread__thread_type=ChatThread.ThreadType.LEAD,
            thread__lead__assigned_hunter=user,
        )
        unread_chat_count = (
            ChatMessage.objects.filter(accessible_thread_filter, is_read=False)
            .exclude(sender=user)
            .count()
        )

    return {
        "unread_chat_count": unread_chat_count,
        "unread_notifications_count": unread_notifications_count,
        "contact_masking_active": bool(
            fslab_settings.mask_hunter_contacts and user.is_hunter_role
        ),
        "fslab_settings": fslab_settings,
    }
