import csv
import io
import json
import re
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.core.dates import add_months
from apps.customers.tests.factories import CustomerFactory
from apps.loans import services as loan_services
from apps.loans.tests.helpers import make_loan, pay, today
from apps.treasury import services as treasury_services

pytestmark = pytest.mark.django_db
D = Decimal


def chart_data(response):
    html = response.content.decode()
    return json.loads(re.search(r'<script id="chart-data" type="application/json">(.*?)</script>', html, re.S).group(1))


def test_pages_redirect_when_logged_out(client):
    for url in [reverse("dashboard"), reverse("reports:index"), reverse("reports:export")]:
        r = client.get(url)
        assert r.status_code == 302 and r["Location"].startswith("/login/"), url


def test_pages_render_empty(logged_in):
    for url in [reverse("dashboard"), reverse("reports:index"), reverse("reports:export")]:
        assert logged_in.get(url).status_code == 200, url


def test_pages_render_with_data(logged_in):
    loan = make_loan(months_ago=3, term=6, customer=CustomerFactory(last_name="Karimov")); pay(loan, 2)
    make_loan(months_ago=2)
    treasury_services.add_investment(account="USD", amount=D("100"))
    for url in [reverse("dashboard"), reverse("reports:index"), reverse("reports:index") + "?period=all_time",
                reverse("reports:index") + "?period=this_year", reverse("reports:index") + "?period=last_month"]:
        assert logged_in.get(url).status_code == 200, url


# ───────── dashboard ─────────
def test_dashboard_kpis(logged_in):
    from apps.treasury.models import CashEntry
    CashEntry.objects.create(account="LENDING", amount=D("10000"), kind="adjustment", date=today())
    loan = make_loan(principal="1000", term=10, monthly="120", start=add_months(today(), -1))
    pay(loan, 1)
    html = logged_in.get(reverse("dashboard")).content.decode()
    assert "₼ 1,080" in html                      # remaining balance
    assert "₼ 9,120" in html                      # available AZN
    assert "₼ 10,200" in html                     # total portfolio
    assert "1 of 1 received" in html and "Across 1 active loans" in html


def test_dashboard_due_this_week_has_pay_button_and_status(logged_in):
    loan = make_loan(months_ago=2, customer=CustomerFactory(last_name="Overdue"))
    html = logged_in.get(reverse("dashboard")).content.decode()
    assert "Overdue" in html and f"?loan={loan.code}" in html


def test_dashboard_quick_actions(logged_in):
    html = logged_in.get(reverse("dashboard")).content.decode()
    for text in ["New loan", "Record payment", "Add investment", "Cash out", "Transfer", "Refresh rates"]:
        assert text in html
    assert reverse("treasury:refresh_rates") in html


def test_dashboard_recent_payments_and_top_customers(logged_in):
    loan = make_loan(months_ago=3, term=6, customer=CustomerFactory(first_name="Aysel", last_name="Karimova")); pay(loan, 1, is_late=True)
    html = logged_in.get(reverse("dashboard")).content.decode()
    assert html.count("Aysel Karimova") >= 2 and "Paid late" in html


def test_dashboard_empty_states(logged_in):
    html = logged_in.get(reverse("dashboard")).content.decode()
    assert "Nothing is due in the next 7 days." in html and "No payments yet." in html and "No loans yet. Create your first loan." in html


def test_dashboard_chart_payload(logged_in):
    loan = make_loan(start=add_months(today(), -2), term=4, monthly="100"); pay(loan, 1)
    data = chart_data(logged_in.get(reverse("dashboard")))["cashflow"]
    assert data["type"] == "bar" and len(data["labels"]) == 12
    assert [d["label"] for d in data["datasets"]] == ["Received", "Expected"]
    assert [d["color"] for d in data["datasets"]] == ["primary-container", "secondary"]   # orange, then purple
    assert data["datasets"][0]["data"][-1] == 100.0


def test_dashboard_warns_about_missing_rate(logged_in):
    treasury_services.add_investment(account="USD", amount=D("100"))
    assert "rate is missing" in logged_in.get(reverse("dashboard")).content.decode()


def test_dashboard_negative_reserve_shown_red(logged_in):
    treasury_services.cash_out(account="EUR", amount=D("5"))
    assert "€ −5" in logged_in.get(reverse("dashboard")).content.decode()


# ───────── reports ─────────
def test_report_kpi_cards(logged_in):
    make_loan(principal="1000", term=10, monthly="120")
    loan = make_loan(principal="500", term=5, monthly="110", months_ago=0); pay(loan, 1)
    html = logged_in.get(reverse("reports:index")).content.decode()
    assert "₼ 250" in html and "2 loans issued" in html            # revenue 200 + 50
    assert "100.0%" in html and "1 payments" in html               # on-time rate
    assert "₼ 750" in html and "9.0 mo" not in html                 # average loan size
    assert "7.5 mo" in html                                         # average term


def test_report_period_tabs_and_custom_range(logged_in):
    make_loan(principal="1000", term=10, monthly="120", start=add_months(today(), -5))
    this = logged_in.get(reverse("reports:index")).content.decode()
    assert "0 loans issued" in this
    allt = logged_in.get(reverse("reports:index"), {"period": "all_time"}).content.decode()
    assert "1 loans issued" in allt and "Everything on record" in allt
    start = add_months(today(), -6).isoformat()
    cust = logged_in.get(reverse("reports:index"), {"period": "custom", "from": start, "to": today().isoformat()})
    assert "1 loans issued" in cust.content.decode() and cust.context["period"].key == "custom"


def test_report_chart_payloads(logged_in):
    loan = make_loan(start=add_months(today(), -2), term=4, monthly="100", principal="300"); pay(loan, 1, is_late=True)
    treasury_services.add_investment(account="AZN", amount=D("50"))
    data = chart_data(logged_in.get(reverse("reports:index")))
    assert set(data) == {"portfolio", "revenue", "flow", "cash", "status"}
    assert data["portfolio"]["type"] == "line" and data["cash"]["type"] == "doughnut" and data["status"]["stacked"] is True
    assert all(len(d["data"]) == len(data["portfolio"]["labels"]) for k in ("portfolio", "revenue", "flow", "status") for d in data[k]["datasets"])
    assert [d["label"] for d in data["flow"]["datasets"]] == ["Disbursed", "Collected"]
    assert data["cash"]["datasets"][0]["colors"][:3] == ["primary-container", "secondary", "tertiary-container"]  # orange, purple, gold
    assert data["status"]["datasets"][1]["data"][-1] == 1  # one late payment this month


def test_report_watchlist_and_top_loans(logged_in):
    make_loan(months_ago=2, customer=CustomerFactory(last_name="Latecomer"))
    html = logged_in.get(reverse("reports:index"), {"period": "this_year"}).content.decode()
    assert "Latecomer" in html and "1 loan in arrears" in html and "days late" in html


def test_report_empty_watchlist_message(logged_in):
    assert "No delayed loans. Everything is on track." in logged_in.get(reverse("reports:index")).content.decode()


def test_report_heatmap_has_28_cells(logged_in):
    html = logged_in.get(reverse("reports:index")).content.decode()
    assert html.count("aspect-square") == 28


def test_report_export_csv(logged_in):
    make_loan(principal="1000", term=10, monthly="120")
    r = logged_in.get(reverse("reports:export"), {"period": "this_month"})
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert r["Content-Type"].startswith("text/csv") and rows[0][0] == "Month"
    assert len(rows) == 7 and rows[-1][0] == today().strftime("%Y-%m") and rows[-1][1] == "200.00" and rows[-1][2] == "1000.00"


def test_report_assets_are_local_not_cdn(logged_in):
    html = logged_in.get(reverse("reports:index")).content.decode()
    assert "/static/vendor/chart.umd.min.js" in html and "/static/js/charts.js" in html and "cdn" not in html.lower().replace("cdnjs", "")
