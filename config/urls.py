from django.contrib import admin
from django.urls import include, path
from django.views.generic.base import RedirectView

urlpatterns = [
    path(
        "favicon.ico",
        RedirectView.as_view(url="/static/img/fslab-mark-hdr.png", permanent=False),
        name="favicon",
    ),
    path("django-admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("commissions/", include("commissions.urls")),
    path("communications/", include("communications.urls")),
    path("audit/", include("audit.urls")),
    path("", include("leads.urls")),
]
