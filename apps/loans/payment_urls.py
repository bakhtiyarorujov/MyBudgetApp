from django.urls import path

from . import payment_views as views

app_name = "payments"

urlpatterns = [
    path("", views.payment_list, name="list"),
    path("new/", views.payment_create, name="create"),
    path("export.csv", views.payment_export, name="export"),
    path("<int:pk>/delete/", views.payment_delete, name="delete"),
]
