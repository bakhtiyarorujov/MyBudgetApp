"""Loan business rules. Views stay thin; every money write is one transaction."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.treasury.models import CashEntry

from .models import Loan, Payment

DUE_SOON_DAYS = 7  # assumption from the spec


# ───────────────────────── schedule and health ─────────────────────────
@dataclass
class Installment:
    no: int
    due_date: date
    status: str  # paid | paid_late | overdue | due_soon | upcoming
    payment: Payment | None = None


def installment_status(*, due: date, paid: bool, late: bool, loan_active: bool, today: date) -> str:
    if paid:
        return "paid_late" if late else "paid"
    if not loan_active:
        return "upcoming"
    if due < today:
        return "overdue"
    if due <= today + timedelta(days=DUE_SOON_DAYS):
        return "due_soon"
    return "upcoming"


def build_schedule(loan: Loan, today: date | None = None) -> list[Installment]:
    """Generated on the fly, never stored."""
    today = today or timezone.localdate()
    payments = {p.installment_no: p for p in loan.payments.all()}
    active = loan.status == Loan.Status.ACTIVE
    rows = []
    for n in range(1, loan.term_months + 1):
        p = payments.get(n)
        due = p.due_date if p else loan.due_date(n)
        rows.append(Installment(
            no=n, due_date=due, payment=p,
            status=installment_status(due=due, paid=p is not None, late=bool(p and p.is_late), loan_active=active, today=today),
        ))
    return rows


def overdue_months(loan: Loan, today: date | None = None) -> int:
    """Unpaid installments already past their due date (active loans only)."""
    today = today or timezone.localdate()
    if loan.status != Loan.Status.ACTIVE:
        return 0
    return sum(1 for n in range(loan.paid_count + 1, loan.term_months + 1) if loan.due_date(n) < today)


def loan_health(loan: Loan, today: date | None = None) -> str:
    """The single rule for the status shown everywhere: active | delayed | completed | cancelled."""
    if loan.status == Loan.Status.COMPLETED:
        return "completed"
    if loan.status == Loan.Status.CANCELLED:
        return "cancelled"
    if loan.late_count > 0 or overdue_months(loan, today) > 0:
        return "delayed"
    return "active"


# ───────────────────────── helpers ─────────────────────────
def _fail(message: str, field: str | None = None):
    raise ValidationError({field: message} if field else message)


def _positive(value, field):
    if value is None or Decimal(value) <= 0:
        _fail(_("Enter an amount greater than zero."), field)


def next_code(year: int) -> str:
    prefix = f"L-{year}-"
    last = Loan.objects.filter(code__startswith=prefix).aggregate(m=Max("code"))["m"]
    number = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{number:03d}"


def _validate_terms(term_months, principal, monthly):
    if not 1 <= int(term_months) <= 60:
        _fail(_("Term must be between 1 and 60 months."), "term_months")
    _positive(principal, "principal")
    _positive(monthly, "monthly_payment")


# ───────────────────────── loans ─────────────────────────
@transaction.atomic
def create_loan(*, customer, principal, term_months, monthly_payment, start_date, purpose="", note="") -> Loan:
    _validate_terms(term_months, principal, monthly_payment)
    loan = Loan.objects.create(
        code=next_code(timezone.localdate().year), customer=customer, principal=principal,
        term_months=term_months, monthly_payment=monthly_payment, start_date=start_date,
        purpose=purpose, note=note,
    )
    CashEntry.objects.create(
        account=CashEntry.Account.LENDING, amount=-loan.principal, kind=CashEntry.Kind.LOAN_DISBURSED,
        date=loan.start_date, loan=loan, note=loan.code,
    )
    return loan


@transaction.atomic
def update_loan(loan: Loan, *, customer, principal, term_months, monthly_payment, start_date, purpose="", note="") -> Loan:
    """Edits the same disbursement CashEntry; never adds a correcting one."""
    _validate_terms(term_months, principal, monthly_payment)
    paid = loan.paid_count
    if int(term_months) < paid:
        _fail(_("Term cannot be shorter than the %(n)s payments already recorded.") % {"n": paid}, "term_months")
    loan.customer, loan.principal, loan.term_months = customer, principal, term_months
    loan.monthly_payment, loan.start_date, loan.purpose, loan.note = monthly_payment, start_date, purpose, note
    loan.save()
    CashEntry.objects.filter(loan=loan, kind=CashEntry.Kind.LOAN_DISBURSED).update(amount=-loan.principal, date=loan.start_date)
    for p in loan.payments.all():  # due dates are copied from the schedule, so keep them in step
        p.due_date = loan.due_date(p.installment_no)
        p.save(update_fields=["due_date", "updated_at"])
    if loan.status == Loan.Status.ACTIVE and paid and paid == loan.term_months:
        last = loan.payments.order_by("-installment_no").first()
        loan.status, loan.completed_at = Loan.Status.COMPLETED, last.paid_on
        loan.save(update_fields=["status", "completed_at", "updated_at"])
    return loan


@transaction.atomic
def complete_loan(loan: Loan, on: date | None = None) -> Loan:
    """Manual completion: adds no payments."""
    if loan.status != Loan.Status.ACTIVE:
        _fail(_("Only an active loan can be marked completed."))
    loan.status, loan.completed_at = Loan.Status.COMPLETED, on or timezone.localdate()
    loan.save(update_fields=["status", "completed_at", "updated_at"])
    return loan


@transaction.atomic
def reopen_loan(loan: Loan) -> Loan:
    if loan.status != Loan.Status.COMPLETED:
        _fail(_("Only a completed loan can be reopened."))
    loan.status, loan.completed_at = Loan.Status.ACTIVE, None
    loan.save(update_fields=["status", "completed_at", "updated_at"])
    return loan


@transaction.atomic
def cancel_loan(loan: Loan) -> Loan:
    if loan.status != Loan.Status.ACTIVE:
        _fail(_("Only an active loan can be cancelled."))
    loan.status = Loan.Status.CANCELLED
    loan.save(update_fields=["status", "updated_at"])
    return loan


@transaction.atomic
def delete_loan(loan: Loan) -> None:
    if loan.payments.exists():
        _fail(_("A loan with payments cannot be deleted. Cancel it instead."))
    loan.delete()  # its disbursement CashEntry goes with it


def save_note(loan: Loan, note: str) -> Loan:
    loan.note = note
    loan.save(update_fields=["note", "updated_at"])
    return loan


# ───────────────────────── payments ─────────────────────────
@transaction.atomic
def record_payment(loan: Loan, *, amount=None, paid_on=None, is_late=False, note="") -> Payment:
    if loan.status != Loan.Status.ACTIVE:
        _fail(_("Payments can only be recorded on an active loan."))
    number = loan.paid_count + 1
    if number > loan.term_months:
        _fail(_("All installments of this loan are already paid."))
    amount = loan.monthly_payment if amount in (None, "") else amount
    _positive(amount, "amount")
    paid_on = paid_on or timezone.localdate()
    payment = Payment.objects.create(
        loan=loan, installment_no=number, amount=amount, paid_on=paid_on,
        due_date=loan.due_date(number), is_late=is_late, note=note,
    )
    CashEntry.objects.create(
        account=CashEntry.Account.LENDING, amount=payment.amount, kind=CashEntry.Kind.PAYMENT_RECEIVED,
        date=paid_on, loan=loan, payment=payment, note=loan.code,
    )
    if number == loan.term_months:
        loan.status, loan.completed_at = Loan.Status.COMPLETED, paid_on
        loan.save(update_fields=["status", "completed_at", "updated_at"])
    return payment


def is_latest_payment(payment: Payment) -> bool:
    return not Payment.objects.filter(loan=payment.loan, installment_no__gt=payment.installment_no).exists()


@transaction.atomic
def delete_payment(payment: Payment) -> None:
    """Only the latest payment of a loan, to keep installment numbers in order."""
    if not is_latest_payment(payment):
        _fail(_("Only the latest payment of a loan can be deleted."))
    loan = payment.loan
    was_last_installment = payment.installment_no == loan.term_months
    payment.delete()  # its CashEntry goes with it
    if was_last_installment and loan.status == Loan.Status.COMPLETED:
        loan.status, loan.completed_at = Loan.Status.ACTIVE, None
        loan.save(update_fields=["status", "completed_at", "updated_at"])


def payment_preview(loan: Loan, amount) -> dict:
    """The 'after this payment' numbers shown in the record-payment modal."""
    amount = Decimal(amount) if amount not in (None, "") else loan.monthly_payment
    number = loan.paid_count + 1
    return {
        "number": number,
        "term": loan.term_months,
        "remaining_after": loan.remaining - amount,
        "completes": number >= loan.term_months,
        "due_date": loan.due_date(number) if number <= loan.term_months else None,
    }
