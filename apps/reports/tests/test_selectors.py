from datetime import date, timedelta
from decimal import Decimal

import pytest

from apps.core.dates import add_months
from apps.customers.tests.factories import CustomerFactory
from apps.loans import services as loan_services
from apps.loans.tests.helpers import make_loan, pay, today
from apps.reports import selectors as r
from apps.treasury import services as treasury_services
from apps.treasury.models import CashEntry, ExchangeRate

pytestmark = pytest.mark.django_db
D = Decimal
M0 = r.month_start(today())


def rate(cur, v, on=None):
    ExchangeRate.objects.create(currency=cur, azn_per_unit=D(v), date=on or today(), source="cbar")


def cash(amount, account="LENDING", on=None, kind="adjustment"):
    CashEntry.objects.create(account=account, amount=D(amount), kind=kind, date=on or today())


# ───────── portfolio ─────────
def test_portfolio_adds_up_as_the_spec_says():
    rate("USD", "1.7"); rate("EUR", "2")
    cash("10000")                                                # Available AZN
    loan = make_loan(principal="1000", term=10, monthly="120")   # -1000 cash, remaining 1200
    pay(loan, 1)                                                 # +120 cash, remaining 1080
    treasury_services.add_investment(account="AZN", amount=D("500"))
    treasury_services.add_investment(account="USD", amount=D("100"))
    treasury_services.add_investment(account="EUR", amount=D("50"))
    p = r.portfolio()
    assert p["remaining"] == D("1080") and p["available"] == D("9120")
    assert p["total"] == D("1080") + D("9120") + D("500") + D("170") + D("100")
    assert not p["rates_missing"] and p["active_loans"] == 1


def test_remaining_counts_active_loans_only():
    done = make_loan(term=1); pay(done, 1)
    cancelled = make_loan(); loan_services.cancel_loan(cancelled)
    manual = make_loan(); loan_services.complete_loan(manual)
    active = make_loan(monthly="100", term=3)
    assert r.remaining_balance() == D("300")


def test_portfolio_flags_a_missing_rate_instead_of_guessing():
    treasury_services.add_investment(account="AZN", amount=D("10"))
    treasury_services.add_investment(account="USD", amount=D("100"))
    p = r.portfolio()
    assert p["rates_missing"] and p["total"] == D("10")


def test_negative_pots_reduce_the_total():
    treasury_services.cash_out(account="AZN", amount=D("30"))
    assert r.portfolio()["total"] == D("-30")


def test_empty_portfolio_is_zero():
    assert r.portfolio()["total"] == 0


# ───────── dashboard lists ─────────
def test_due_this_week_includes_overdue_and_next_7_days_only():
    overdue = make_loan(months_ago=2)
    soon = make_loan(start=add_months(today(), -1) + timedelta(days=3))        # first due in 3 days
    later = make_loan(start=add_months(today(), -1) + timedelta(days=20))      # first due in 20 days
    done = make_loan(term=1, months_ago=1); pay(done, 1)
    rows = r.due_this_week()
    assert [x["loan"].code for x in rows] == [overdue.code, soon.code]
    assert [x["status"] for x in rows] == ["overdue", "due_soon"]
    assert rows[0]["no"] == 1 and rows[0]["amount"] == overdue.monthly_payment


def test_due_this_week_follows_the_next_unpaid_installment():
    loan = make_loan(months_ago=2); pay(loan, 1)
    assert r.due_this_week()[0]["no"] == 2


def test_due_this_week_skips_cancelled_and_completed():
    c = make_loan(months_ago=2); loan_services.cancel_loan(c)
    d = make_loan(months_ago=2); loan_services.complete_loan(d)
    assert r.due_this_week() == []


def test_recent_payments_newest_first_and_limited():
    loan = make_loan(term=10, months_ago=9)
    for i in range(8):
        loan_services.record_payment(loan, paid_on=today() - timedelta(days=8 - i))
    rows = r.recent_payments(6)
    assert len(rows) == 6 and rows[0].installment_no == 8


def test_top_customers_by_remaining():
    big, small, none = CustomerFactory(last_name="Big"), CustomerFactory(last_name="Small"), CustomerFactory(last_name="None")
    make_loan(customer=big, monthly="500", term=10)
    make_loan(customer=small, monthly="50", term=10)
    done = make_loan(customer=none, term=1); pay(done, 1)
    assert [c.last_name for c in r.top_customers()] == ["Big", "Small"]
    assert r.top_customers(1)[0].remaining == D("5000")


# ───────── cash flow ─────────
def test_received_and_expected_by_month():
    loan = make_loan(start=add_months(M0, -3), term=4, monthly="100")     # due -2, -1, 0, +1 months
    loan_services.record_payment(loan, paid_on=add_months(M0, -2))
    loan_services.record_payment(loan, amount=D("60"), paid_on=add_months(M0, -1))
    rec, exp = r.received_by_month(), r.expected_by_month()
    assert rec == {add_months(M0, -2): D("100"), add_months(M0, -1): D("60")}
    assert exp[add_months(M0, -2)] == D("100") and exp[add_months(M0, -1)] == D("60")  # paid ones at what was paid
    assert exp[M0] == D("100") and exp[add_months(M0, 1)] == D("100")                  # unpaid while active


def test_expected_ignores_cancelled_and_unpaid_installments_of_closed_loans():
    c = make_loan(); loan_services.cancel_loan(c)
    d = make_loan(); loan_services.complete_loan(d)
    assert dict(r.expected_by_month()) == {}


def test_cashflow_covers_12_months_ending_this_month():
    flow = r.cashflow()
    assert len(flow["months"]) == 12 and flow["months"][-1] == M0 and flow["months"][0] == add_months(M0, -11)
    assert len(flow["received"]) == len(flow["expected"]) == 12


# ───────── periods ─────────
T = date(2026, 1, 15)


def test_resolve_period_variants():
    P = lambda **q: r.resolve_period(q, T)
    assert (P().key, P().start, P().end) == ("this_month", date(2026, 1, 1), date(2026, 1, 31))
    assert (P(period="last_month").start, P(period="last_month").end) == (date(2025, 12, 1), date(2025, 12, 31))
    assert (P(period="this_year").start, P(period="this_year").end) == (date(2026, 1, 1), date(2026, 12, 31))
    a = P(period="all_time"); assert (a.start, a.end) == (None, None)
    c = P(period="custom", **{"from": "2025-03-05", "to": "2025-04-01"}); assert (c.key, c.start, c.end) == ("custom", date(2025, 3, 5), date(2025, 4, 1))


def test_custom_period_swaps_reversed_dates_and_tolerates_junk():
    c = r.resolve_period({"period": "custom", "from": "2025-05-01", "to": "2025-02-01"}, T)
    assert (c.start, c.end) == (date(2025, 2, 1), date(2025, 5, 1))
    assert r.resolve_period({"period": "nonsense"}, T).key == "this_month"
    half = r.resolve_period({"period": "custom", "from": "2025-05-01"}, T)
    assert half.start == date(2025, 5, 1) and half.end is None
    empty = r.resolve_period({"period": "custom", "from": "x"}, T)
    assert empty.key == "custom" and empty.start == date(2026, 1, 1)


def test_february_month_end_and_leap_year():
    assert r.resolve_period({"period": "last_month"}, date(2024, 3, 10)).end == date(2024, 2, 29)


def test_period_contains():
    p = r.Period("x", date(2026, 1, 1), date(2026, 1, 31))
    assert p.contains(date(2026, 1, 31)) and not p.contains(date(2026, 2, 1))
    assert r.Period("all", None, None).contains(date(1999, 1, 1))


def test_chart_months_pad_to_six_and_cap_at_36():
    this = r.resolve_period({}, today())
    assert len(r.chart_months(this)) == 6 and r.chart_months(this)[-1] == M0
    year = r.chart_months(r.Period("y", date(2000, 1, 1), None))
    assert len(year) == 36
    narrow = r.chart_months(r.Period("c", add_months(M0, -9), add_months(M0, -2)))
    assert narrow[-1] == add_months(M0, -2) and len(narrow) == 8


def test_chart_months_all_time_starts_at_first_activity():
    make_loan(start=add_months(M0, -10))
    months = r.chart_months(r.Period("all_time", None, None))
    assert months[0] == add_months(M0, -10) and months[-1] == M0


# ───────── KPIs ─────────
def test_kpis_for_a_period():
    make_loan(principal="1000", term=10, monthly="120")                           # revenue 200, this month
    make_loan(principal="3000", term=20, monthly="200")                           # revenue 1000
    old = make_loan(principal="500", term=5, monthly="110", start=add_months(M0, -3))  # outside
    gone = make_loan(principal="900", term=3, monthly="400"); loan_services.cancel_loan(gone)
    pay(old, 2)
    this = r.resolve_period({})
    k = r.kpis(this)
    assert k["revenue"] == D("1200") and k["loans_count"] == 2
    assert k["avg_loan"] == D("2000") and k["avg_term"] == D("15")
    assert r.kpis(r.Period("all", None, None))["revenue"] == D("1200") + D("50")


def test_on_time_rate_uses_payments_in_the_period():
    loan = make_loan(term=6, months_ago=3)
    loan_services.record_payment(loan, paid_on=today())
    loan_services.record_payment(loan, paid_on=today(), is_late=True)
    loan_services.record_payment(loan, paid_on=add_months(M0, -2), is_late=True)   # other period
    k = r.kpis(r.resolve_period({}))
    assert k["on_time_rate"] == D("50") and k["payments_count"] == 2


def test_kpis_are_empty_not_crashing_with_no_data():
    k = r.kpis(r.resolve_period({}))
    assert k["on_time_rate"] is None and k["avg_loan"] is None and k["avg_term"] is None
    assert k["revenue"] == 0 and k["net_invested"] == 0


def test_net_invested_converts_foreign_pots_at_the_day_rate():
    rate("USD", "1.7")
    treasury_services.add_investment(account="AZN", amount=D("1000"))
    treasury_services.add_investment(account="USD", amount=D("100"))
    treasury_services.cash_out(account="AZN", amount=D("300"))
    cash("5000", kind="adjustment")                                       # not an investment
    total, missing = r.net_invested(r.resolve_period({}))
    assert total == D("1000") + D("170") - D("300") and not missing


def test_net_invested_flags_a_missing_rate():
    treasury_services.add_investment(account="USD", amount=D("100"))
    assert r.net_invested(r.resolve_period({})) == (D("0"), True)


# ───────── report series ─────────
def test_revenue_flow_and_status_series():
    months = [add_months(M0, -2), add_months(M0, -1), M0]
    make_loan(principal="1000", term=10, monthly="120", start=add_months(M0, -2))
    make_loan(principal="500", term=5, monthly="110", start=M0)
    loan = make_loan(principal="400", term=4, monthly="110", start=add_months(M0, -1))
    loan_services.record_payment(loan, paid_on=add_months(M0, -1))
    loan_services.record_payment(loan, paid_on=M0, is_late=True)
    assert r.revenue_by_month(months) == [D("200"), D("40"), D("50")]
    flow = r.capital_flow(months)
    assert flow["disbursed"] == [D("1000"), D("400"), D("500")] and flow["collected"] == [D("0"), D("110"), D("110")]
    assert r.payment_status_by_month(months) == {"on_time": [0, 1, 0], "late": [0, 0, 1]}


def test_series_skip_cancelled_loans():
    c = make_loan(start=M0); loan_services.cancel_loan(c)
    assert r.revenue_by_month([M0]) == [D("0")] and r.capital_flow([M0])["disbursed"] == [D("0")]


def test_portfolio_history_changes_only_when_money_is_earned_or_added():
    months = [add_months(M0, -3), add_months(M0, -2), add_months(M0, -1), M0]
    cash("10000", on=add_months(M0, -3))
    loan = make_loan(principal="1000", term=10, monthly="120", start=add_months(M0, -2))  # revenue 200
    loan_services.record_payment(loan, paid_on=add_months(M0, -1))                       # swaps remaining for cash
    h = r.portfolio_history(months)
    assert h == [D("10000"), D("10200"), D("10200"), D("10200")]


def test_portfolio_history_drops_a_manually_completed_loan_from_its_completion_month():
    months = [add_months(M0, -2), add_months(M0, -1), M0]
    cash("5000", on=add_months(M0, -2))
    loan = make_loan(principal="1000", term=10, monthly="120", start=add_months(M0, -2))
    loan_services.complete_loan(loan, on=M0)
    h = r.portfolio_history(months)
    assert h[0] == D("5200") and h[1] == D("5200") and h[2] == D("4000")  # remaining 1200 vanishes, 1000 stays lent out


def test_portfolio_history_values_reserves_at_the_rate_of_the_day():
    rate("USD", "1.5", add_months(M0, -2)); rate("USD", "2", M0)
    cash("100", account="USD", on=add_months(M0, -2))
    h = r.portfolio_history([add_months(M0, -2), add_months(M0, -1), M0])
    assert h == [D("150"), D("150"), D("200")]


def test_cash_per_currency_lists_four_pots():
    rate("USD", "1.7"); treasury_services.add_investment(account="USD", amount=D("10"))
    rows = {c["account"]: c for c in r.cash_per_currency()}
    assert list(rows) == ["LENDING", "AZN", "USD", "EUR"] and rows["USD"]["azn_value"] == D("17.0")


def test_heatmap_counts_payments_and_new_loans_per_day():
    loan = make_loan(term=6, months_ago=3)
    loan_services.record_payment(loan, paid_on=today())
    loan_services.record_payment(loan, paid_on=today())
    make_loan(start=today() - timedelta(days=5))
    loan_services.record_payment(make_loan(term=3, start=today() - timedelta(days=40)), paid_on=today() - timedelta(days=40))  # outside
    cells = r.heatmap()
    assert len(cells) == 28 and cells[-1]["date"] == today() and cells[0]["date"] == today() - timedelta(days=27)
    assert cells[-1]["count"] == 2
    by = {c["date"]: c for c in cells}
    assert by[today() - timedelta(days=5)]["count"] == 1
    assert max(c["level"] for c in cells) == 4 and min(c["level"] for c in cells) == 0


def test_heatmap_with_no_activity_is_all_level_zero():
    assert {c["level"] for c in r.heatmap()} == {0}


def test_watchlist_orders_by_days_late():
    a = make_loan(months_ago=1, monthly="100")
    b = make_loan(months_ago=3, monthly="100")
    ok = make_loan()
    rows = r.watchlist()
    assert [x["loan"].code for x in rows] == [b.code, a.code]
    assert rows[0]["overdue_months"] == 3 and rows[0]["past_due"] == D("300") and rows[0]["days_late"] > rows[1]["days_late"]


def test_watchlist_includes_loans_with_late_payments_even_if_caught_up():
    loan = make_loan(months_ago=1); pay(loan, 1, is_late=True)
    row = r.watchlist()[0]
    assert row["loan"].code == loan.code and row["past_due"] == 0 and row["late_payments"] == 1


def test_top_earning_loans_by_revenue_within_the_period():
    small = make_loan(principal="1000", term=10, monthly="110")
    big = make_loan(principal="1000", term=10, monthly="150")
    old = make_loan(principal="1000", term=10, monthly="300", start=add_months(M0, -4))
    assert [l.code for l in r.top_earning_loans(r.resolve_period({}))] == [big.code, small.code]
    assert r.top_earning_loans(r.Period("all", None, None), 1)[0].code == old.code


def test_report_table_rows():
    make_loan(principal="1000", term=10, monthly="120")
    rows = r.report_table(r.resolve_period({}))
    assert len(rows) == 6 and rows[-1]["month"] == M0 and rows[-1]["revenue"] == D("200") and rows[-1]["disbursed"] == D("1000")
