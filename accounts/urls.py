from django.urls import path
from accounts import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("password-setup/", views.force_password_change_view, name="force_password_change"),
    path("hunters/", views.hunters_list_view, name="hunters_list"),
    path("hunters/add/", views.hunter_create_view, name="hunter_create"),
    path("hunters/<int:hunter_id>/edit/", views.hunter_update_view, name="hunter_update"),
    path("hunters/<int:hunter_id>/deactivate/", views.hunter_deactivate_view, name="hunter_deactivate"),
    path("hunters/<int:hunter_id>/reactivate/", views.hunter_reactivate_view, name="hunter_reactivate"),
    path("hunters/<int:hunter_id>/unlock/", views.hunter_unlock_view, name="hunter_unlock"),
    path("hunters/<int:hunter_id>/reset-password/", views.hunter_reset_password_view, name="hunter_reset_password"),
    path("hunters/<int:hunter_id>/reassign/", views.hunter_reassign_leads_view, name="hunter_reassign_leads"),
    path("hunters/<int:hunter_id>/delete/", views.hunter_delete_view, name="hunter_delete"),
    path("settings/", views.system_settings_view, name="system_settings"),
]
