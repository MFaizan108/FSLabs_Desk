from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    class Action(models.TextChoices):
        LOGIN = "LOGIN", "Login"
        LOGOUT = "LOGOUT", "Logout"
        FAILED_LOGIN = "FAILED_LOGIN", "Failed Login"
        PASSWORD_CHANGED = "PASSWORD_CHANGED", "Password Changed"
        LEAD_VIEW = "LEAD_VIEW", "Lead Viewed"
        LEAD_CREATE = "LEAD_CREATE", "Lead Created"
        LEAD_UPDATE = "LEAD_UPDATE", "Lead Updated"
        LEAD_DELETE = "LEAD_DELETE", "Lead Deleted"
        HUNTER_ADDED = "HUNTER_ADDED", "Hunter Added"
        HUNTER_UPDATED = "HUNTER_UPDATED", "Hunter Updated"
        HUNTER_REMOVED = "HUNTER_REMOVED", "Hunter Deactivated"
        HUNTER_REACTIVATED = "HUNTER_REACTIVATED", "Hunter Reactivated"
        HUNTER_DELETED = "HUNTER_DELETED", "Hunter Hard-Deleted"
        LEADS_REASSIGNED = "LEADS_REASSIGNED", "Leads Reassigned"
        PAYMENT_RECORDED = "PAYMENT_RECORDED", "Payment Recorded"
        PAYOUT_UPDATED = "PAYOUT_UPDATED", "Payout Updated"
        EXPORT_ATTEMPT = "EXPORT_ATTEMPT", "Export Attempt"
        ACCESS_DENIED = "ACCESS_DENIED", "Access Denied (IDOR/RBAC)"
        SETTINGS_UPDATED = "SETTINGS_UPDATED", "Settings Updated"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=32, choices=Action.choices, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True, db_index=True)
    user_agent = models.CharField(max_length=512, blank=True, default="")
    target_object = models.CharField(max_length=255, blank=True, default="")
    metadata_json = models.JSONField(default=dict, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["action", "timestamp"]),
            models.Index(fields=["ip_address", "action", "timestamp"]),
            models.Index(fields=["user", "timestamp"]),
        ]

    def __str__(self) -> str:
        actor = self.user.username if self.user else self.metadata_json.get("username", "anonymous")
        return f"[{self.timestamp:%Y-%m-%d %H:%M}] {actor} -> {self.action}"
