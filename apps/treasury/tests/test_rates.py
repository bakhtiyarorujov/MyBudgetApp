from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.loans.tests.helpers import today
from apps.treasury import rates, selectors as sel
from apps.treasury.models import ExchangeRate

pytestmark = pytest.mark.django_db
D = Decimal

CBAR = b"""<?xml version="1.0" encoding="UTF-8"?>
<ValCurs Date="30.11.2026" Name="AZN"><ValType Type="Bank metallar&#305;">
<Valute Code="XAU"><Nominal>1 t.u.</Nominal><Name>Qizil</Name><Value>3000</Value></Valute></ValType>
<ValType Type="Xarici valyutalar">
<Valute Code="USD"><Nominal>1</Nominal><Name>1 USD</Name><Value>1.7</Value></Valute>
<Valute Code="EUR"><Nominal>1</Nominal><Name>1 EUR</Name><Value>1.8572</Value></Valute>
<Valute Code="JPY"><Nominal>100</Nominal><Name>100 JPY</Name><Value>1.1</Value></Valute>
</ValType></ValCurs>"""
OPEN_ER = b'{"result":"success","rates":{"AZN":1,"USD":0.588235,"EUR":0.54}}'


@pytest.fixture
def web(monkeypatch):
    """Fake the network: web.routes maps a URL fragment to bytes or an exception."""
    class Web:
        routes = {}
        calls = []
    w = Web()
    w.routes, w.calls = {}, []

    def fake(url):
        w.calls.append(url)
        for key, val in w.routes.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                return val
        raise OSError("no route")

    monkeypatch.setattr(rates, "http_get", fake)
    return w


def test_parse_cbar_uses_value_over_nominal_and_ignores_other_currencies():
    assert rates.parse_cbar(CBAR) == {"USD": D("1.7"), "EUR": D("1.8572")}
    xml = b'<ValCurs><Valute Code="USD"><Nominal>10</Nominal><Value>17</Value></Valute><Valute Code="EUR"><Nominal>1 t.u.</Nominal><Value>2</Value></Valute></ValCurs>'
    assert rates.parse_cbar(xml) == {"USD": D("1.7"), "EUR": D("2")}


def test_parse_open_er_inverts_rates():
    r = rates.parse_open_er(OPEN_ER)
    assert round(r["USD"], 3) == D("1.700") and round(r["EUR"], 3) == D("1.852")


def test_parse_open_er_error_body():
    with pytest.raises(ValueError):
        rates.parse_open_er(b'{"result":"error"}')


def test_cbar_is_tried_first_with_dotted_date_url(web):
    web.routes = {"cbar.az": CBAR, "open.er-api": OPEN_ER}
    res = rates.fetch_rates(today())
    assert res.ok and res.source == "cbar"
    assert web.calls == [f"https://www.cbar.az/currencies/{today():%d.%m.%Y}.xml"]  # no fallback call
    assert ExchangeRate.objects.get(currency="USD").source == "cbar"


def test_falls_back_to_open_er_api(web):
    web.routes = {"cbar.az": OSError("down"), "open.er-api": OPEN_ER}
    res = rates.fetch_rates()
    assert res.source == "open_er_api" and res.errors and "cbar" in res.errors[0]
    assert ExchangeRate.objects.get(currency="EUR").source == "open_er_api"


def test_bad_cbar_xml_or_missing_currency_also_falls_back(web):
    web.routes = {"cbar.az": b"<html>maintenance</html>", "open.er-api": OPEN_ER}
    assert rates.fetch_rates().source == "open_er_api"
    web.routes = {"cbar.az": b'<ValCurs><Valute Code="USD"><Nominal>1</Nominal><Value>1.7</Value></Valute></ValCurs>', "open.er-api": OPEN_ER}
    assert rates.fetch_rates().source == "open_er_api"


def test_total_failure_keeps_last_stored_rate(web):
    ExchangeRate.objects.create(currency="USD", azn_per_unit=D("1.69"), date=today() - timedelta(days=2), source="cbar")
    web.routes = {"cbar.az": OSError("down"), "open.er-api": OSError("down")}
    res = rates.fetch_rates()
    assert not res.ok and len(res.errors) == 2
    assert sel.latest_rate("USD").azn_per_unit == D("1.69")  # still usable


def test_zero_or_negative_rate_is_rejected_atomically(web):
    web.routes = {"cbar.az": CBAR.replace(b"<Value>1.8572", b"<Value>0"), "open.er-api": OSError("down")}
    res = rates.fetch_rates()
    assert not res.ok and ExchangeRate.objects.count() == 0  # USD must not be half-saved


def test_one_row_per_currency_per_day(web):
    web.routes = {"cbar.az": CBAR}
    rates.fetch_rates(); rates.fetch_rates()
    assert ExchangeRate.objects.count() == 2


def test_refetch_updates_same_day_row(web):
    web.routes = {"cbar.az": CBAR}
    rates.fetch_rates()
    web.routes = {"cbar.az": CBAR.replace(b"<Value>1.7<", b"<Value>1.71<")}
    rates.fetch_rates()
    assert ExchangeRate.objects.get(currency="USD").azn_per_unit == D("1.71")


def test_manual_rate_is_saved_as_manual_and_replaces_the_day():
    rates.save_manual_rate("USD", D("1.72"))
    rates.save_manual_rate("USD", D("1.73"))
    r = ExchangeRate.objects.get(currency="USD")
    assert (r.azn_per_unit, r.source) == (D("1.73"), "manual")
    with pytest.raises(ValueError):
        rates.save_manual_rate("USD", D("0"))


def test_fetch_rates_command(web, capsys):
    web.routes = {"cbar.az": CBAR}
    call_command("fetch_rates")
    out = capsys.readouterr().out
    assert "cbar" in out and "USD 1.7000" in out


def test_fetch_rates_command_fails_loudly_but_reports_kept_rate(web):
    ExchangeRate.objects.create(currency="USD", azn_per_unit=D("1.69"), date=today(), source="cbar")
    web.routes = {}
    with pytest.raises(CommandError) as e:
        call_command("fetch_rates")
    assert "1.6900" in str(e.value)
