from django.contrib import admin
from leads.models import Lead, LeadActivity, LeadNote


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("lead_code", "company_name", "contact_name", "status", "assigned_hunter", "estimated_value_usd", "next_followup_at")
    list_filter = ("status", "service_needed", "source", "priority", "is_archived")
    search_fields = ("company_name", "contact_name", "email", "website_url")


@admin.register(LeadNote)
class LeadNoteAdmin(admin.ModelAdmin):
    list_display = ("lead", "author", "created_at")


@admin.register(LeadActivity)
class LeadActivityAdmin(admin.ModelAdmin):
    list_display = ("lead", "actor", "action_type", "old_value", "new_value", "created_at")
    list_filter = ("action_type",)
