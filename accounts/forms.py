from decimal import Decimal
from django import forms
from django.contrib.auth.forms import SetPasswordForm
from django.core.exceptions import ValidationError

from accounts.models import SystemSettings, User


class LoginForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Username or email",
                "autocomplete": "username",
                "autofocus": True,
                "class": "form-input",
            }
        ),
    )
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Password",
                "autocomplete": "current-password",
                "class": "form-input",
            }
        ),
    )


class ForcedPasswordChangeForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-input"


class AddHunterForm(forms.ModelForm):
    first_name = forms.CharField(max_length=80, required=True)
    last_name = forms.CharField(max_length=80, required=False)
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email", "phone", "commission_rate"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        default_rate = SystemSettings.get_solo().default_hunter_commission_rate
        self.fields["commission_rate"].initial = default_rate
        for name, field in self.fields.items():
            field.widget.attrs["class"] = "form-input"
        self.fields["username"].widget.attrs["placeholder"] = "e.g. ahmad.hunter"
        self.fields["email"].widget.attrs["placeholder"] = "hunter@faizansoft.site"
        self.fields["phone"].widget.attrs["placeholder"] = "+92 300 1234567"

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("A user with this email address already exists.")
        return email

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip().lower()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("This username is already taken.")
        return username

    def clean_commission_rate(self):
        rate = self.cleaned_data.get("commission_rate")
        if rate is None or rate < Decimal("0.00") or rate > Decimal("100.00"):
            raise ValidationError("Commission rate must be between 0% and 100%.")
        return rate


class EditHunterForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone", "commission_rate"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-input"

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        qs = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("Another user already has this email address.")
        return email


class SystemSettingsForm(forms.ModelForm):
    class Meta:
        model = SystemSettings
        fields = [
            "mask_hunter_contacts",
            "default_hunter_commission_rate",
            "sms_alerts_enabled",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["default_hunter_commission_rate"].widget.attrs["class"] = "form-input"
