from datetime import date, timedelta
from decimal import Decimal

import pytest

from apps.loans.tests.helpers import today
from apps.treasury import rates, selectors as sel, services
from apps.treasury.models import ExchangeRate

pytestmark = pytest.mark.django_db
D = Decimal


def rate(cur, value, on=None, source="cbar"):
    return ExchangeRate.objects.create(currency=cur, azn_per_unit=D(value), date=on or today(), source=source)


def test_latest_rate_falls_back_to_older_day():
    rate("USD", "1.69", today() - timedelta(days=3))
    rate("USD", "1.70", today() - timedelta(days=1))
    assert sel.latest_rate("USD").azn_per_unit == D("1.70")
    assert sel.latest_rate("EUR") is None
    assert sel.azn_per_unit("AZN") == 1 and sel.azn_per_unit("EUR") is None


def test_pots_show_azn_value_of_foreign_reserves():
    rate("USD", "1.7"); rate("EUR", "1.86")
    services.add_investment(account="USD", amount=D("100"))
    services.cash_out(account="EUR", amount=D("10"))
    p = {x["account"]: x for x in sel.pots()}
    assert [x["account"] for x in sel.pots()] == ["LENDING", "AZN", "USD", "EUR"]
    assert p["USD"]["azn_value"] == D("170.0")
    assert p["EUR"]["negative"] is True and p["EUR"]["azn_value"] == D("-18.60")
    assert p["AZN"]["azn_value"] == 0


def test_pots_without_a_rate_have_no_azn_value():
    services.add_investment(account="USD", amount=D("100"))
    assert {x["account"]: x for x in sel.pots()}["USD"]["azn_value"] is None


def test_reserves_in_azn_total():
    rate("USD", "1.7"); rate("EUR", "2")
    services.add_investment(account="AZN", amount=D("1000"))
    services.add_investment(account="USD", amount=D("100"))
    services.add_investment(account="EUR", amount=D("50"))
    assert sel.reserves_in_azn() == D("1000") + D("170") + D("100")


def test_reserves_in_azn_needs_a_rate_only_when_the_pot_is_used():
    services.add_investment(account="AZN", amount=D("10"))
    assert sel.reserves_in_azn() == D("10")
    services.add_investment(account="USD", amount=D("1"))
    assert sel.reserves_in_azn() is None


def test_cross_rate_goes_through_azn():
    rate("USD", "1.7"); rate("EUR", "1.7")
    assert sel.cross_rate("USD", "LENDING") == D("1.7")
    assert sel.cross_rate("LENDING", "USD") == D(1) / D("1.7")
    assert sel.cross_rate("USD", "EUR") == D("1")
    assert sel.cross_rate("AZN", "LENDING") == D("1")


def test_cross_rate_unknown_without_stored_rates():
    assert sel.cross_rate("LENDING", "USD") is None


def test_ledger_running_balance_is_per_pot_and_by_date():
    services.add_investment(account="USD", amount=D("100"), on=today() - timedelta(days=2))
    services.add_investment(account="AZN", amount=D("10"), on=today() - timedelta(days=1))
    services.cash_out(account="USD", amount=D("30"), on=today())
    services.add_investment(account="USD", amount=D("5"), on=today() - timedelta(days=1))
    rows = [(e.account, e.amount, e.running) for e in sel.ledger()]
    assert rows[0] == ("USD", D("-30"), D("75"))                # newest first
    assert ("USD", D("5"), D("105")) in rows and ("USD", D("100"), D("100")) in rows
    assert ("AZN", D("10"), D("10")) in rows


def test_ledger_filter_keeps_running_balances():
    services.add_investment(account="USD", amount=D("100"))
    services.add_investment(account="AZN", amount=D("7"))
    services.cash_out(account="USD", amount=D("40"))
    rows = list(sel.ledger("USD"))
    assert [e.running for e in rows] == [D("60"), D("100")]
