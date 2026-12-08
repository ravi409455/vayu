from django.urls import path

from . import views

urlpatterns = [
    path("entry-forms", views.EntryForms.as_view()),
    path("entry-forms/<int:pk>/entries", views.FormEntries.as_view()),
    path("entry-forms/<int:pk>/filters", views.FormFilters.as_view()),
    path("entry-forms/<int:pk>/my-columns", views.MyColumns.as_view()),
    path("entry-forms/<int:pk>/export", views.EntriesExport.as_view()),
    path("entries/<uuid:pk>", views.EntryDetail.as_view()),
    path("entries/<uuid:pk>/archive", views.EntryArchive.as_view()),
    path("entries/<uuid:pk>/restore", views.EntryRestore.as_view()),
    path("entries/<uuid:pk>/activity", views.EntryLog.as_view()),
]
