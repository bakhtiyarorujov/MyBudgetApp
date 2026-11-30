from django.urls import path

from . import views

app_name = "treasury"

urlpatterns = [
    path("", views.index, name="index"),
    path("investment/", views.investment, name="investment"),
    path("cash-out/", views.cash_out, name="cash_out"),
    path("transfer/", views.transfer, name="transfer"),
    path("rates/refresh/", views.refresh_rates, name="refresh_rates"),
    path("rates/manual/", views.manual_rate, name="manual_rate"),
]
