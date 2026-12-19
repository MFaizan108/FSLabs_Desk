from django.contrib import admin
from communications.models import ChatMessage, ChatThread, Notification, SMSLog


@admin.register(ChatThread)
class ChatThreadAdmin(admin.ModelAdmin):
    list_display = ("id", "thread_type", "hunter", "lead", "updated_at")
    list_filter = ("thread_type",)


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "thread", "sender", "is_read", "delivered_at", "read_at", "created_at")
    list_filter = ("is_read",)


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("recipient", "notification_type", "title", "is_read", "created_at")
    list_filter = ("notification_type", "is_read")


@admin.register(SMSLog)
class SMSLogAdmin(admin.ModelAdmin):
    list_display = ("recipient_phone", "provider", "status", "created_at")
    list_filter = ("provider", "status")
