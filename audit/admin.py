from django.contrib import admin
from audit.models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "user", "action", "ip_address", "target_object")
    list_filter = ("action",)
    search_fields = ("target_object", "ip_address", "user__username")
