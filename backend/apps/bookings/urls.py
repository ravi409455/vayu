"""URLs of the bookings API (bookings, inspections, sync/jobs)."""
from django.urls import path
from rest_framework.routers import SimpleRouter

from .dashboards import DashboardSummary, DashboardVolume
from .payouts import Payouts
from .views import BookingViewSet, InspectionDetail, InspectionOverrides, SyncJobs

router = SimpleRouter(trailing_slash=False)
router.register("bookings", BookingViewSet, basename="booking")
urlpatterns = [path("inspections/<uuid:pk>", InspectionDetail.as_view()),
               path("inspections/<uuid:pk>/overrides", InspectionOverrides.as_view()),
               path("dashboards/volume", DashboardVolume.as_view()),
               path("dashboards/summary", DashboardSummary.as_view()),
               path("payouts", Payouts.as_view()),
               path("sync/jobs", SyncJobs.as_view()), *router.urls]
