"""URLs of the notify API (notifications, push token, app download)."""
from django.urls import path

from .views import (
                    AdminNoticeEndView,
                    AdminNoticeReachView,
                    AdminNoticesView,
                    AdminNoticeView,
                    AppDownloadView,
                    AppLatestView,
                    NoticeMarkView,
                    NoticesView,
                    NotificationsView,
                    PushTokenView,
                    ReadView,
)

urlpatterns = [
    path("devices/push-token", PushTokenView.as_view()),
    path("notifications", NotificationsView.as_view()),
    path("notifications/read", ReadView.as_view()),
    path("app/latest", AppLatestView.as_view()),
    path("app/download", AppDownloadView.as_view()),
    path("notices", NoticesView.as_view()),
    path("notices/<int:pk>/seen", NoticeMarkView.as_view(), {"what": "seen"}),
    path("notices/<int:pk>/done", NoticeMarkView.as_view(), {"what": "done"}),
    path("admin/notices", AdminNoticesView.as_view()),
    path("admin/notices/reach", AdminNoticeReachView.as_view()),
    path("admin/notices/<int:pk>", AdminNoticeView.as_view()),
    path("admin/notices/<int:pk>/end", AdminNoticeEndView.as_view()),
]
