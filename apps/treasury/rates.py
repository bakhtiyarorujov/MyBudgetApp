"""Exchange rates: Central Bank of Azerbaijan XML first, open.er-api.com second, last stored rate last."""
import logging
import re
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from .models import ExchangeRate

log = logging.getLogger(__name__)
CURRENCIES = ("USD", "EUR")
CBAR_URL = "https://www.cbar.az/currencies/{d}.xml"
OPEN_ER_URL = "https://open.er-api.com/v6/latest/AZN"
TIMEOUT = 10


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "budget-app-rate-fetch"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 (fixed https URLs)
        return resp.read()


def parse_cbar(xml_bytes: bytes) -> dict[str, Decimal]:
    """{'USD': Decimal('1.7'), ...} as AZN per one unit (Value ÷ Nominal)."""
    root = ET.fromstring(xml_bytes)
    out = {}
    for node in root.iter("Valute"):
        code = node.get("Code")
        if code not in CURRENCIES:
            continue
        nominal = re.match(r"\s*(\d+)", node.findtext("Nominal") or "")
        value = Decimal((node.findtext("Value") or "").strip())
        out[code] = value / Decimal(nominal.group(1) if nominal else 1)
    return out


def parse_open_er(body: bytes) -> dict[str, Decimal]:
    import json

    data = json.loads(body)
    if data.get("result") != "success":
        raise ValueError("open.er-api.com reported an error")
    return {c: Decimal(1) / Decimal(str(data["rates"][c])) for c in CURRENCIES if c in data["rates"]}


@dataclass
class FetchResult:
    source: str | None = None           # 'cbar' | 'open_er_api' | None when everything failed
    rates: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)

    @property
    def ok(self):
        return self.source is not None


def save_rates(rates: dict[str, Decimal], source: str, on: date) -> None:
    with transaction.atomic():
        for currency, value in rates.items():
            if value <= 0:
                raise ValueError(f"Bad rate for {currency}")
            ExchangeRate.objects.update_or_create(
                currency=currency, date=on, defaults={"azn_per_unit": value.quantize(Decimal("0.000001")), "source": source})


def fetch_rates(on: date | None = None) -> FetchResult:
    """Try CBAR, then open.er-api.com. Never raises; on total failure the last stored rate stays in use."""
    on = on or timezone.localdate()
    result = FetchResult()
    attempts = [
        ("cbar", lambda: parse_cbar(http_get(CBAR_URL.format(d=on.strftime("%d.%m.%Y"))))),
        ("open_er_api", lambda: parse_open_er(http_get(OPEN_ER_URL))),
    ]
    for source, run in attempts:
        try:
            rates = run()
            if set(rates) != set(CURRENCIES):
                raise ValueError(f"missing currencies, got {sorted(rates)}")
            save_rates(rates, source, on)
        except (OSError, ValueError, ET.ParseError, InvalidOperation, KeyError) as exc:
            log.warning("Rate fetch from %s failed: %s", source, exc)
            result.errors.append(f"{source}: {exc}")
            continue
        result.source, result.rates = source, rates
        return result
    return result


def save_manual_rate(currency: str, value: Decimal, on: date | None = None) -> ExchangeRate:
    if value <= 0:
        raise ValueError("Rate must be greater than zero")
    return ExchangeRate.objects.update_or_create(
        currency=currency, date=on or timezone.localdate(),
        defaults={"azn_per_unit": value, "source": ExchangeRate.Source.MANUAL})[0]
