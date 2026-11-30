from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.core.dates import add_months
from apps.loans import services
from apps.loans.models import Loan, Payment
from apps.treasury import selectors as treasury
from apps.treasury.models import CashEntry

from .helpers import make_loan, pay, today

pytestmark = pytest.mark.django_db
D = Decimal


# ───────── loan math ─────────
def test_loan_math_is_typed_in_not_calculated():
    loan = make_loan(principal="1000", term=10, monthly="120")
    assert loan.total_repayable == D("1200")
    assert loan.revenue == D("200")
    assert loan.markup_pct == D("20")
    assert loan.remaining == D("1200")


def test_monthly_payment_may_not_match_any_rate():
    loan = make_loan(principal="1000", term=3, monthly="400.33")
    assert loan.total_repayable == D("1200.99") and loan.revenue == D("200.99")


def test_dates_first_due_and_maturity():
    loan = make_loan(start=today().replace(day=1), term=6)
    assert loan.first_due_date == add_months(loan.start_date, 1)
    assert loan.maturity_date == add_months(loan.start_date, 6)


# ───────── codes ─────────
def test_codes_are_year_plus_running_number():
    a, b = make_loan(), make_loan()
    year = today().year
    assert a.code == f"L-{year}-001" and b.code == f"L-{year}-002"
    assert len(a.code) <= 12


def test_next_code_continues_after_gaps():
    make_loan()
    second = make_loan()
    second.delete()
    assert services.next_code(today().year).endswith("-002")


# ───────── create / edit ─────────
def test_create_writes_disbursement_to_ledger():
    loan = make_loan(principal="1500")
    entry = CashEntry.objects.get(loan=loan)
    assert (entry.account, entry.amount, entry.kind) == ("LENDING", D("-1500"), "loan_disbursed")
    assert entry.date == loan.start_date
    assert treasury.available_lending() == D("-1500")  # pots may go negative


@pytest.mark.parametrize("kw", [{"term": 0}, {"term": 61}, {"principal": "0"}, {"monthly": "-5"}])
def test_create_rejects_bad_numbers_and_writes_nothing(kw):
    with pytest.raises(ValidationError):
        make_loan(**kw)
    assert Loan.objects.count() == 0 and CashEntry.objects.count() == 0


def test_create_is_atomic(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(CashEntry.objects, "create", boom)
    with pytest.raises(RuntimeError):
        make_loan()
    assert Loan.objects.count() == 0


def edit(loan, **over):
    args = dict(customer=loan.customer, principal=loan.principal, term_months=loan.term_months,
                monthly_payment=loan.monthly_payment, start_date=loan.start_date, purpose=loan.purpose, note=loan.note)
    return services.update_loan(loan, **{**args, **over})


def test_edit_principal_updates_same_entry():
    loan = make_loan(principal="1000")
    edit(loan, principal=D("1300"))
    assert CashEntry.objects.filter(loan=loan).count() == 1
    assert treasury.available_lending() == D("-1300")


def test_edit_start_date_moves_entry_and_payment_due_dates():
    loan = make_loan(term=6, months_ago=2)
    pay(loan, 2)
    new_start = add_months(loan.start_date, -1)
    edit(loan, start_date=new_start)
    assert CashEntry.objects.get(loan=loan, kind="loan_disbursed").date == new_start
    assert list(loan.payments.values_list("due_date", flat=True)) == [add_months(new_start, 1), add_months(new_start, 2)]


def test_edit_term_below_paid_count_rejected():
    loan = make_loan(term=6, months_ago=3)
    pay(loan, 3)
    with pytest.raises(ValidationError):
        edit(loan, term_months=2)


def test_edit_term_down_to_paid_count_completes_loan():
    loan = make_loan(term=6, months_ago=3)
    pay(loan, 3)
    edit(loan, term_months=3)
    loan.refresh_from_db()
    assert loan.status == "completed" and loan.completed_at == loan.payments.last().paid_on


# ───────── schedule ─────────
def test_schedule_is_generated_not_stored_and_has_one_row_per_month():
    loan = make_loan(term=6)
    rows = services.build_schedule(loan)
    assert [r.no for r in rows] == [1, 2, 3, 4, 5, 6]
    assert rows[0].due_date == add_months(loan.start_date, 1)
    assert Payment.objects.count() == 0


def test_installment_statuses():
    t = today()
    s = lambda due, paid=False, late=False, active=True: services.installment_status(due=due, paid=paid, late=late, loan_active=active, today=t)
    assert s(t - timedelta(days=1)) == "overdue"
    assert s(t) == "due_soon"
    assert s(t + timedelta(days=7)) == "due_soon"
    assert s(t + timedelta(days=8)) == "upcoming"
    assert s(t - timedelta(days=30), paid=True) == "paid"
    assert s(t - timedelta(days=30), paid=True, late=True) == "paid_late"
    assert s(t - timedelta(days=30), active=False) == "upcoming"  # only active loans go overdue


def test_schedule_reflects_payments():
    loan = make_loan(term=6, months_ago=3)
    pay(loan, 1)
    pay(loan, 1, is_late=True)
    st = [r.status for r in services.build_schedule(loan)]
    assert st[:3] == ["paid", "paid_late", "overdue"]


# ───────── health: one rule everywhere ─────────
def test_health_active():
    assert services.loan_health(make_loan()) == "active"


def test_health_delayed_when_overdue():
    assert services.loan_health(make_loan(months_ago=2)) == "delayed"


def test_health_delayed_when_paid_late():
    loan = make_loan(months_ago=1)
    pay(loan, 1, is_late=True)
    assert services.loan_health(loan) == "delayed"


def test_health_not_delayed_when_caught_up():
    loan = make_loan(months_ago=2)
    pay(loan, 2)
    assert services.loan_health(loan) == "active"


def test_paid_after_due_date_is_not_late_unless_ticked():
    loan = make_loan(months_ago=2)
    p = services.record_payment(loan, paid_on=today())
    assert p.days_after_due > 0 and p.is_late is False
    assert services.loan_health(loan) == "delayed"  # month 2 still overdue, but not because of month 1


def test_health_completed_and_cancelled_win():
    done = make_loan(term=2, months_ago=5)
    pay(done, 2, is_late=True)
    assert services.loan_health(done) == "completed"
    c = make_loan(months_ago=5)
    services.cancel_loan(c)
    assert services.loan_health(c) == "cancelled"


def test_overdue_months_count():
    assert services.overdue_months(make_loan(months_ago=3, term=10)) == 3


# ───────── recording payments ─────────
def test_record_payment_defaults_and_ledger():
    loan = make_loan(monthly="120")
    p = services.record_payment(loan)
    assert (p.installment_no, p.amount, p.paid_on, p.is_late) == (1, D("120"), today(), False)
    assert p.due_date == loan.due_date(1)
    entry = CashEntry.objects.get(payment=p)
    assert (entry.account, entry.amount, entry.kind) == ("LENDING", D("120"), "payment_received")
    assert treasury.available_lending() == D("-1000") + D("120")


def test_installment_numbers_follow_paid_count():
    loan = make_loan()
    assert [p.installment_no for p in pay(loan, 3)] == [1, 2, 3]


def test_amount_can_differ_from_monthly():
    loan = make_loan(monthly="120")
    p = services.record_payment(loan, amount=D("75.50"))
    assert p.amount == D("75.50") and loan.remaining == D("1200") - D("75.50")


def test_last_payment_completes_loan():
    loan = make_loan(term=2, months_ago=2)
    pay(loan, 1)
    assert loan.status == "active"
    on = today() - timedelta(days=1)
    services.record_payment(loan, paid_on=on)
    loan.refresh_from_db()
    assert loan.status == "completed" and loan.completed_at == on


def test_cannot_pay_non_active_or_over_term():
    loan = make_loan(term=1)
    services.record_payment(loan)
    with pytest.raises(ValidationError):
        services.record_payment(loan)  # completed
    c = make_loan()
    services.cancel_loan(c)
    with pytest.raises(ValidationError):
        services.record_payment(c)


@pytest.mark.parametrize("amount", [D("0"), D("-1")])
def test_payment_amount_must_be_positive(amount):
    loan = make_loan()
    with pytest.raises(ValidationError):
        services.record_payment(loan, amount=amount)
    assert Payment.objects.count() == 0


def test_record_payment_is_atomic(monkeypatch):
    loan = make_loan()
    real = CashEntry.objects.create

    def fail_for_payments(**kw):
        if kw.get("kind") == "payment_received":
            raise RuntimeError("boom")
        return real(**kw)

    monkeypatch.setattr(CashEntry.objects, "create", fail_for_payments)
    with pytest.raises(RuntimeError):
        services.record_payment(loan)
    assert Payment.objects.count() == 0


# ───────── deleting payments ─────────
def test_only_latest_payment_can_be_deleted():
    loan = make_loan()
    first, second = pay(loan, 2)
    with pytest.raises(ValidationError):
        services.delete_payment(first)
    services.delete_payment(second)
    assert loan.paid_count == 1


def test_delete_payment_removes_its_cash_entry():
    loan = make_loan()
    (p,) = pay(loan, 1)
    services.delete_payment(p)
    assert CashEntry.objects.filter(kind="payment_received").count() == 0
    assert treasury.available_lending() == D("-1000")


def test_deleting_final_payment_reopens_loan():
    loan = make_loan(term=2, months_ago=2)
    _, last = pay(loan, 2)
    loan.refresh_from_db()
    assert loan.status == "completed"
    services.delete_payment(last)
    loan.refresh_from_db()
    assert loan.status == "active" and loan.completed_at is None


# ───────── status changes ─────────
def test_manual_complete_adds_no_payments_and_can_reopen():
    loan = make_loan()
    services.complete_loan(loan)
    assert loan.status == "completed" and loan.completed_at == today() and Payment.objects.count() == 0
    services.reopen_loan(loan)
    assert loan.status == "active" and loan.completed_at is None


def test_status_change_guards():
    loan = make_loan()
    with pytest.raises(ValidationError):
        services.reopen_loan(loan)
    services.cancel_loan(loan)
    for fn in (services.complete_loan, services.cancel_loan, services.reopen_loan):
        with pytest.raises(ValidationError):
            fn(loan)


def test_delete_only_without_payments():
    loan = make_loan()
    services.delete_loan(loan)
    assert Loan.objects.count() == 0 and CashEntry.objects.count() == 0
    other = make_loan()
    pay(other, 1)
    with pytest.raises(ValidationError):
        services.delete_loan(other)
    assert Loan.objects.count() == 1


def test_cancel_keeps_cash_history():
    loan = make_loan()
    pay(loan, 1)
    before = treasury.available_lending()
    services.cancel_loan(loan)
    assert treasury.available_lending() == before


def test_customer_with_loans_is_protected(db):
    from django.db.models import ProtectedError

    loan = make_loan()
    with pytest.raises(ProtectedError):
        loan.customer.delete()


def test_payment_preview():
    loan = make_loan(term=2, monthly="100")
    pay(loan, 1)
    p = services.payment_preview(loan, None)
    assert p["number"] == 2 and p["completes"] and p["remaining_after"] == D("0")
