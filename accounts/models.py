from datetime import timedelta
from decimal import Decimal
from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        HUNTER = "HUNTER", "Lead Hunter"

    role = models.CharField(
        max_length=16,
        choices=Role.choices,
        default=Role.HUNTER,
        db_index=True,
    )
    phone = models.CharField(max_length=32, blank=True, default="")
    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("15.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
        help_text="Commission percentage earned on net cleared deal payments.",
    )
    is_active_hunter = models.BooleanField(default=True, db_index=True)
    must_change_password = models.BooleanField(default=False)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["role", "is_active_hunter"]),
        ]

    def save(self, *args, **kwargs):
        if self.is_superuser and self.role != self.Role.ADMIN:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    ONLINE_THRESHOLD_SECONDS = 60
    LAST_SEEN_THROTTLE_SECONDS = 25

    @property
    def is_admin_role(self) -> bool:
        return self.role == self.Role.ADMIN or self.is_superuser

    @property
    def is_hunter_role(self) -> bool:
        return not self.is_admin_role

    @property
    def is_online(self) -> bool:
        if not self.last_seen_at:
            return False
        return (timezone.now() - self.last_seen_at) <= timedelta(seconds=self.ONLINE_THRESHOLD_SECONDS)

    @property
    def last_seen_display(self) -> str:
        if self.is_online:
            return "Online"
        if not self.last_seen_at:
            return "Offline"
        delta = timezone.now() - self.last_seen_at
        seconds = max(0, int(delta.total_seconds()))
        if seconds < 3600:
            mins = max(1, seconds // 60)
            return f"Last seen {mins}m ago"
        if seconds < 86400:
            hours = seconds // 3600
            return f"Last seen {hours}h ago"
        days = seconds // 86400
        if days < 7:
            return f"Last seen {days}d ago"
        return f"Last seen {self.last_seen_at.strftime('%b %d')}"

    def touch_last_seen(self, throttle_seconds: int = LAST_SEEN_THROTTLE_SECONDS) -> bool:
        """Update last_seen_at with DB write throttling (default 25s)."""
        now = timezone.now()
        if not self.last_seen_at or (now - self.last_seen_at) >= timedelta(seconds=throttle_seconds):
            User.objects.filter(pk=self.pk).update(last_seen_at=now)
            self.last_seen_at = now
            return True
        return False

    @property
    def display_name(self) -> str:
        full = self.get_full_name().strip()
        return full if full else self.username

    @property
    def initials(self) -> str:
        parts = self.display_name.split()
        if len(parts) >= 2:
            return (parts[0][0] + parts[-1][0]).upper()
        return self.display_name[:2].upper()

    def __str__(self) -> str:
        return f"{self.display_name} ({self.get_role_display()})"


class SystemSettings(models.Model):
    """Singleton configuration controlled strictly by Admin."""

    mask_hunter_contacts = models.BooleanField(
        default=False,
        help_text="When enabled, sensitive email/phone details are partially masked in hunter views.",
    )
    default_hunter_commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("15.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
    )
    sms_alerts_enabled = models.BooleanField(
        default=False,
        help_text="Master in-app switch for outbound SMS alerts (requires SMS_ENABLED=True in .env).",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="settings_updates",
    )

    class Meta:
        verbose_name = "System Settings"
        verbose_name_plural = "System Settings"

    @classmethod
    def get_solo(cls) -> "SystemSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self) -> str:
        return "FSLab Desk System Settings"
