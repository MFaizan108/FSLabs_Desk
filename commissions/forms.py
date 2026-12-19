from django import forms
from commissions.models import CommissionPayout, DealPayment
from leads.models import Lead


class DealPaymentForm(forms.ModelForm):
    class Meta:
        model = DealPayment
        fields = [
            "amount_received_usd",
            "payment_method",
            "received_date",
            "is_cleared",
            "notes",
        ]
        widgets = {
            "received_date": forms.DateInput(attrs={"type": "date", "class": "form-input"}),
            "notes": forms.Textarea(
                attrs={
                    "rows": 2,
                    "placeholder": "Milestone #1 deposit / Wire reference...",
                    "class": "form-textarea",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-checkbox"
            elif isinstance(field.widget, forms.Select):
                field.widget.attrs["class"] = "form-select"
            else:
                field.widget.attrs.setdefault("class", "form-input")
        self.fields["amount_received_usd"].widget.attrs["step"] = "0.01"
        self.fields["amount_received_usd"].widget.attrs["placeholder"] = "1500.00"


class StandalonePaymentForm(DealPaymentForm):
    lead = forms.ModelChoiceField(
        queryset=Lead.objects.select_related("assigned_hunter").filter(is_archived=False).order_by("company_name"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    class Meta(DealPaymentForm.Meta):
        fields = [
            "lead",
            "amount_received_usd",
            "payment_method",
            "received_date",
            "is_cleared",
            "notes",
        ]


class PayoutUpdateForm(forms.ModelForm):
    class Meta:
        model = CommissionPayout
        fields = ["payout_status", "payout_reference"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payout_status"].widget.attrs["class"] = "form-select"
        self.fields["payout_reference"].widget.attrs["class"] = "form-input"
        self.fields["payout_reference"].widget.attrs["placeholder"] = "TXN / Wise / Bank Ref"
