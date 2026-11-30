"""Treasury writes: investments, cash outs and transfers. Balances are never edited, only ledger rows added."""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import CURRENCY_OF, CashEntry, Transfer

RESERVES = (CashEntry.Account.AZN, CashEntry.Account.USD, CashEntry.Account.EUR)
CENT = Decimal("0.01")


def _check_amount(amount, field="amount"):
    if amount is None or Decimal(amount) <= 0:
        raise ValidationError({field: _("Enter an amount greater than zero.")})


def _check_reserve(account):
    if account not in RESERVES:
        raise ValidationError({"account": _("Choose AZN, USD or EUR reserve.")})


@transaction.atomic
def add_investment(*, account, amount, on: date | None = None, note="") -> CashEntry:
    """+ to a reserve."""
    _check_reserve(account)
    _check_amount(amount)
    return CashEntry.objects.create(account=account, amount=Decimal(amount), kind=CashEntry.Kind.INVESTMENT,
                                    date=on or timezone.localdate(), note=note)


@transaction.atomic
def cash_out(*, account, amount, on: date | None = None, note="") -> CashEntry:
    """− from a reserve, stored as cash_out (never as a negative investment). May take the pot below zero."""
    _check_reserve(account)
    _check_amount(amount)
    return CashEntry.objects.create(account=account, amount=-Decimal(amount), kind=CashEntry.Kind.CASH_OUT,
                                    date=on or timezone.localdate(), note=note)


def to_amount_from_rate(from_amount, rate, *, inverse=False) -> Decimal:
    """'1 FROM = rate TO' (forward) or '1 TO = rate FROM' (inverse), both give the amount received."""
    rate = Decimal(rate)
    if rate <= 0:
        raise ValidationError({"rate": _("Enter a rate greater than zero.")})
    raw = Decimal(from_amount) / rate if inverse else Decimal(from_amount) * rate
    return raw.quantize(CENT, rounding=ROUND_HALF_UP)


@transaction.atomic
def make_transfer(*, from_account, to_account, from_amount, to_amount, on: date | None = None, note="") -> Transfer:
    """Two ledger rows (out and in) plus the Transfer, in one transaction. Pots may go negative."""
    if from_account == to_account:
        raise ValidationError({"to_account": _("Choose two different pots.")})
    _check_amount(from_amount, "from_amount")
    _check_amount(to_amount, "to_amount")
    from_amount, to_amount = Decimal(from_amount), Decimal(to_amount)
    on = on or timezone.localdate()
    transfer = Transfer.objects.create(
        from_account=from_account, to_account=to_account, from_amount=from_amount, to_amount=to_amount,
        rate=(to_amount / from_amount).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), date=on, note=note,
    )
    CashEntry.objects.create(account=from_account, amount=-from_amount, kind=CashEntry.Kind.TRANSFER_OUT,
                             date=on, transfer=transfer, note=note)
    CashEntry.objects.create(account=to_account, amount=to_amount, kind=CashEntry.Kind.TRANSFER_IN,
                             date=on, transfer=transfer, note=note)
    return transfer


def same_currency(a: str, b: str) -> bool:
    return CURRENCY_OF[a] == CURRENCY_OF[b]
