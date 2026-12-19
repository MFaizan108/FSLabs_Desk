from django import forms
from django.core.exceptions import ValidationError

from accounts.models import User
from leads.models import Lead, LeadNote


class LeadForm(forms.ModelForm):
    allow_duplicate_override = forms.BooleanField(
        required=False,
        label="Override duplicate warning (Admin only)",
    )

    class Meta:
        model = Lead
        fields = [
            "company_name",
            "contact_name",
            "email",
            "phone",
            "whatsapp",
            "linkedin_url",
            "website_url",
            "country",
            "niche",
            "service_needed",
            "source",
            "status",
            "priority",
            "assigned_hunter",
            "estimated_value_usd",
            "final_value_usd",
            "last_contacted_at",
            "next_followup_at",
        ]
        widgets = {
            "last_contacted_at": forms.DateTimeInput(
                attrs={"type": "datetime-local", "class": "form-input"},
                format="%Y-%m-%dT%H:%M",
            ),
            "next_followup_at": forms.DateTimeInput(
                attrs={"type": "datetime-local", "class": "form-input"},
                format="%Y-%m-%dT%H:%M",
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        self.request_user = user
        super().__init__(*args, **kwargs)

        for field_name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-checkbox"
            elif isinstance(field.widget, forms.Select):
                field.widget.attrs["class"] = "form-select"
            else:
                field.widget.attrs.setdefault("class", "form-input")

        self.fields["company_name"].widget.attrs["placeholder"] = "Acme Robotics Inc."
        self.fields["contact_name"].widget.attrs["placeholder"] = "Elena Rostova"
        self.fields["email"].widget.attrs["placeholder"] = "elena@acmerobotics.io"
        self.fields["phone"].widget.attrs["placeholder"] = "+1 415 555 0198"
        self.fields["whatsapp"].widget.attrs["placeholder"] = "+1 415 555 0198"
        self.fields["linkedin_url"].widget.attrs["placeholder"] = "https://linkedin.com/in/..."
        self.fields["website_url"].widget.attrs["placeholder"] = "https://acmerobotics.io"
        self.fields["country"].widget.attrs["placeholder"] = "United States"
        self.fields["niche"].widget.attrs["placeholder"] = "SaaS / FinTech / Mobile Gaming"
        self.fields["estimated_value_usd"].widget.attrs["step"] = "0.01"
        self.fields["final_value_usd"].widget.attrs["step"] = "0.01"

        # Strictly prevent Hunters from seeing or choosing other hunters
        if user and user.is_admin_role:
            self.fields["assigned_hunter"].queryset = User.objects.filter(
                is_active=True
            ).order_by("role", "first_name", "username")
            self.fields["assigned_hunter"].required = False
            self.fields["assigned_hunter"].empty_label = "Unassigned"
        else:
            self.fields.pop("assigned_hunter", None)
            self.fields.pop("allow_duplicate_override", None)

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get("email", "")
        website_url = cleaned.get("website_url", "")

        dup, matched_by = Lead.find_duplicate(
            email=email,
            website_url=website_url,
            exclude_pk=self.instance.pk if self.instance and self.instance.pk else None,
        )
        if dup:
            is_admin = bool(self.request_user and self.request_user.is_admin_role)
            override = bool(cleaned.get("allow_duplicate_override")) if is_admin else False
            if not override:
                if is_admin:
                    owner = dup.assigned_hunter.display_name if dup.assigned_hunter else "Unassigned"
                    raise ValidationError(
                        f"Duplicate lead detected by {matched_by}: {dup.lead_code} ({dup.company_name}, owner: {owner}). "
                        f"Check 'Override duplicate warning' to force save."
                    )
                elif self.request_user and dup.assigned_hunter_id == self.request_user.id:
                    raise ValidationError(
                        f"Duplicate lead blocked: you already track this {matched_by} under {dup.lead_code} ({dup.company_name})."
                    )
                else:
                    # Zero-data-leak message: never expose other hunter's identity, company notes, or details
                    raise ValidationError(
                        f"Duplicate lead blocked: a lead matching this {matched_by} is already registered in FSLab Desk."
                    )
        return cleaned


class LeadNoteForm(forms.ModelForm):
    class Meta:
        model = LeadNote
        fields = ["content"]
        widgets = {
            "content": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "Log a call summary, discovery insight, or follow-up note...",
                    "class": "form-textarea",
                }
            )
        }
