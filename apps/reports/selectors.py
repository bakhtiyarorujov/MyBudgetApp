"""Dashboard and report queries. Read-only; no models. Loan rules come from loans.services / loans.selectors."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.core.dates import add_months
from apps.customers import selectors as customer_selectors
from apps.loans import selectors as loan_selectors, services as loan_services
from apps.loans.models import Loan, Payment
from apps.treasury import selectors as treasury
from apps.treasury.models import CashEntry

ZERO = Decimal("0.00")
MAX_CHART_MONTHS = 36
MIN_CHART_MONTHS = 6


def month_start(d: date) -> date:
    return d.replace(day=1)


def month_range(first: date, last: date) -> list[date]:
    out, cur = [], month_start(first)
    while cur <= month_start(last):
        out.append(cur)
        cur = add_months(cur, 1)
    return out


# ───────────────────────── portfolio ─────────────────────────
def remaining_balance() -> Decimal:
    """Sum of remaining on active loans."""
    return sum((l.remaining for l in loan_selectors.loans_with_stats(Loan.objects.filter(status=Loan.Status.ACTIVE))), ZERO)


def portfolio() -> dict:
    """Total portfolio (AZN) = remaining balance + Available AZN + AZN reserve + USD × rate + EUR × rate."""
    bal = treasury.balances()
    remaining = remaining_balance()
    reserves = treasury.reserves_in_azn()
    rates_missing = reserves is None
    if rates_missing:  # a foreign pot has money but no rate yet: count only the AZN pots and say so
        reserves = bal["AZN"]
    return {
        "remaining": remaining, "available": bal["LENDING"], "reserves_azn": reserves, "rates_missing": rates_missing,
        "total": remaining + bal["LENDING"] + reserves,
        "reserve_chips": [{"currency": c, "account": a, "balance": bal[a]} for c, a in (("AZN", "AZN"), ("USD", "USD"), ("EUR", "EUR"))],
        "active_loans": Loan.objects.filter(status=Loan.Status.ACTIVE).count(),
    }


# ───────────────────────── dashboard lists ─────────────────────────
def due_this_week(today: date | None = None, limit: int = 8) -> list[dict]:
    """Unpaid installments that are overdue or due within 7 days, most urgent first."""
    today = today or timezone.localdate()
    horizon = today + timedelta(days=loan_services.DUE_SOON_DAYS)
    rows = []
    for loan in Loan.objects.filter(status=Loan.Status.ACTIVE).select_related("customer").prefetch_related("payments"):
        n = loan.paid_count + 1
        if n > loan.term_months:
            continue
        due = loan.due_date(n)
        if due <= horizon:
            status = loan_services.installment_status(due=due, paid=False, late=False, loan_active=True, today=today)
            rows.append({"loan": loan, "no": n, "due": due, "amount": loan.monthly_payment, "status": status})
    rows.sort(key=lambda r: (r["due"], r["loan"].code))
    return rows[:limit]


def recent_payments(limit: int = 6):
    return list(Payment.objects.select_related("loan", "loan__customer").order_by("-paid_on", "-id")[:limit])


def top_customers(limit: int = 5):
    qs = customer_selectors.base_queryset().filter(remaining__gt=0).order_by("-remaining", "last_name")[:limit]
    return list(qs)


# ───────────────────────── monthly series ─────────────────────────
def received_by_month() -> dict[date, Decimal]:
    rows = Payment.objects.order_by().annotate(m=TruncMonth("paid_on")).values("m").annotate(t=Sum("amount"))
    return {r["m"]: r["t"] for r in rows}


def expected_by_month() -> dict[date, Decimal]:
    """Installments by the month they fall due: paid ones at what was paid, unpaid ones at the monthly
    payment while the loan is active."""
    out = defaultdict(lambda: ZERO)
    for loan in Loan.objects.exclude(status=Loan.Status.CANCELLED).prefetch_related("payments"):
        paid = {p.installment_no: p for p in loan.payments.all()}
        for n in range(1, loan.term_months + 1):
            p = paid.get(n)
            if p is None and loan.status != Loan.Status.ACTIVE:
                continue
            due = p.due_date if p else loan.due_date(n)
            out[month_start(due)] += p.amount if p else loan.monthly_payment
    return out


def cashflow(today: date | None = None, months: int = 12) -> dict:
    """Dashboard chart: received vs expected for the last N months (ending this month)."""
    today = today or timezone.localdate()
    keys = month_range(add_months(month_start(today), -(months - 1)), today)
    rec, exp = received_by_month(), expected_by_month()
    return {"months": keys, "received": [rec.get(k, ZERO) for k in keys], "expected": [exp.get(k, ZERO) for k in keys]}


# ───────────────────────── report periods ─────────────────────────
PERIODS = ["this_month", "last_month", "this_year", "all_time", "custom"]


@dataclass
class Period:
    key: str
    start: date | None
    end: date | None

    def contains(self, d: date) -> bool:
        return (self.start is None or d >= self.start) and (self.end is None or d <= self.end)

    def filter(self, qs, field: str):
        if self.start:
            qs = qs.filter(**{f"{field}__gte": self.start})
        if self.end:
            qs = qs.filter(**{f"{field}__lte": self.end})
        return qs


def _month_end(d: date) -> date:
    return add_months(month_start(d), 1) - timedelta(days=1)


def resolve_period(params, today: date | None = None) -> Period:
    today = today or timezone.localdate()
    key = params.get("period", "this_month")
    if key == "last_month":
        first = add_months(month_start(today), -1)
        return Period("last_month", first, _month_end(first))
    if key == "this_year":
        return Period("this_year", date(today.year, 1, 1), date(today.year, 12, 31))
    if key == "all_time":
        return Period("all_time", None, None)
    if key == "custom":
        def d(k):
            try:
                return date.fromisoformat(params.get(k, ""))
            except ValueError:
                return None
        start, end = d("from"), d("to")
        if start and end and start > end:
            start, end = end, start
        if start or end:
            return Period("custom", start, end)
        return Period("custom", month_start(today), _month_end(today))  # nothing typed yet: start from this month
    return Period("this_month", month_start(today), _month_end(today))


def chart_months(period: Period, today: date | None = None) -> list[date]:
    """Months shown on the time charts: the period's months, padded to at least 6 and capped at 36."""
    today = today or timezone.localdate()
    end = month_start(min(period.end, today) if period.end else today)
    if period.start:
        start = month_start(period.start)
    else:
        firsts = [Loan.objects.order_by("start_date").values_list("start_date", flat=True).first(),
                  Payment.objects.order_by("paid_on").values_list("paid_on", flat=True).first(),
                  CashEntry.objects.order_by("date").values_list("date", flat=True).first()]
        firsts = [f for f in firsts if f]
        start = month_start(min(firsts)) if firsts else end
    start = min(start, add_months(end, -(MIN_CHART_MONTHS - 1)))
    start = max(start, add_months(end, -(MAX_CHART_MONTHS - 1)))
    return month_range(start, end)


# ───────────────────────── report numbers ─────────────────────────
def _loans_in(period: Period):
    return period.filter(Loan.objects.exclude(status=Loan.Status.CANCELLED), "start_date")


def kpis(period: Period) -> dict:
    loans = list(_loans_in(period))
    pays = period.filter(Payment.objects.all(), "paid_on")
    agg = pays.aggregate(n=Count("pk"), late=Count("pk", filter=Q(is_late=True)))
    net, missing = net_invested(period)
    return {
        "portfolio": portfolio(),
        "revenue": sum((l.revenue for l in loans), ZERO),
        "loans_count": len(loans),
        "on_time_rate": None if not agg["n"] else Decimal(agg["n"] - agg["late"]) * 100 / agg["n"],
        "payments_count": agg["n"],
        "net_invested": net, "net_invested_rates_missing": missing,
        "avg_loan": (sum((l.principal for l in loans), ZERO) / len(loans)) if loans else None,
        "avg_term": (Decimal(sum(l.term_months for l in loans)) / len(loans)) if loans else None,
    }


def net_invested(period: Period) -> tuple[Decimal, bool]:
    """Investments minus cash outs in the period, foreign currencies converted at the rate on that day."""
    qs = period.filter(CashEntry.objects.filter(kind__in=[CashEntry.Kind.INVESTMENT, CashEntry.Kind.CASH_OUT]), "date")
    total, missing = ZERO, False
    for e in qs:
        rate = treasury.rate_as_of({"AZN": "AZN", "USD": "USD", "EUR": "EUR"}[e.account], e.date)
        if rate is None:
            missing = True
            continue
        total += e.amount * rate
    return total, missing


def revenue_by_month(months: list[date]) -> list[Decimal]:
    """Revenue (total repayable − principal) of loans started in each month."""
    out = defaultdict(lambda: ZERO)
    for l in Loan.objects.exclude(status=Loan.Status.CANCELLED).filter(start_date__gte=months[0]):
        out[month_start(l.start_date)] += l.revenue
    return [out[m] for m in months]


def capital_flow(months: list[date]) -> dict:
    disbursed = defaultdict(lambda: ZERO)
    for l in Loan.objects.exclude(status=Loan.Status.CANCELLED).filter(start_date__gte=months[0]):
        disbursed[month_start(l.start_date)] += l.principal
    rec = received_by_month()
    return {"disbursed": [disbursed[m] for m in months], "collected": [rec.get(m, ZERO) for m in months]}


def payment_status_by_month(months: list[date]) -> dict:
    rows = (Payment.objects.filter(paid_on__gte=months[0]).order_by().annotate(m=TruncMonth("paid_on")).values("m")
            .annotate(late=Count("pk", filter=Q(is_late=True)), ok=Count("pk", filter=Q(is_late=False))))
    by = {r["m"]: r for r in rows}
    return {"on_time": [by[m]["ok"] if m in by else 0 for m in months], "late": [by[m]["late"] if m in by else 0 for m in months]}


def portfolio_history(months: list[date], today: date | None = None) -> list[Decimal]:
    """Portfolio at each month end: remaining on loans + ledger cash (AZN pots exact, USD/EUR at that day's rate)."""
    today = today or timezone.localdate()
    ends = [min(_month_end(m), today) for m in months]
    loans = list(Loan.objects.exclude(status=Loan.Status.CANCELLED).prefetch_related("payments"))
    entries = list(CashEntry.objects.order_by("date").values_list("account", "amount", "date"))
    out = []
    for end in ends:
        remaining = ZERO
        for l in loans:
            if l.start_date > end or (l.status == Loan.Status.COMPLETED and l.completed_at and l.completed_at <= end):
                continue
            paid = sum((p.amount for p in l.payments.all() if p.paid_on <= end), ZERO)
            remaining += l.total_repayable - paid
        cash = defaultdict(lambda: ZERO)
        for account, amount, d in entries:
            if d <= end:
                cash[account] += amount
        total = remaining + cash["LENDING"] + cash["AZN"]
        for cur in ("USD", "EUR"):
            if cash[cur]:
                rate = treasury.rate_as_of(cur, end)
                total += cash[cur] * rate if rate else ZERO
        out.append(total)
    return out


def cash_per_currency() -> list[dict]:
    return [{"label": p["label"], "currency": p["currency"], "balance": p["balance"],
             "azn_value": p["azn_value"] if p["azn_value"] is not None else ZERO, "account": p["account"]}
            for p in treasury.pots()]


def heatmap(today: date | None = None, days: int = 28) -> list[dict]:
    """Payments received plus loans issued per day for the last 28 days."""
    today = today or timezone.localdate()
    start = today - timedelta(days=days - 1)
    counts = defaultdict(int)
    for d in Payment.objects.filter(paid_on__gte=start, paid_on__lte=today).values_list("paid_on", flat=True):
        counts[d] += 1
    for d in Loan.objects.exclude(status=Loan.Status.CANCELLED).filter(start_date__gte=start, start_date__lte=today).values_list("start_date", flat=True):
        counts[d] += 1
    top = max(counts.values(), default=0)
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        n = counts[d]
        level = 0 if not n else max(1, -(-n * 4 // top))
        out.append({"date": d, "count": n, "level": level})
    return out


def watchlist(limit: int = 10, today: date | None = None) -> list[dict]:
    """Delayed loans, the most overdue first."""
    today = today or timezone.localdate()
    ids = loan_selectors.delayed_loan_ids()
    rows = []
    for l in loan_selectors.loans_with_stats(Loan.objects.filter(pk__in=ids)):
        months = loan_services.overdue_months(l, today)
        oldest = l.due_date(l.paid_count + 1) if months else None
        rows.append({"loan": l, "overdue_months": months, "days_late": (today - oldest).days if oldest else 0,
                     "past_due": l.monthly_payment * months, "late_payments": l.late_count})
    rows.sort(key=lambda r: (-r["days_late"], -r["late_payments"], r["loan"].code))
    return rows[:limit]


def top_earning_loans(period: Period, limit: int = 5):
    loans = list(_loans_in(period).select_related("customer"))
    loans.sort(key=lambda l: (-l.revenue, l.code))
    return loans[:limit]


def report_table(period: Period, today: date | None = None) -> list[dict]:
    """Per-month rows used by the CSV export."""
    months = chart_months(period, today)
    rev, flow, status = revenue_by_month(months), capital_flow(months), payment_status_by_month(months)
    return [{"month": m, "revenue": rev[i], "disbursed": flow["disbursed"][i], "collected": flow["collected"][i],
             "on_time": status["on_time"][i], "late": status["late"][i]} for i, m in enumerate(months)]
