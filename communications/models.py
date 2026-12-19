import os
import uuid
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.utils import timezone


def get_private_storage() -> FileSystemStorage:
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    return FileSystemStorage(location=str(root))


def chat_attachment_upload_to(instance, filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    return f"chat/thread_{instance.thread_id}/{uuid.uuid4().hex}{ext}"


def validate_chat_attachment(file_obj):
    if not file_obj:
        return
    ext = os.path.splitext(file_obj.name)[1].lower()
    allowed = getattr(
        settings,
        "ALLOWED_ATTACHMENT_EXTENSIONS",
        {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".csv", ".doc", ".docx", ".xls", ".xlsx", ".zip"},
    )
    if ext not in allowed:
        raise ValidationError(
            f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(allowed))}"
        )
    max_mb = getattr(settings, "MAX_UPLOAD_SIZE_MB", 10)
    if file_obj.size > max_mb * 1024 * 1024:
        raise ValidationError(f"Attachment exceeds maximum size of {max_mb} MB.")


class ChatThread(models.Model):
    class ThreadType(models.TextChoices):
        DIRECT = "DIRECT", "Direct (Admin ↔ Hunter)"
        LEAD = "LEAD", "Lead Discussion"

    thread_type = models.CharField(
        max_length=12,
        choices=ThreadType.choices,
        default=ThreadType.DIRECT,
        db_index=True,
    )
    lead = models.OneToOneField(
        "leads.Lead",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="chat_thread",
    )
    hunter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="hunter_threads",
        db_index=True,
    )
    admin_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="admin_threads",
    )
    subject = models.CharField(max_length=180, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["thread_type", "hunter"]),
            models.Index(fields=["thread_type", "updated_at"]),
        ]

    def can_user_access(self, user) -> bool:
        if not user or not user.is_authenticated:
            return False
        if user.is_admin_role:
            return True
        if self.thread_type == self.ThreadType.DIRECT:
            return self.hunter_id == user.id
        if self.thread_type == self.ThreadType.LEAD and self.lead_id:
            return self.lead.assigned_hunter_id == user.id
        return False

    @property
    def display_title(self) -> str:
        if self.thread_type == self.ThreadType.LEAD and self.lead:
            return f"{self.lead.company_name} ({self.lead.lead_code})"
        if self.subject:
            return self.subject
        if self.hunter:
            return f"Direct · {self.hunter.display_name}"
        return f"Thread #{self.pk}"

    def __str__(self) -> str:
        return self.display_title


class ChatMessage(models.Model):
    thread = models.ForeignKey(
        ChatThread,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="sent_messages",
    )
    body = models.TextField(blank=True, default="")
    attachment = models.FileField(
        storage=get_private_storage,
        upload_to=chat_attachment_upload_to,
        validators=[validate_chat_attachment],
        blank=True,
        null=True,
    )
    attachment_original_name = models.CharField(max_length=255, blank=True, default="")
    delivered_at = models.DateTimeField(null=True, blank=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True, db_index=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["thread", "is_read", "created_at"]),
            models.Index(fields=["thread", "delivered_at"]),
        ]

    def save(self, *args, **kwargs):
        now = timezone.now()
        if self.read_at and not self.is_read:
            self.is_read = True
        elif self.is_read and not self.read_at:
            self.read_at = now
        if self.read_at and not self.delivered_at:
            self.delivered_at = self.read_at
        super().save(*args, **kwargs)

    @property
    def delivery_status(self) -> str:
        if self.is_read or self.read_at:
            return "read"
        if self.delivered_at:
            return "delivered"
        return "sent"

    def __str__(self) -> str:
        return f"Msg #{self.pk} in Thread #{self.thread_id}"


class Notification(models.Model):
    class NotificationType(models.TextChoices):
        LEAD_ASSIGNED = "LEAD_ASSIGNED", "Lead Assigned"
        FOLLOWUP_OVERDUE = "FOLLOWUP_OVERDUE", "Follow-up Overdue"
        UNREAD_CHAT = "UNREAD_CHAT", "Unread Chat Message"
        PAYMENT_CLEARED = "PAYMENT_CLEARED", "Payment Cleared"
        SYSTEM = "SYSTEM", "System Notice"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        db_index=True,
    )
    notification_type = models.CharField(
        max_length=24,
        choices=NotificationType.choices,
        default=NotificationType.SYSTEM,
        db_index=True,
    )
    title = models.CharField(max_length=160)
    message = models.TextField(blank=True, default="")
    target_url = models.CharField(max_length=300, blank=True, default="")
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient", "is_read", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"[{self.notification_type}] {self.title}"


class SMSLog(models.Model):
    class Status(models.TextChoices):
        QUEUED = "QUEUED", "Queued"
        SENT = "SENT", "Sent"
        SKIPPED = "SKIPPED", "Skipped (SMS Disabled)"
        FAILED = "FAILED", "Failed"

    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sms_logs",
    )
    recipient_phone = models.CharField(max_length=40)
    provider = models.CharField(max_length=32, default="twilio")
    body = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True)
    provider_message_id = models.CharField(max_length=120, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"SMS to {self.recipient_phone} [{self.status}]"
