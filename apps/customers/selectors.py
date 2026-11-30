"""Read-side queries for customers (loan figures are DB aggregates, see with_loan_stats)."""
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, IntegerField, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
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


def _loan_sum(expr, **flt):
    from apps.loans.models import Loan

    sub = (Loan.objects.filter(customer=OuterRef("pk"), **flt).order_by().values("customer")
           .annotate(v=Sum(expr)).values("v"))
    return Coalesce(Subquery(sub, output_field=MONEY), ZERO_MONEY, output_field=MONEY)


def _loan_count(**flt):
    from apps.loans.models import Loan

    sub = (Loan.objects.filter(customer=OuterRef("pk"), **flt).order_by().values("customer")
           .annotate(v=Count("pk")).values("v"))
    return Coalesce(Subquery(sub, output_field=IntegerField()), ZERO_INT, output_field=IntegerField())


def _paid_sum(**flt):
    from apps.loans.models import Payment

    sub = (Payment.objects.filter(loan__customer=OuterRef("pk"), **flt).order_by().values("loan__customer")
           .annotate(v=Sum("amount")).values("v"))
    return Coalesce(Subquery(sub, output_field=MONEY), ZERO_MONEY, output_field=MONEY)


def _late_count():
    from apps.loans.models import Payment

    sub = (Payment.objects.filter(loan__customer=OuterRef("pk"), is_late=True).order_by().values("loan__customer")
           .annotate(v=Count("pk")).values("v"))
    return Coalesce(Subquery(sub, output_field=IntegerField()), ZERO_INT, output_field=IntegerField())


def with_loan_stats(qs):
    """Per-customer figures. Money and counts are DB subqueries; 'delayed' uses the one loan_health rule.

    Cancelled loans are left out of loaned / remaining / monthly / revenue (they are no longer
    expected to be repaid); payments already received on them still count as paid.
    """
    from apps.loans.models import Loan
    from apps.loans.selectors import delayed_loan_ids

    live = {"status__in": [Loan.Status.ACTIVE, Loan.Status.COMPLETED]}
    active = {"status": Loan.Status.ACTIVE}
    repayable = ExpressionWrapper(F("monthly_payment") * F("term_months"), output_field=MONEY)
    profit = ExpressionWrapper(F("monthly_payment") * F("term_months") - F("principal"), output_field=MONEY)
    delayed = delayed_loan_ids()
    delayed_sub = (Loan.objects.filter(customer=OuterRef("pk"), pk__in=delayed).order_by().values("customer")
                   .annotate(v=Count("pk")).values("v"))
    return qs.annotate(
        loans_count=_loan_count(**live),
        active_loans=_loan_count(**active),
        completed_loans=_loan_count(status=Loan.Status.COMPLETED),
        delayed_loans=Coalesce(Subquery(delayed_sub, output_field=IntegerField()), ZERO_INT, output_field=IntegerField()),
        late_payments=_late_count(),
        total_loaned=_loan_sum("principal", **live),
        total_paid=_paid_sum(),
        remaining=ExpressionWrapper(_loan_sum(repayable, **active) - _paid_sum(loan__status=Loan.Status.ACTIVE), output_field=MONEY),
        monthly_active=_loan_sum("monthly_payment", **active),
        revenue=_loan_sum(profit, **live),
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
    from apps.loans.selectors import on_time_rate

    agg["collection_rate"] = on_time_rate()
    return agg


def customer_detail(pk):
    return with_loan_stats(Customer.objects.filter(pk=pk)).first()


def reliability(customer) -> str | None:
    """'reliable' / 'delays' / None when there are no loans yet."""
    if not customer.loans_count:
        return None
    return "delays" if customer.delayed_loans or customer.late_payments else "reliable"


# ───────────────────────── profile page ─────────────────────────
def customer_loans(customer, tab: str = "all"):
    """The customer's loans (newest first), each with .health, filtered by tab: all / active / completed."""
    from apps.loans.models import Loan
    from apps.loans.selectors import loans_with_stats
    from apps.loans.services import loan_health

    loans = list(loans_with_stats(Loan.objects.filter(customer=customer)))
    today = timezone.localdate()
    for l in loans:
        l.health = loan_health(l, today)
    if tab == "active":
        loans = [l for l in loans if l.status == Loan.Status.ACTIVE]
    elif tab == "completed":
        loans = [l for l in loans if l.status == Loan.Status.COMPLETED]
    return loans


def customer_timeline(customer, limit: int = 15):
    """Loan created, payment on time / late, loan completed, newest first."""
    from apps.loans.models import Loan, Payment

    events = []
    for l in Loan.objects.filter(customer=customer):
        events.append((l.start_date, 0, "created", l, None))
        if l.status == Loan.Status.COMPLETED and l.completed_at:
            events.append((l.completed_at, 2, "completed", l, None))
    for p in Payment.objects.filter(loan__customer=customer).select_related("loan"):
        events.append((p.paid_on, 1, "late" if p.is_late else "on_time", p.loan, p))
    events.sort(key=lambda e: (e[0], e[1]), reverse=True)
    return [{"date": d, "kind": k, "loan": l, "payment": p} for d, _o, k, l, p in events[:limit]]
