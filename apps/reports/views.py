import csv
from decimal import Decimal

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from apps.loans import selectors as loan_selectors

from . import selectors


def _f(x):
    return float(x) if isinstance(x, Decimal) else x


def _labels(months):
    return [date_format(m, "M y") for m in months]


def dashboard(request):
    today = timezone.localdate()
    flow = selectors.cashflow(today)
    due = loan_selectors.monthly_due(today)
    charts = {"cashflow": {
        "type": "bar", "money": True, "labels": _labels(flow["months"]),
        "datasets": [{"label": _("Received"), "data": [_f(v) for v in flow["received"]], "color": "primary-container"},
                     {"label": _("Expected"), "data": [_f(v) for v in flow["expected"]], "color": "secondary"}],
    }}
    due_pct = int(due["received_count"] * 100 / due["expected_count"]) if due["expected_count"] else 0
    return render(request, "reports/dashboard.html", {
        "portfolio": selectors.portfolio(), "due": due, "due_pct": due_pct, "charts": charts,
        "due_week": selectors.due_this_week(today), "recent": selectors.recent_payments(),
        "top_customers": selectors.top_customers(),
    })


def _report_charts(period, today):
    months = selectors.chart_months(period, today)
    labels = _labels(months)
    flow = selectors.capital_flow(months)
    status = selectors.payment_status_by_month(months)
    cash = selectors.cash_per_currency()
    return {
        "portfolio": {"type": "line", "money": True, "labels": labels, "datasets": [
            {"label": _("Total portfolio"), "data": [_f(v) for v in selectors.portfolio_history(months, today)], "color": "primary-container"}]},
        "revenue": {"type": "bar", "money": True, "labels": labels, "datasets": [
            {"label": _("Revenue of loans issued"), "data": [_f(v) for v in selectors.revenue_by_month(months)], "color": "secondary"}]},
        "flow": {"type": "bar", "money": True, "labels": labels, "datasets": [
            {"label": _("Disbursed"), "data": [_f(v) for v in flow["disbursed"]], "color": "primary-container"},
            {"label": _("Collected"), "data": [_f(v) for v in flow["collected"]], "color": "secondary"}]},
        "cash": {"type": "doughnut", "money": True, "labels": [f"{c['label']}" for c in cash], "datasets": [
            {"label": _("Value in AZN"), "data": [_f(c["azn_value"]) for c in cash], "colors": ["primary-container", "secondary", "tertiary-container", "outline"]}]},
        "status": {"type": "bar", "money": False, "stacked": True, "labels": labels, "datasets": [
            {"label": _("On time"), "data": status["on_time"], "color": "primary-container"},
            {"label": _("Late"), "data": status["late"], "color": "secondary"}]},
    }


def report_index(request):
    today = timezone.localdate()
    period = selectors.resolve_period(request.GET, today)
    return render(request, "reports/index.html", {
        "period": period, "periods": [(k, l) for k, l in (
            ("this_month", _("This month")), ("last_month", _("Last month")), ("this_year", _("This year")),
            ("all_time", _("All time")), ("custom", _("Custom")))],
        "kpis": selectors.kpis(period), "charts": _report_charts(period, today),
        "heatmap": selectors.heatmap(today), "watchlist": selectors.watchlist(today=today),
        "top_loans": selectors.top_earning_loans(period), "cash": selectors.cash_per_currency(),
    })


def report_export(request):
    period = selectors.resolve_period(request.GET)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="report.csv"'
    response.write("﻿")
    w = csv.writer(response)
    w.writerow([_("Month"), _("Revenue of loans issued"), _("Disbursed"), _("Collected"), _("Payments on time"), _("Payments late")])
    for r in selectors.report_table(period):
        w.writerow([r["month"].strftime("%Y-%m"), r["revenue"], r["disbursed"], r["collected"], r["on_time"], r["late"]])
    return response
