"""URLs of the Reports API (apps.exports)."""
from django.urls import path

from .views import Columns, Download, TemplateDetail, TemplateList

urlpatterns = [path("report-templates", TemplateList.as_view()),
               path("report-templates/columns", Columns.as_view()),
               path("report-templates/<int:pk>", TemplateDetail.as_view()),
               path("report-templates/<int:pk>/download", Download.as_view())]
