from decimal import Decimal
from urllib.parse import urlparse
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


def normalize_email_value(email: str) -> str:
    return (email or "").strip().lower()


def normalize_domain_value(url_or_domain: str) -> str:
    raw = (url_or_domain or "").strip().lower()
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    host = (parsed.netloc or parsed.path.split("/")[0]).strip().lower()
    if ":" in host:
        host = host.split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host.rstrip(".")


class Lead(models.Model):
    class ServiceNeeded(models.TextChoices):
        WEBSITE = "WEBSITE", "Website Development"
        ANDROID_APP = "ANDROID_APP", "Android App"
        UNITY_GAME = "UNITY_GAME", "Unity Game"
        CUSTOM = "CUSTOM", "Custom Software"

    class Source(models.TextChoices):
        LINKEDIN = "LINKEDIN", "LinkedIn"
        COLD_EMAIL = "COLD_EMAIL", "Cold Email"
        UPWORK = "UPWORK", "Upwork"
        FACEBOOK = "FACEBOOK", "Facebook"
        REFERRAL = "REFERRAL", "Referral"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        NEW = "NEW", "New"
        CONTACTED = "CONTACTED", "Contacted"
        REPLIED = "REPLIED", "Replied"
        PROPOSAL_SENT = "PROPOSAL_SENT", "Proposal Sent"
        NEGOTIATION = "NEGOTIATION", "Negotiation"
        WON = "WON", "Won"
        LOST = "LOST", "Lost"

    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"
        URGENT = "URGENT", "Urgent"

    company_name = models.CharField(max_length=180, db_index=True)
    contact_name = models.CharField(max_length=140)
    email = models.EmailField(max_length=254, blank=True, default="", db_index=True)
    normalized_email = models.CharField(max_length=254, blank=True, default="", db_index=True)
    phone = models.CharField(max_length=40, blank=True, default="")
    whatsapp = models.CharField(max_length=40, blank=True, default="")
    linkedin_url = models.URLField(max_length=350, blank=True, default="")
    website_url = models.URLField(max_length=350, blank=True, default="", db_index=True)
    normalized_domain = models.CharField(max_length=255, blank=True, default="", db_index=True)
    country = models.CharField(max_length=80, blank=True, default="")
    niche = models.CharField(max_length=120, blank=True, default="")

    service_needed = models.CharField(
        max_length=20,
        choices=ServiceNeeded.choices,
        default=ServiceNeeded.WEBSITE,
        db_index=True,
    )
    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        default=Source.LINKEDIN,
        db_index=True,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        db_index=True,
    )
    priority = models.CharField(
        max_length=12,
        choices=Priority.choices,
        default=Priority.MEDIUM,
        db_index=True,
    )

    assigned_hunter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_leads",
        db_index=True,
    )

    estimated_value_usd = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    final_value_usd = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    last_contacted_at = models.DateTimeField(null=True, blank=True)
    next_followup_at = models.DateTimeField(null=True, blank=True, db_index=True)

    is_archived = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-created_at"]
        indexes = [
            models.Index(fields=["assigned_hunter", "status", "is_archived"]),
            models.Index(fields=["status", "next_followup_at"]),
            models.Index(fields=["normalized_email"]),
            models.Index(fields=["normalized_domain"]),
        ]

    def save(self, *args, **kwargs):
        self.normalized_email = normalize_email_value(self.email)
        self.normalized_domain = normalize_domain_value(self.website_url)
        super().save(*args, **kwargs)

    @property
    def deal_value_usd(self) -> Decimal:
        if self.final_value_usd is not None:
            return self.final_value_usd
        return self.estimated_value_usd

    @property
    def lead_code(self) -> str:
        return f"FSL-{self.pk:04d}" if self.pk else "FSL-NEW"

    @classmethod
    def find_duplicate(cls, *, email: str = "", website_url: str = "", exclude_pk=None):
        """
        Detects an active lead with the same normalized email or website domain.
        Returns (duplicate_lead, matched_by) where matched_by is 'email', 'domain', or 'email_and_domain'.
        """
        norm_email = normalize_email_value(email)
        norm_domain = normalize_domain_value(website_url)
        if not norm_email and not norm_domain:
            return None, ""

        query = Q()
        if norm_email:
            query |= Q(normalized_email=norm_email)
        if norm_domain:
            query |= Q(normalized_domain=norm_domain)

        qs = cls.objects.select_related("assigned_hunter").filter(is_archived=False).filter(query)
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)

        dup = qs.first()
        if not dup:
            return None, ""

        email_match = bool(norm_email and dup.normalized_email == norm_email)
        domain_match = bool(norm_domain and dup.normalized_domain == norm_domain)
        if email_match and domain_match:
            matched_by = "email and website domain"
        elif email_match:
            matched_by = "email address"
        else:
            matched_by = "website domain"
        return dup, matched_by

    def __str__(self) -> str:
        return f"{self.company_name} ({self.contact_name})"


class LeadNote(models.Model):
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="lead_notes",
    )
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Note on {self.lead_id} by {self.author_id}"


class LeadActivity(models.Model):
    class ActionType(models.TextChoices):
        CREATED = "CREATED", "Lead Created"
        STATUS_CHANGE = "STATUS_CHANGE", "Status Changed"
        VALUE_UPDATE = "VALUE_UPDATE", "Value Updated"
        REASSIGNED = "REASSIGNED", "Hunter Reassigned"
        FOLLOWUP_UPDATED = "FOLLOWUP_UPDATED", "Follow-up Scheduled"
        NOTE_ADDED = "NOTE_ADDED", "Note Logged"
        PAYMENT_ADDED = "PAYMENT_ADDED", "Payment Recorded"
        ARCHIVED = "ARCHIVED", "Archived"

    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="activities")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="lead_activities",
    )
    action_type = models.CharField(max_length=24, choices=ActionType.choices, db_index=True)
    old_value = models.CharField(max_length=255, blank=True, default="")
    new_value = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["lead", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.lead_id}: {self.action_type}"
