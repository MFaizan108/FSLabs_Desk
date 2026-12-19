from django.urls import path
from leads import views

app_name = "leads"

urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    path("leads/", views.pipeline_view, name="pipeline"),
    path("leads/new/", views.lead_create_view, name="create"),
    path("leads/export/", views.lead_export_view, name="export"),
    path("leads/<int:lead_id>/", views.lead_detail_view, name="detail"),
    path("leads/<int:lead_id>/edit/", views.lead_edit_view, name="edit"),
    path("leads/<int:lead_id>/status/", views.lead_status_update_view, name="status_update"),
    path("leads/<int:lead_id>/notes/add/", views.lead_note_create_view, name="note_create"),
    path("leads/<int:lead_id>/delete/", views.lead_delete_view, name="delete"),
    path("api/leads/duplicate-check/", views.duplicate_check_api, name="duplicate_check_api"),
    path("api/search/", views.global_search_api, name="global_search_api"),
]
