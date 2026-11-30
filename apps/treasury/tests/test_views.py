from decimal import Decimal

import pytest
from django.urls import reverse

from apps.loans.tests.helpers import make_loan, pay, today
from apps.treasury import rates, selectors as sel, services
from apps.treasury.models import CashEntry, ExchangeRate, Transfer

pytestmark = pytest.mark.django_db
D = Decimal
HX = {"HX-Request": "true"}


def usd_rate(v="1.7"):
    ExchangeRate.objects.create(currency="USD", azn_per_unit=D(v), date=today(), source="cbar")


def test_pages_redirect_when_logged_out(client):
    for name in ["treasury:index", "treasury:investment", "treasury:cash_out", "treasury:transfer"]:
        r = client.get(reverse(name))
        assert r.status_code == 302 and r["Location"].startswith("/login/"), name
    for name in ["treasury:refresh_rates", "treasury:manual_rate"]:
        assert client.post(reverse(name)).status_code == 302


def test_pages_render_when_logged_in(logged_in):
    for name in ["treasury:index", "treasury:investment", "treasury:cash_out", "treasury:transfer"]:
        assert logged_in.get(reverse(name)).status_code == 200, name
        assert logged_in.get(reverse(name), headers=HX).status_code == 200, name


def test_rate_actions_are_post_only(logged_in):
    assert logged_in.get(reverse("treasury:refresh_rates")).status_code == 405
    assert logged_in.get(reverse("treasury:manual_rate")).status_code == 405


def test_treasury_is_in_the_navigation(logged_in):
    assert reverse("treasury:index") in logged_in.get(reverse("dashboard")).content.decode()


# ───────── index ─────────
def test_index_shows_four_pots_in_their_currencies(logged_in):
    usd_rate()
    services.add_investment(account="USD", amount=D("100"))
    services.add_investment(account="EUR", amount=D("50.5"))
    html = logged_in.get(reverse("treasury:index")).content.decode()
    for text in ["Available AZN", "AZN reserve", "USD reserve", "EUR reserve", "$ 100", "€ 50.50", "≈ ₼ 170"]:
        assert text in html


def test_negative_pot_is_red_with_a_note(logged_in):
    services.cash_out(account="AZN", amount=D("20"))
    html = logged_in.get(reverse("treasury:index")).content.decode()
    assert "text-error" in html and "below zero" in html and "₼ −20" in html


def test_ledger_lists_loan_movements_with_links_and_running_balance(logged_in):
    loan = make_loan(principal="1000", monthly="120", term=10)
    pay(loan, 1)
    html = logged_in.get(reverse("treasury:index")).content.decode()
    assert loan.code in html and "Loan disbursed" in html and "Payment received" in html
    assert "−₼ 1,000" in html and "+₼ 120" in html and "₼ −880" in html


def test_ledger_filter_by_pot_and_pagination(logged_in):
    for _ in range(30):
        services.add_investment(account="USD", amount=D("1"))
    services.add_investment(account="AZN", amount=D("9"))
    html = logged_in.get(reverse("treasury:index"), {"pot": "USD"}).content.decode()
    assert "1–25 of 30" in html and "page=2" in html and "pot=USD" in html
    assert logged_in.get(reverse("treasury:index"), {"pot": "bogus"}).status_code == 200


def test_empty_ledger_state(logged_in):
    assert "No cash movements yet" in logged_in.get(reverse("treasury:index")).content.decode()


# ───────── investment / cash out ─────────
def test_add_investment(logged_in):
    r = logged_in.post(reverse("treasury:investment"), {"account": "USD", "amount": "250.50", "date": today().isoformat(), "note": "gift"}, follow=True)
    assert "Investment added." in r.content.decode()
    assert sel.balance("USD") == D("250.50")


def test_cash_out_via_htmx_redirects(logged_in):
    r = logged_in.post(reverse("treasury:cash_out"), {"account": "AZN", "amount": "40", "date": today().isoformat()}, headers=HX)
    assert r.status_code == 204 and r["HX-Redirect"] == reverse("treasury:index")
    assert sel.balance("AZN") == D("-40")


@pytest.mark.parametrize("bad", [{"amount": "0"}, {"amount": "-5"}, {"amount": "x"}, {"account": "LENDING"}, {"account": "GBP"}, {"date": ""}])
def test_movement_rejects_bad_input(logged_in, bad):
    data = {"account": "AZN", "amount": "10", "date": today().isoformat(), **bad}
    r = logged_in.post(reverse("treasury:investment"), data, headers=HX)
    assert r.status_code == 200 and "<dialog" in r.content.decode() and CashEntry.objects.count() == 0


def test_next_redirect_is_local_only(logged_in):
    data = {"account": "AZN", "amount": "10", "date": today().isoformat(), "next": "https://evil.example"}
    assert logged_in.post(reverse("treasury:investment"), data)["Location"] == reverse("treasury:index")


# ───────── transfer ─────────
def test_transfer_form_prefills_todays_rate(logged_in):
    usd_rate("1.7")
    form = logged_in.get(reverse("treasury:transfer"), {"from_account": "USD", "to_account": "LENDING"}).context["form"]
    assert D(form.initial["rate"]) == D("1.7") and form.initial["rate_direction"] == "forward"
    flipped = logged_in.get(reverse("treasury:transfer"), {"from_account": "USD", "to_account": "LENDING", "rate_direction": "inverse"}).context["form"]
    assert D(flipped.initial["rate"]) == D("0.588235")


def test_transfer_form_without_rates_leaves_rate_blank(logged_in):
    assert "rate" not in logged_in.get(reverse("treasury:transfer")).context["form"].initial


def test_default_transfer_is_available_azn_to_usd(logged_in):
    f = logged_in.get(reverse("treasury:transfer")).context["form"]
    assert (f.initial["from_account"], f.initial["to_account"]) == ("LENDING", "USD")


def post_transfer(client, **over):
    data = {"from_account": "LENDING", "to_account": "USD", "from_amount": "170", "rate": "0.588235",
            "rate_direction": "forward", "date": today().isoformat(), "note": "", **over}
    return client.post(reverse("treasury:transfer"), data)


def test_transfer_with_rate_either_way_round(logged_in):
    # "1 AZN = 0.588235 USD"
    assert post_transfer(logged_in).status_code == 302
    # "1 USD = 1.70 AZN" typed as an inverse rate, sending AZN
    post_transfer(logged_in, rate="1.70", rate_direction="inverse")
    assert sel.balance("USD") == D("100.00") + D("100.00")
    assert sel.balance("LENDING") == D("-340")
    t = Transfer.objects.order_by("id").first()
    assert (t.from_amount, t.to_amount, t.rate) == (D("170"), D("100"), D("0.588235"))


def test_transfer_usd_to_azn_forward(logged_in):
    post_transfer(logged_in, from_account="USD", to_account="AZN", from_amount="100", rate="1.7")
    assert sel.balance("USD") == D("-100") and sel.balance("AZN") == D("170")  # negative pot allowed


def test_transfer_same_pot_rejected(logged_in):
    r = post_transfer(logged_in, to_account="LENDING")
    assert r.status_code == 200 and "different pots" in r.content.decode() and Transfer.objects.count() == 0


@pytest.mark.parametrize("bad", [{"rate": "0"}, {"rate": ""}, {"from_amount": "0"}, {"from_amount": "abc"}, {"from_account": "XXX"}])
def test_transfer_rejects_bad_input(logged_in, bad):
    r = post_transfer(logged_in, **bad)
    assert r.status_code == 200 and Transfer.objects.count() == 0


def test_transfer_that_rounds_to_zero_is_rejected(logged_in):
    r = post_transfer(logged_in, from_amount="0.01", rate="0.1")
    assert r.status_code == 200 and Transfer.objects.count() == 0


def test_transfer_preview_fragment(logged_in):
    html = logged_in.get(reverse("treasury:transfer"), {"preview": 1, "from_amount": "170", "rate": "1.7", "rate_direction": "inverse", "to_account": "USD"}).content.decode()
    assert "$ 100" in html
    assert "Enter the amount" in logged_in.get(reverse("treasury:transfer"), {"preview": 1, "from_amount": "x"}).content.decode()


# ───────── rates ─────────
def test_refresh_rates_success_and_failure(logged_in, monkeypatch):
    monkeypatch.setattr(rates, "fetch_rates", lambda: rates.FetchResult(source="cbar", rates={"USD": D("1.7"), "EUR": D("1.9")}))
    assert "Rates updated from CBAR." in logged_in.post(reverse("treasury:refresh_rates"), follow=True).content.decode()
    monkeypatch.setattr(rates, "fetch_rates", lambda: rates.FetchResult(errors=["cbar: down"]))
    html = logged_in.post(reverse("treasury:refresh_rates"), follow=True).content.decode()
    assert "last stored rates are still in use" in html


def test_refresh_redirect_is_local_only(logged_in, monkeypatch):
    monkeypatch.setattr(rates, "fetch_rates", lambda: rates.FetchResult())
    assert logged_in.post(reverse("treasury:refresh_rates"), {"next": "//evil.example"})["Location"] == reverse("treasury:index")
    assert logged_in.post(reverse("treasury:refresh_rates"), {"next": "/loans/"})["Location"] == "/loans/"


def test_manual_rate_entry(logged_in):
    r = logged_in.post(reverse("treasury:manual_rate"), {"currency": "EUR", "azn_per_unit": "1.95", "date": today().isoformat()}, follow=True)
    assert "EUR rate saved." in r.content.decode()
    rate = ExchangeRate.objects.get()
    assert (rate.source, rate.azn_per_unit) == ("manual", D("1.95"))
    assert "Manual" in logged_in.get(reverse("treasury:index")).content.decode()


@pytest.mark.parametrize("bad", [{"azn_per_unit": "0"}, {"currency": "GBP"}, {"date": ""}])
def test_manual_rate_rejects_bad_input(logged_in, bad):
    data = {"currency": "USD", "azn_per_unit": "1.7", "date": today().isoformat(), **bad}
    logged_in.post(reverse("treasury:manual_rate"), data)
    assert ExchangeRate.objects.count() == 0


def test_stale_rate_is_flagged_on_the_page(logged_in):
    from datetime import timedelta
    ExchangeRate.objects.create(currency="USD", azn_per_unit=D("1.7"), date=today() - timedelta(days=2), source="cbar")
    assert "older than today" in logged_in.get(reverse("treasury:index")).content.decode()


# ───────── Phase 3 loan warning now reads the real ledger ─────────
def test_loan_form_warning_uses_transfers_into_lending(logged_in):
    services.add_investment(account="AZN", amount=D("5000"))
    services.make_transfer(from_account="AZN", to_account="LENDING", from_amount=D("5000"), to_amount=D("5000"), on=today())
    params = {"principal": "1000", "term_months": "10", "monthly_payment": "120"}
    html = logged_in.get(reverse("loans:preview"), params).content.decode()
    assert "more than the available" not in html and "₼ 4,000" in html
