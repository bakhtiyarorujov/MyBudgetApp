from decimal import Decimal

from django.db.models import F, Sum, Window

from .models import CURRENCY_OF, CashEntry, ExchangeRate

ZERO = Decimal("0.00")
POT_ORDER = [CashEntry.Account.LENDING, CashEntry.Account.AZN, CashEntry.Account.USD, CashEntry.Account.EUR]


def balance(account: str) -> Decimal:
    """Balance of a pot = SUM(amount) of its ledger rows."""
    return CashEntry.objects.filter(account=account).aggregate(s=Sum("amount"))["s"] or ZERO


def available_lending() -> Decimal:
    return balance(CashEntry.Account.LENDING)


def balances() -> dict[str, Decimal]:
    rows = CashEntry.objects.order_by().values("account").annotate(s=Sum("amount"))
    out = {a: ZERO for a in POT_ORDER}
    out.update({r["account"]: r["s"] for r in rows})
    return out


def latest_rate(currency: str) -> ExchangeRate | None:
    """Most recent stored rate (falls back to older days when today's fetch failed)."""
    return ExchangeRate.objects.filter(currency=currency).order_by("-date", "-updated_at").first()


def azn_per_unit(currency: str) -> Decimal | None:
    if currency == "AZN":
        return Decimal(1)
    r = latest_rate(currency)
    return r.azn_per_unit if r else None


def pots():
    """The four pots with balance, currency and (for USD/EUR) the AZN value at the latest rate."""
    bal = balances()
    out = []
    for account in POT_ORDER:
        currency = CURRENCY_OF[account]
        rate = azn_per_unit(currency)
        out.append({
            "account": account, "label": CashEntry.Account(account).label, "currency": currency,
            "balance": bal[account], "negative": bal[account] < 0,
            "azn_value": None if rate is None else (bal[account] * rate),
        })
    return out


def reserves_in_azn() -> Decimal | None:
    """AZN reserve + USD × rate + EUR × rate (None when a needed rate is missing)."""
    bal = balances()
    total = bal[CashEntry.Account.AZN]
    for acc, cur in ((CashEntry.Account.USD, "USD"), (CashEntry.Account.EUR, "EUR")):
        if bal[acc]:
            rate = azn_per_unit(cur)
            if rate is None:
                return None
            total += bal[acc] * rate
    return total


def cross_rate(from_account: str, to_account: str) -> Decimal | None:
    """Today's 'to units per 1 from unit' between two pots, through AZN."""
    f, t = azn_per_unit(CURRENCY_OF[from_account]), azn_per_unit(CURRENCY_OF[to_account])
    if f is None or t is None:
        return None
    return f / t


def ledger(account: str | None = None):
    """Ledger rows with the running balance of each pot (window sum). Newest first."""
    qs = CashEntry.objects.select_related("loan", "payment__loan", "transfer")
    if account:
        qs = qs.filter(account=account)
    qs = qs.annotate(running=Window(Sum("amount"), partition_by=[F("account")], order_by=[F("date").asc(), F("id").asc()]))
    return qs.order_by("-date", "-id")


def rate_as_of(currency: str, on) -> Decimal | None:
    """Stored rate on or before a date; the earliest stored one if the date predates all of them."""
    if currency == "AZN":
        return Decimal(1)
    qs = ExchangeRate.objects.filter(currency=currency)
    r = qs.filter(date__lte=on).order_by("-date", "-updated_at").first() or qs.order_by("date", "-updated_at").first()
    return r.azn_per_unit if r else None
