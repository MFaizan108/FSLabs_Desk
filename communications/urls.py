from django.urls import path
from communications import views

app_name = "communications"

urlpatterns = [
    path("chat/", views.chat_inbox_view, name="inbox"),
    path("chat/direct/start/", views.start_direct_thread_view, name="start_direct_thread"),
    path("api/threads/<int:thread_id>/messages/", views.thread_messages_api, name="thread_messages_api"),
    path("api/threads/<int:thread_id>/send/", views.send_message_api, name="send_message_api"),
    path("attachments/<int:message_id>/", views.attachment_download_view, name="attachment_download"),
    path("notifications/", views.notifications_list_view, name="notifications"),
    path("notifications/mark-read/", views.notifications_mark_all_read_view, name="notifications_mark_read"),
    path("api/unread-counts/", views.unread_counts_api, name="unread_counts_api"),
]
