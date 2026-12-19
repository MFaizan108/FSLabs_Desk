from django.contrib import admin
from commissions.models import CommissionPayout, DealPayment


@admin.register(DealPayment)
class DealPaymentAdmin(admin.ModelAdmin):
    list_display = ("lead", "amount_received_usd", "payment_method", "is_cleared", "received_date", "recorded_by")
    list_filter = ("payment_method", "is_cleared")


@admin.register(CommissionPayout)
class CommissionPayoutAdmin(admin.ModelAdmin):
    list_display = ("hunter", "lead", "commission_rate_applied", "commission_amount_usd", "payout_status", "paid_at")
    list_filter = ("payout_status",)
