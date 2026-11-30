from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext_lazy as _

# (key, label, icon, url name, namespace prefix used for the active state)
NAV_ITEMS = [
    ("dashboard", _("Dashboard"), "dashboard", "dashboard", ""),
    ("customers", _("Customers"), "group", "customers:list", "customers"),
    ("loans", _("Loans"), "payments", "loans:list", "loans"),
    ("payments", _("Payments"), "account_balance_wallet", "payments:list", "payments"),
    ("reports", _("Reports"), "bar_chart", "reports:index", "reports"),
    ("treasury", _("Treasury"), "savings", "treasury:index", "treasury"),
]
# The mobile tab bar has 5 slots: four pages plus a "More" sheet.
MOBILE_TABS = ["dashboard", "customers", "loans", "payments"]
MORE_KEYS = ["reports", "treasury"]


def _url(name):
    try:
        return reverse(name)
    except NoReverseMatch:
        return ""  # page not built yet (later phase)


def shell(request):
    match = getattr(request, "resolver_match", None)
    namespace = match.namespace if match else ""
    url_name = match.url_name if match else ""

    def is_active(key, ns):
        return url_name == "dashboard" if key == "dashboard" else namespace == ns

    items = [
        {"key": k, "label": label, "icon": icon, "url": _url(name), "active": is_active(k, ns)}
        for k, label, icon, name, ns in NAV_ITEMS
    ]
    by_key = {i["key"]: i for i in items}
    return {
        "nav_items": items,
        "mobile_tabs": [by_key[k] for k in MOBILE_TABS],
        "more_items": [by_key[k] for k in MORE_KEYS],
        "more_active": any(by_key[k]["active"] for k in MORE_KEYS) or namespace == "accounts",
    }
