from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.dates import add_months
from apps.customers.tests.factories import CustomerFactory
from apps.loans import services


def today() -> date:
    return timezone.localdate()


def make_loan(*, customer=None, principal="1000", term=10, monthly="120", start=None, months_ago=0, **kw):
    """Create a loan through the service (so its CashEntry exists). months_ago moves the start date back so that many installments are past due."""
    # one extra day back so the installment due 'months_ago' months after the start is already overdue
    start = start or (add_months(today(), -months_ago) - timedelta(days=1 if months_ago else 0))
    return services.create_loan(
        customer=customer or CustomerFactory(), principal=Decimal(principal), term_months=term,
        monthly_payment=Decimal(monthly), start_date=start, **kw,
    )


def pay(loan, n=1, **kw):
    return [services.record_payment(loan, **kw) for _ in range(n)]
