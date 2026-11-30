from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import include, path

from apps.accounts import views as account_views
from apps.reports import views as report_views

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("login/", account_views.SignInView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("i18n/setlang/", account_views.set_language, name="set_language"),
    path("", report_views.dashboard, name="dashboard"),
    path("", include("apps.core.urls")),
    path("customers/", include("apps.customers.urls")),
    path("loans/", include("apps.loans.urls")),
    path("reports/", include("apps.reports.urls")),
    path("treasury/", include("apps.treasury.urls")),
    path("payments/", include("apps.loans.payment_urls")),
    path("", include("apps.accounts.urls")),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
