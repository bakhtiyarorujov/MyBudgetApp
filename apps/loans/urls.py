from django.urls import path

from . import views

app_name = "loans"

urlpatterns = [
    path("", views.loan_list, name="list"),
    path("new/", views.loan_create, name="create"),
    path("preview/", views.loan_preview, name="preview"),
    path("export.csv", views.loan_export, name="export"),
    path("<str:code>/", views.loan_detail, name="detail"),
    path("<str:code>/edit/", views.loan_edit, name="edit"),
    path("<str:code>/complete/", views.loan_complete, name="complete"),
    path("<str:code>/reopen/", views.loan_reopen, name="reopen"),
    path("<str:code>/cancel/", views.loan_cancel, name="cancel"),
    path("<str:code>/delete/", views.loan_delete, name="delete"),
    path("<str:code>/note/", views.loan_note, name="note"),
    path("<str:code>/statement.pdf", views.loan_pdf, name="pdf"),
]
