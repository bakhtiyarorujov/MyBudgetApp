from decimal import Decimal

from django.db.models import Sum

from .models import CashEntry


def balance(account: str) -> Decimal:
    """Balance of a pot = SUM(amount) of its ledger rows."""
    return CashEntry.objects.filter(account=account).aggregate(s=Sum("amount"))["s"] or Decimal("0.00")


def available_lending() -> Decimal:
    return balance(CashEntry.Account.LENDING)
