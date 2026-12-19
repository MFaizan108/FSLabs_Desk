from django.urls import path
from commissions import views

app_name = "commissions"

urlpatterns = [
    path("", views.commissions_ledger_view, name="ledger"),
    path("payments/record/", views.record_payment_view, name="record_payment_standalone"),
    path("payments/record/<int:lead_id>/", views.record_payment_view, name="record_payment"),
    path("payouts/<int:payout_id>/update/", views.update_payout_status_view, name="update_payout"),
]
