"""Read-side queries for customers.

Loan-derived columns (active loans, totals, delayed flag...) are produced by
``with_loan_stats``. The Loan/Payment models arrive in Phase 3; until then every
figure is a constant zero so the list, filters and tabs already work end to end.
Phase 3 only has to replace the body of ``with_loan_stats`` with DB aggregates.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Count, DecimalField, IntegerField, Q, Sum, Value
from django.utils import timezone

from .models import Customer

MONEY = DecimalField(max_digits=14, decimal_places=2)
ZERO_MONEY = Value(Decimal("0.00"), output_field=MONEY)
ZERO_INT = Value(0, output_field=IntegerField())

TABS = ["all", "active", "delayed", "paid_off", "none"]
SORTS = {
    "name": ("name", ["last_name", "first_name"]),
    "newest": ("newest", ["-created_at"]),
    "loaned": ("loaned", ["-total_loaned", "last_name"]),
    "remaining": ("remaining", ["-remaining", "last_name"]),
}


def with_loan_stats(qs):
    return qs.annotate(
        loans_count=ZERO_INT,
        active_loans=ZERO_INT,
        delayed_loans=ZERO_INT,
        completed_loans=ZERO_INT,
        total_loaned=ZERO_MONEY,
        total_paid=ZERO_MONEY,
        remaining=ZERO_MONEY,
        monthly_active=ZERO_MONEY,
        revenue=ZERO_MONEY,
    )


@dataclass
class Filters:
    q: str = ""
    tab: str = "all"
    sort: str = "name"

    @classmethod
    def from_params(cls, params):
        tab = params.get("status", "all")
        sort = params.get("sort", "name")
        return cls(
            q=params.get("q", "").strip(),
            tab=tab if tab in TABS else "all",
            sort=sort if sort in SORTS else "name",
        )


def search_customers(qs, text):
    """Every word must match first name, last name, FIN or phone."""
    for term in text.split():
        qs = qs.filter(
            Q(first_name__icontains=term) | Q(last_name__icontains=term)
            | Q(fin__icontains=term) | Q(phone__icontains=term)
        )
    return qs


def _apply_tab(qs, tab):
    if tab == "active":
        return qs.filter(active_loans__gt=0)
    if tab == "delayed":
        return qs.filter(delayed_loans__gt=0)
    if tab == "paid_off":
        return qs.filter(completed_loans__gt=0, active_loans=0)
    if tab == "none":
        return qs.filter(loans_count=0)
    return qs


def base_queryset():
    return with_loan_stats(Customer.objects.filter(is_archived=False))


def customer_list(filters: Filters):
    """Return (queryset for the page, tab counts)."""
    searched = search_customers(base_queryset(), filters.q)
    counts = {t: _apply_tab(searched, t).count() for t in TABS}
    qs = _apply_tab(searched, filters.tab).order_by(*SORTS[filters.sort][1])
    return qs, counts


def summary():
    qs = base_queryset()
    now = timezone.localdate()
    agg = qs.aggregate(
        total=Count("pk"),
        active=Count("pk", filter=Q(active_loans__gt=0)),
        inflow=Sum("monthly_active"),
        new_this_month=Count("pk", filter=Q(created_at__year=now.year, created_at__month=now.month)),
    )
    agg["inflow"] = agg["inflow"] or Decimal("0")
    agg["collection_rate"] = None  # needs payments (Phase 3)
    return agg


def customer_detail(pk):
    return with_loan_stats(Customer.objects.filter(pk=pk)).first()


def reliability(customer) -> str | None:
    """'reliable' / 'delays' / None when there are no loans yet."""
    if not customer.loans_count:
        return None
    return "delays" if customer.delayed_loans else "reliable"
