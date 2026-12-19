from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from accounts.models import SystemSettings, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "role", "commission_rate", "is_active_hunter", "is_active", "last_seen_at")
    list_filter = ("role", "is_active_hunter", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (
        (
            "FSLab Desk Profile",
            {"fields": ("role", "phone", "commission_rate", "is_active_hunter", "must_change_password", "last_seen_at")},
        ),
    )


@admin.register(SystemSettings)
class SystemSettingsAdmin(admin.ModelAdmin):
    list_display = ("mask_hunter_contacts", "default_hunter_commission_rate", "sms_alerts_enabled", "updated_at")
