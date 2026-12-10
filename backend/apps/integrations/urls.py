"""URLs of the integrations API (webhooks, API keys, the /ext API for keys, API docs)."""
from django.urls import path

from . import ext_read, ext_views, views

urlpatterns = [
    path("integrations", views.IntegrationList.as_view()),
    path("integrations/events", views.EventCatalog.as_view()),
    path("integrations/catalogue", views.Catalogue.as_view()),
    path("integrations/preview", views.Preview.as_view()),
    path("integrations/<uuid:pk>", views.IntegrationDetail.as_view()),
    path("integrations/<uuid:pk>/test", views.TestSend.as_view()),
    path("integrations/<uuid:pk>/deliveries", views.DeliveryList.as_view()),
    path("deliveries/<uuid:pk>/resend", views.Resend.as_view()),
    path("api-keys", views.ApiKeyList.as_view()),
    path("api-keys/<uuid:pk>", views.ApiKeyDetail.as_view()),
    path("api-keys/<uuid:pk>/revoke", views.ApiKeyRevoke.as_view()),
    path("schema", views.SchemaView.as_view(), name="schema"),
    path("docs", views.DocsView.as_view(url_name="schema")),
    # the REST API for other systems (API key authentication)
    path("ext/forms", ext_read.Forms.as_view()),
    path("ext/forms/<int:pk>", ext_read.FormDetail.as_view()),
    path("ext/forms/<int:pk>/submissions", ext_read.Submissions.as_view()),
    path("ext/forms/<int:pk>/entries", ext_views.FormEntries.as_view()),
    path("ext/entries/<str:ref>", ext_views.EntryDetail.as_view()),
    path("ext/users", ext_read.Users.as_view()),
    path("ext/bookings", ext_views.Bookings.as_view()),
    path("ext/bookings/bulk", ext_views.BulkBookings.as_view()),
    path("ext/bookings/<str:ref>", ext_views.BookingDetail.as_view()),
    path("ext/bookings/<str:ref>/inspection", ext_views.BookingInspection.as_view()),
    path("ext/bookings/<str:ref>/report", ext_views.BookingReportAgain.as_view()),
    path("ext/bookings/<str:ref>/review", ext_views.BookingReviewAnswers.as_view()),
    path("ext/bookings/<str:ref>/inspection/files/<str:key>",
         ext_views.BookingInspectionFile.as_view()),
    path("ext/bookings/<str:ref>/<str:action>", ext_views.BookingAction.as_view()),
]
