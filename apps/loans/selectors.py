"""Read-side queries for loans and payments."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Count, DecimalField, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.utils import timezone

from .models import Loan, Payment
from .services import loan_health

ZERO = Decimal("0.00")
TABS = ["all", "active", "delayed", "completed"]
SORTS = ["newest", "principal", "remaining", "next_due", "code"]


def loans_with_stats(qs=None):
    """Loans annotated with payment totals (one join, so no double counting)."""
    qs = Loan.objects.all() if qs is None else qs
    return qs.select_related("customer").annotate(
        n_paid=Count("payments"),
        amount_paid=Coalesce(Sum("payments__amount"), ZERO, output_field=DecimalField()),
        n_late=Count("payments", filter=Q(payments__is_late=True)),
    )


def delayed_loan_ids() -> list[int]:
    """Active loans that are overdue or had a late payment (the one rule, loan_health)."""
    today = timezone.localdate()
    return [l.pk for l in loans_with_stats(Loan.objects.filter(status=Loan.Status.ACTIVE)) if loan_health(l, today) == "delayed"]


# ───────────────────────── loan list ─────────────────────────
@dataclass
class LoanFilters:
    q: str = ""
    tab: str = "all"
    customer: int | None = None
    year: int | None = None
    sort: str = "newest"

    @classmethod
    def from_params(cls, params):
        def num(key):
            v = params.get(key, "")
            return int(v) if v.isdigit() else None

        tab, sort = params.get("status", "all"), params.get("sort", "newest")
        return cls(q=params.get("q", "").strip(), tab=tab if tab in TABS else "all",
                   customer=num("customer"), year=num("year"), sort=sort if sort in SORTS else "newest")


def _sort_key(sort):
    far = date.max
    return {
        "newest": lambda l: (l.start_date, l.pk),
        "principal": lambda l: (l.principal, l.pk),
        "remaining": lambda l: (l.remaining, l.pk),
        "next_due": lambda l: (l.next_due_date or far, l.pk),
        "code": lambda l: (l.code, 0),
    }[sort]


def loan_list(filters: LoanFilters):
    """Returns (loans for the current tab, tab counts). Health is computed in Python by loan_health."""
    today = timezone.localdate()
    qs = loans_with_stats()
    for term in filters.q.split():
        qs = qs.filter(Q(code__icontains=term) | Q(customer__first_name__icontains=term) | Q(customer__last_name__icontains=term))
    if filters.customer:
        qs = qs.filter(customer_id=filters.customer)
    if filters.year:
        qs = qs.filter(start_date__year=filters.year)
    loans = list(qs)
    for l in loans:
        l.health = loan_health(l, today)
    counts = {"all": len(loans), **{t: sum(1 for l in loans if l.health == t) for t in TABS if t != "all"}}
    shown = [l for l in loans if filters.tab == "all" or l.health == filters.tab]
    reverse = filters.sort in ("newest", "principal", "remaining")
    shown.sort(key=_sort_key(filters.sort), reverse=reverse)
    return shown, counts


def loan_years():
    return sorted({d.year for d in Loan.objects.dates("start_date", "year")}, reverse=True)


def monthly_due(today: date | None = None) -> dict:
    """Installments due in the current month: how many/how much expected vs received."""
    today = today or timezone.localdate()
    out = {"expected_count": 0, "expected_amount": ZERO, "received_count": 0, "received_amount": ZERO}
    for loan in Loan.objects.exclude(status=Loan.Status.CANCELLED).prefetch_related("payments"):
        paid = {p.installment_no: p for p in loan.payments.all()}
        for n in range(1, loan.term_months + 1):
            due = paid[n].due_date if n in paid else loan.due_date(n)
            if (due.year, due.month) != (today.year, today.month):
                continue
            p = paid.get(n)
            if p is None and loan.status != Loan.Status.ACTIVE:
                continue
            amount = p.amount if p else loan.monthly_payment
            out["expected_count"] += 1
            out["expected_amount"] += amount
            if p:
                out["received_count"] += 1
                out["received_amount"] += amount
    return out


def loan_stats(today: date | None = None) -> dict:
    loans = list(loans_with_stats().exclude(status=Loan.Status.CANCELLED))
    active = [l for l in loans if l.status == Loan.Status.ACTIVE]
    today = today or timezone.localdate()
    markups = [l.markup_pct for l in loans]
    return {
        "active_count": len(active),
        "active_remaining": sum((l.remaining for l in active), ZERO),
        "delayed_count": sum(1 for l in active if loan_health(l, today) == "delayed"),
        "avg_markup": (sum(markups) / len(markups)) if markups else None,
        "due": monthly_due(today),
    }


# ───────────────────────── payments ─────────────────────────
@dataclass
class PaymentFilters:
    q: str = ""
    date_from: date | None = None
    date_to: date | None = None
    customer: int | None = None
    status: str = "all"  # all | on_time | late

    @classmethod
    def from_params(cls, params):
        def d(key):
            try:
                return date.fromisoformat(params.get(key, ""))
            except ValueError:
                return None

        c = params.get("customer", "")
        s = params.get("status", "all")
        return cls(q=params.get("q", "").strip(), date_from=d("from"), date_to=d("to"),
                   customer=int(c) if c.isdigit() else None, status=s if s in ("on_time", "late") else "all")


def payment_queryset(f: PaymentFilters):
    qs = Payment.objects.select_related("loan", "loan__customer")
    for term in f.q.split():
        qs = qs.filter(Q(loan__code__icontains=term) | Q(loan__customer__first_name__icontains=term) | Q(loan__customer__last_name__icontains=term))
    if f.date_from:
        qs = qs.filter(paid_on__gte=f.date_from)
    if f.date_to:
        qs = qs.filter(paid_on__lte=f.date_to)
    if f.customer:
        qs = qs.filter(loan__customer_id=f.customer)
    if f.status == "late":
        qs = qs.filter(is_late=True)
    elif f.status == "on_time":
        qs = qs.filter(is_late=False)
    return qs.order_by("-paid_on", "-id")


def payment_summary(qs) -> dict:
    agg = qs.aggregate(n=Count("pk"), total=Sum("amount"), late=Count("pk", filter=Q(is_late=True)))
    return {"count": agg["n"], "total": agg["total"] or ZERO, "late": agg["late"]}


def month_subtotals(qs) -> dict:
    """{(year, month): (count, total)} over the whole filtered set, not just one page."""
    rows = qs.order_by().annotate(m=TruncMonth("paid_on")).values("m").annotate(n=Count("pk"), t=Sum("amount"))
    return {(r["m"].year, r["m"].month): (r["n"], r["t"]) for r in rows}


def on_time_rate(qs=None):
    """Payments not late ÷ all payments, or None when there are none."""
    qs = Payment.objects.all() if qs is None else qs
    agg = qs.aggregate(n=Count("pk"), late=Count("pk", filter=Q(is_late=True)))
    return None if not agg["n"] else Decimal(agg["n"] - agg["late"]) * 100 / agg["n"]
