from decimal import Decimal
from django import template

register = template.Library()


@register.filter
def usd(value):
    if value is None or value == "":
        return "$0.00"
    try:
        dec = Decimal(str(value))
        return f"${dec:,.2f}"
    except Exception:
        return "$0.00"


@register.filter
def usd_compact(value):
    if value is None or value == "":
        return "$0"
    try:
        dec = Decimal(str(value))
        if dec == dec.to_integral_value():
            return f"${dec:,.0f}"
        return f"${dec:,.2f}"
    except Exception:
        return "$0"


@register.filter
def mask_email(value, should_mask=False):
    text = (value or "").strip()
    if not text or not should_mask:
        return text or "—"
    if "@" not in text:
        return "••••"
    local, domain = text.split("@", 1)
    prefix = local[:2] if len(local) > 2 else local[:1]
    return f"{prefix}••••@{domain}"


@register.filter
def mask_phone(value, should_mask=False):
    text = (value or "").strip()
    if not text or not should_mask:
        return text or "—"
    if len(text) <= 4:
        return "••••"
    return f"••••••{text[-4:]}"


@register.filter
def status_badge(status):
    mapping = {
        "NEW": "badge-slate",
        "CONTACTED": "badge-blue",
        "REPLIED": "badge-cyan",
        "PROPOSAL_SENT": "badge-indigo",
        "NEGOTIATION": "badge-amber",
        "WON": "badge-emerald",
        "LOST": "badge-rose",
    }
    return mapping.get(status, "badge-slate")


@register.filter
def priority_badge(priority):
    mapping = {
        "LOW": "badge-slate",
        "MEDIUM": "badge-blue",
        "HIGH": "badge-amber",
        "URGENT": "badge-rose",
    }
    return mapping.get(priority, "badge-slate")


@register.filter
def payout_badge(status):
    mapping = {
        "UNPAID": "badge-amber",
        "SCHEDULED": "badge-blue",
        "PAID": "badge-emerald",
    }
    return mapping.get(status, "badge-slate")


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    query = context["request"].GET.copy()
    for key, val in kwargs.items():
        if val is None or val == "":
            query.pop(key, None)
        else:
            query[key] = str(val)
    return query.urlencode()
