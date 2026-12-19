from decimal import Decimal, ROUND_HALF_UP
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils import timezone


class DealPayment(models.Model):
    class PaymentMethod(models.TextChoices):
        BANK_WIRE = "BANK_WIRE", "Bank Wire"
        PAYONEER = "PAYONEER", "Payoneer"
        WISE = "WISE", "Wise"
        STRIPE = "STRIPE", "Stripe / Card"
        UPWORK = "UPWORK", "Upwork Escrow"
        CRYPTO = "CRYPTO", "USDT / Crypto"
        OTHER = "OTHER", "Other"

    lead = models.ForeignKey(
        "leads.Lead",
        on_delete=models.CASCADE,
        related_name="payments",
    )
    amount_received_usd = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    payment_method = models.CharField(
        max_length=24,
        choices=PaymentMethod.choices,
        default=PaymentMethod.BANK_WIRE,
    )
    is_cleared = models.BooleanField(
        default=True,
        db_index=True,
        help_text="Only net cleared payments generate commission payouts.",
    )
    received_date = models.DateField(default=timezone.localdate, db_index=True)
    notes = models.TextField(blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recorded_payments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_date", "-created_at"]
        indexes = [
            models.Index(fields=["lead", "is_cleared"]),
        ]

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            self.sync_commission_payout()

    def sync_commission_payout(self):
        """Auto-calculate CommissionPayout from net cleared payment x hunter commission_rate."""
        hunter = self.lead.assigned_hunter
        existing = CommissionPayout.objects.filter(deal_payment=self).first()

        if not self.is_cleared:
            if existing and existing.payout_status != CommissionPayout.PayoutStatus.PAID:
                existing.delete()
            return None

        if not hunter:
            return None

        rate = hunter.commission_rate or Decimal("0.00")
        commission_amount = (
            (self.amount_received_usd * rate) / Decimal("100.00")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        if existing:
            if existing.payout_status != CommissionPayout.PayoutStatus.PAID:
                existing.hunter = hunter
                existing.lead = self.lead
                existing.commission_rate_applied = rate
                existing.commission_amount_usd = commission_amount
                existing.save(
                    update_fields=[
                        "hunter",
                        "lead",
                        "commission_rate_applied",
                        "commission_amount_usd",
                        "updated_at",
                    ]
                )
            return existing

        return CommissionPayout.objects.create(
            hunter=hunter,
            lead=self.lead,
            deal_payment=self,
            commission_rate_applied=rate,
            commission_amount_usd=commission_amount,
            payout_status=CommissionPayout.PayoutStatus.UNPAID,
        )

    def __str__(self) -> str:
        return f"${self.amount_received_usd} for {self.lead.company_name}"


class CommissionPayout(models.Model):
    class PayoutStatus(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        SCHEDULED = "SCHEDULED", "Scheduled"
        PAID = "PAID", "Paid"

    hunter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="commission_payouts",
        db_index=True,
    )
    lead = models.ForeignKey(
        "leads.Lead",
        on_delete=models.CASCADE,
        related_name="commission_payouts",
    )
    deal_payment = models.OneToOneField(
        DealPayment,
        on_delete=models.CASCADE,
        related_name="commission_payout",
    )
    commission_rate_applied = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("15.00"),
    )
    commission_amount_usd = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    payout_status = models.CharField(
        max_length=16,
        choices=PayoutStatus.choices,
        default=PayoutStatus.UNPAID,
        db_index=True,
    )
    payout_reference = models.CharField(max_length=120, blank=True, default="")
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["hunter", "payout_status"]),
        ]

    def __str__(self) -> str:
        hunter_label = self.hunter.display_name if self.hunter else "Unassigned"
        return f"{hunter_label} — ${self.commission_amount_usd} ({self.payout_status})"
