from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.loans.tests.helpers import make_loan, pay, today
from apps.treasury import selectors as sel, services
from apps.treasury.models import CashEntry, Transfer

pytestmark = pytest.mark.django_db
D = Decimal


# ───────── investments and cash out ─────────
def test_investment_adds_to_a_reserve():
    e = services.add_investment(account="USD", amount=D("500"), note="savings")
    assert (e.account, e.amount, e.kind) == ("USD", D("500"), "investment")
    assert sel.balance("USD") == D("500") and sel.balance("AZN") == 0


def test_cash_out_is_negative_and_its_own_kind():
    services.add_investment(account="AZN", amount=D("1000"))
    e = services.cash_out(account="AZN", amount=D("300"))
    assert (e.amount, e.kind) == (D("-300"), "cash_out")
    assert sel.balance("AZN") == D("700")


def test_cash_out_may_take_a_pot_below_zero():
    services.cash_out(account="EUR", amount=D("40"))
    assert sel.balance("EUR") == D("-40")


@pytest.mark.parametrize("fn", [services.add_investment, services.cash_out])
@pytest.mark.parametrize("account,amount", [("LENDING", D("5")), ("AZN", D("0")), ("AZN", D("-1"))])
def test_movement_validation(fn, account, amount):
    with pytest.raises(ValidationError):
        fn(account=account, amount=amount)
    assert CashEntry.objects.count() == 0


# ───────── rates in both directions ─────────
def test_rate_forward_and_inverse_give_the_same_money():
    assert services.to_amount_from_rate(D("100"), D("1.70")) == D("170.00")              # 1 USD = 1.70 AZN, sending USD
    assert services.to_amount_from_rate(D("170"), D("1.70"), inverse=True) == D("100.00")  # 1 USD = 1.70 AZN, sending AZN
    assert services.to_amount_from_rate(D("170"), D("0.588235")) == D("100.00")           # 1 AZN = 0.588235 USD


def test_rate_rounds_half_up_to_cents():
    assert services.to_amount_from_rate(D("1"), D("0.005")) == D("0.01")


def test_rate_must_be_positive():
    with pytest.raises(ValidationError):
        services.to_amount_from_rate(D("1"), D("0"))


# ───────── transfers ─────────
def transfer(**kw):
    args = dict(from_account="LENDING", to_account="USD", from_amount=D("170"), to_amount=D("100"), on=today())
    return services.make_transfer(**{**args, **kw})


def test_transfer_makes_two_ledger_rows_and_moves_both_pots():
    t = transfer()
    out, into = t.cash_entries.order_by("amount")
    assert (out.account, out.amount, out.kind) == ("LENDING", D("-170"), "transfer_out")
    assert (into.account, into.amount, into.kind) == ("USD", D("100"), "transfer_in")
    assert sel.balance("LENDING") == D("-170") and sel.balance("USD") == D("100")


def test_transfer_stores_rate_for_history():
    t = transfer(from_amount=D("170"), to_amount=D("100"))
    assert t.rate == D("0.588235")
    back = transfer(from_account="USD", to_account="AZN", from_amount=D("100"), to_amount=D("170"))
    assert back.rate == D("1.700000")


def test_transfer_between_the_two_azn_pots_at_par():
    services.add_investment(account="AZN", amount=D("500"))
    t = transfer(from_account="AZN", to_account="LENDING", from_amount=D("500"), to_amount=D("500"))
    assert t.rate == D("1") and sel.available_lending() == D("500") and sel.balance("AZN") == 0


def test_transfer_may_overdraw_a_pot():
    transfer(from_account="USD", to_account="AZN", from_amount=D("50"), to_amount=D("85"))
    assert sel.balance("USD") == D("-50")


@pytest.mark.parametrize("kw", [{"to_account": "LENDING"}, {"from_amount": D("0")}, {"to_amount": D("-1")}])
def test_transfer_validation_writes_nothing(kw):
    with pytest.raises(ValidationError):
        transfer(**kw)
    assert Transfer.objects.count() == 0 and CashEntry.objects.count() == 0


def test_transfer_is_atomic(monkeypatch):
    real = CashEntry.objects.create
    calls = []

    def flaky(**kw):
        calls.append(kw["kind"])
        if kw["kind"] == "transfer_in":
            raise RuntimeError("boom")
        return real(**kw)

    monkeypatch.setattr(CashEntry.objects, "create", flaky)
    with pytest.raises(RuntimeError):
        transfer()
    assert Transfer.objects.count() == 0 and CashEntry.objects.count() == 0


# ───────── every pot balance after each kind of entry ─────────
def test_pot_balances_after_every_kind_of_entry():
    loan = make_loan(principal="1000", term=4, monthly="300")           # loan_disbursed  LENDING -1000
    pay(loan, 2)                                                         # payment_received LENDING +600
    services.add_investment(account="AZN", amount=D("2000"))            # investment      AZN +2000
    services.cash_out(account="AZN", amount=D("500"))                   # cash_out        AZN -500
    transfer(from_account="AZN", to_account="EUR", from_amount=D("185"), to_amount=D("100"))  # transfer_out/in
    CashEntry.objects.create(account="LENDING", amount=D("25"), kind="adjustment", date=today())  # adjustment
    assert sel.balances() == {"LENDING": D("-375"), "AZN": D("1315"), "USD": D("0"), "EUR": D("100")}


def test_balance_never_comes_from_a_stored_number_only_the_ledger():
    e = services.add_investment(account="USD", amount=D("100"))
    e.delete()
    assert sel.balance("USD") == 0
