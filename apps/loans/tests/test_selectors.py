from datetime import timedelta
from decimal import Decimal

import pytest

from apps.core.dates import add_months
from apps.customers import selectors as cs
from apps.customers.tests.factories import CustomerFactory
from apps.loans import selectors, services
from apps.loans.models import Payment

from .helpers import make_loan, pay, today

pytestmark = pytest.mark.django_db
D = Decimal
F = selectors.LoanFilters


def codes(**kw):
    loans, _ = selectors.loan_list(F(**kw))
    return [l.code for l in loans]


def test_tabs_use_the_single_health_rule():
    active = make_loan()
    delayed = make_loan(months_ago=2)
    done = make_loan(term=1, months_ago=1)
    pay(done, 1)
    cancelled = make_loan()
    services.cancel_loan(cancelled)
    _, counts = selectors.loan_list(F())
    assert counts == {"all": 4, "active": 1, "delayed": 1, "completed": 1}
    assert codes(tab="active") == [active.code]
    assert codes(tab="delayed") == [delayed.code]
    assert codes(tab="completed") == [done.code]
    assert cancelled.code in codes(tab="all")


def test_list_and_detail_agree_on_health():
    make_loan(months_ago=2)
    loans, _ = selectors.loan_list(F())
    assert loans[0].health == services.loan_health(loans[0]) == "delayed"


def test_search_customer_filter_year_sort():
    a = make_loan(customer=CustomerFactory(first_name="Aysel", last_name="Zeynalova"), principal="500")
    b = make_loan(customer=CustomerFactory(first_name="Rashad", last_name="Aliyev"), principal="900", start=today().replace(year=today().year - 1))
    assert codes(q="zeyn") == [a.code]
    assert codes(q=b.code.lower()) == [b.code]
    assert codes(customer=b.customer_id) == [b.code]
    assert codes(year=today().year - 1) == [b.code]
    assert codes(sort="principal") == [b.code, a.code]
    assert codes(sort="code") == sorted([a.code, b.code])


def test_filter_params_fall_back():
    f = F.from_params({"status": "x", "sort": "x", "customer": "abc", "year": "2025"})
    assert (f.tab, f.sort, f.customer, f.year) == ("all", "newest", None, 2025)


def test_paid_and_remaining_annotations_do_not_double_count():
    loan = make_loan(term=4, monthly="100", months_ago=2)
    pay(loan, 2, is_late=True)
    (row,), _ = selectors.loan_list(F())
    assert (row.paid_count, row.paid_amount, row.late_count, row.remaining) == (2, D("200"), 2, D("200"))


def test_monthly_due_counts_expected_vs_received():
    a = make_loan(start=add_months(today(), -1), term=3, monthly="100")   # first due this month
    b = make_loan(start=add_months(today(), -1), term=3, monthly="50")
    pay(a, 1)
    due = selectors.monthly_due()
    assert (due["expected_count"], due["received_count"]) == (2, 1)
    assert (due["expected_amount"], due["received_amount"]) == (D("150"), D("100"))


def test_monthly_due_ignores_cancelled_and_manually_completed_unpaid():
    a = make_loan(start=add_months(today(), -1), term=3)
    b = make_loan(start=add_months(today(), -1), term=3)
    services.cancel_loan(a)
    services.complete_loan(b)
    assert selectors.monthly_due()["expected_count"] == 0


def test_loan_stats():
    make_loan(principal="1000", term=10, monthly="120")   # 20% markup
    make_loan(principal="1000", term=10, monthly="110", months_ago=2)  # 10%, delayed
    s = selectors.loan_stats()
    assert s["active_count"] == 2 and s["delayed_count"] == 1
    assert s["avg_markup"] == D("15") and s["active_remaining"] == D("2300")


# ───────── payments ─────────
def test_payment_filters_and_summary():
    a = make_loan(customer=CustomerFactory(last_name="Aliyev"), months_ago=3, term=6)
    b = make_loan(customer=CustomerFactory(last_name="Hasanov"), term=6)
    pay(a, 2)
    services.record_payment(a, is_late=True, paid_on=today() - timedelta(days=40))
    pay(b, 1)
    P = selectors.PaymentFilters
    qs = lambda **kw: selectors.payment_queryset(P(**kw))
    assert qs().count() == 4
    assert qs(status="late").count() == 1 and qs(status="on_time").count() == 3
    assert qs(q="hasan").count() == 1 and qs(q=a.code).count() == 3
    assert qs(customer=b.customer_id).count() == 1
    assert qs(date_from=today() - timedelta(days=1)).count() == 3
    assert qs(date_to=today() - timedelta(days=30)).count() == 1
    s = selectors.payment_summary(qs())
    assert (s["count"], s["late"], s["total"]) == (4, 1, D("480"))


def test_payment_filter_params():
    f = selectors.PaymentFilters.from_params({"from": "2025-01-05", "to": "junk", "customer": "7", "status": "late"})
    assert (str(f.date_from), f.date_to, f.customer, f.status) == ("2025-01-05", None, 7, "late")


def test_month_subtotals_cover_the_whole_set():
    loan = make_loan(term=6, months_ago=3)
    services.record_payment(loan, paid_on=today() - timedelta(days=45))
    pay(loan, 2)
    sub = selectors.month_subtotals(selectors.payment_queryset(selectors.PaymentFilters()))
    assert sum(n for n, _ in sub.values()) == 3 and sum(t for _, t in sub.values()) == D("360")


def test_on_time_rate():
    assert selectors.on_time_rate() is None
    loan = make_loan(term=4, months_ago=4)
    pay(loan, 3)
    services.record_payment(loan, is_late=True)
    assert selectors.on_time_rate() == D("75")


# ───────── customer figures now come from loans ─────────
def stats(customer):
    return cs.customer_detail(customer.pk)


def test_customer_aggregates():
    c = CustomerFactory()
    a = make_loan(customer=c, principal="1000", term=10, monthly="120")
    b = make_loan(customer=c, principal="500", term=5, monthly="110")
    pay(a, 2)
    pay(b, 1)
    s = stats(c)
    assert s.loans_count == 2 and s.active_loans == 2
    assert s.total_loaned == D("1500") and s.total_paid == D("350")
    assert s.remaining == D("1200") + D("550") - D("350")
    assert s.monthly_active == D("230")
    assert s.revenue == D("200") + D("50")


def test_customer_aggregates_ignore_other_customers_and_do_not_multiply_rows():
    c, other = CustomerFactory(), CustomerFactory()
    a = make_loan(customer=c, monthly="100", term=10)
    pay(a, 3)
    pay(make_loan(customer=other), 2)
    s = stats(c)
    assert s.total_loaned == D("1000") and s.total_paid == D("300") and s.active_loans == 1


def test_cancelled_loans_leave_loaned_remaining_but_received_money_stays_paid():
    c = CustomerFactory()
    loan = make_loan(customer=c)
    pay(loan, 2)
    services.cancel_loan(loan)
    s = stats(c)
    assert (s.total_loaned, s.remaining, s.monthly_active, s.active_loans, s.loans_count) == (0, 0, 0, 0, 0)
    assert s.total_paid == D("240")


def test_customer_tabs_and_reliability():
    ok, late, done, none = (CustomerFactory() for _ in range(4))
    make_loan(customer=ok)
    make_loan(customer=late, months_ago=2)
    d = make_loan(customer=done, term=1, months_ago=1)
    pay(d, 1)
    _, counts = cs.customer_list(cs.Filters())
    assert counts == {"all": 4, "active": 2, "delayed": 1, "paid_off": 1, "none": 1}
    assert cs.reliability(stats(ok)) == "reliable"
    assert cs.reliability(stats(late)) == "delays"
    assert cs.reliability(stats(none)) is None


def test_late_payment_makes_customer_has_delays_even_after_completion():
    c = CustomerFactory()
    loan = make_loan(customer=c, term=1, months_ago=1)
    pay(loan, 1, is_late=True)
    assert cs.reliability(stats(c)) == "delays"


def test_customer_summary_uses_loans():
    c = CustomerFactory()
    loan = make_loan(customer=c, monthly="100", term=4, months_ago=2)
    pay(loan, 1)
    s = cs.summary()
    assert s["active"] == 1 and s["inflow"] == D("100") and s["collection_rate"] == D("100")


def test_customer_timeline_and_loans_tab():
    c = CustomerFactory()
    loan = make_loan(customer=c, term=1, months_ago=1)
    pay(loan, 1, is_late=True)
    kinds = [e["kind"] for e in cs.customer_timeline(c)]
    assert set(kinds) == {"created", "late", "completed"}
    assert [l.code for l in cs.customer_loans(c, "completed")] == [loan.code]
    assert cs.customer_loans(c, "active") == []
