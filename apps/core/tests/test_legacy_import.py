"""import_legacy against a small stand-in for the old app's db.sqlite3 (same tables and columns as the real one)."""
import sqlite3
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.customers.models import Customer
from apps.loans import services
from apps.loans.models import Loan, Payment
from apps.treasury import selectors as treasury
from apps.treasury.models import CashEntry, Transfer

pytestmark = pytest.mark.django_db
D = Decimal


def make_old_db(path, *, balance=2000):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE user_customer (id integer primary key, name text, surname text, created_at datetime, updated_at datetime);
    CREATE TABLE loan_loan (id integer primary key, amount integer, term integer, start datetime, updated datetime,
        customer_id integer, monthly_payment integer, is_completed bool, loan_id text, note text);
    CREATE TABLE loan_payment (id integer primary key, loan_id integer, is_not_delayed bool, paid_at datetime);
    CREATE TABLE loan_investment (id integer primary key, amount integer, added_at datetime, note text, created_at datetime, currency text);
    CREATE TABLE loan_transfer (id integer primary key, from_currency text, to_currency text, from_amount integer,
        to_amount integer, rate real, transferred_at datetime, note text, created_at datetime);
    CREATE TABLE loan_availablecash (id integer primary key, balance integer, updated datetime);
    """)
    db.executemany("INSERT INTO user_customer VALUES (?,?,?,?,?)", [
        (1, " Aysel ", "Mammadova", "2024-03-05 08:00:00.123456", "2024-03-05 08:00:00"),
        (2, "Rashad", "Aliyev", "2024-06-01 10:00:00", "2024-06-01 10:00:00")])
    db.executemany("INSERT INTO loan_loan VALUES (?,?,?,?,?,?,?,?,?,?)", [
        (1, 1000, 10, "2025-01-31 21:30:00.5", "x", 1, 120, 0, "A1B2C3", "pays cash"),   # 21:30 UTC = 01:30 on 1 Feb in Baku
        (2, 600, 2, "2025-02-10 09:00:00", "x", 2, 310, 1, "D4E5F6", None)])
    db.executemany("INSERT INTO loan_payment VALUES (?,?,?,?)", [
        (1, 1, 0, "2025-03-04 22:30:00.1"), (2, 1, 1, "2025-02-28 10:00:00"), (3, 1, 1, "2025-04-30 10:00:00"),
        (4, 2, 1, "2025-03-10 09:00:00"), (5, 2, 1, "2025-04-10 09:00:00")])
    db.executemany("INSERT INTO loan_investment VALUES (?,?,?,?,?,?)", [
        (1, 500, "2025-01-01 09:00:00", "gift", "x", "USD"), (2, -100, "2025-06-01 09:00:00", None, "x", "AZN"),
        (3, 2000, "2025-01-02 09:00:00", "", "x", "AZN"), (4, 0, "2025-01-03 09:00:00", "", "x", "EUR")])
    db.executemany("INSERT INTO loan_transfer VALUES (?,?,?,?,?,?,?,?,?)", [
        (1, "AZN", "USD", 1700, 1000, 0.588235, "2025-02-01 09:00:00", "buy usd", "x"),
        (2, "CSH", "AZN", 500, 500, 1.0, "2025-02-02 09:00:00", None, "x")])
    db.execute("INSERT INTO loan_availablecash VALUES (1, ?, 'x')", (balance,))
    db.commit(); db.close()
    return path


REBUILT = D("-1000") - D("600") + D("360") + D("620") - D("500")     # Available AZN from history


@pytest.fixture
def old(tmp_path):
    return make_old_db(tmp_path / "old.sqlite3")


def run(*args):
    out = StringIO()
    call_command("import_legacy", *args, stdout=out)
    return out.getvalue()


def test_customers_keep_names_and_original_since_date(old):
    run("--db", str(old))
    aysel = Customer.objects.get(last_name="Mammadova")
    assert aysel.first_name == "Aysel" and str(aysel.created_at.date()) == "2024-03-05"


def test_loans_keep_their_old_codes_and_status(old):
    run("--db", str(old))
    loan = Loan.objects.get(code="A1B2C3")
    assert (loan.principal, loan.monthly_payment, loan.term_months, loan.status, loan.note) == (D("1000"), D("120"), 10, "active", "pays cash")
    done = Loan.objects.get(code="D4E5F6")
    assert done.status == "completed" and str(done.completed_at) == "2025-04-10" and done.note == ""


def test_start_date_is_converted_from_utc_to_baku_time(old):
    run("--db", str(old))
    loan = Loan.objects.get(code="A1B2C3")
    assert str(loan.start_date) == "2025-02-01"                      # created late evening UTC → next day in Baku
    assert str(loan.due_date(1)) == "2025-03-01"                     # its due dates move with it
    assert str(CashEntry.objects.get(loan=loan, kind="loan_disbursed").date) == "2025-02-01"


def test_payments_numbered_by_date_amount_is_the_monthly_payment_and_late_is_inverted(old):
    run("--db", str(old))
    ps = list(Payment.objects.filter(loan__code="A1B2C3").order_by("installment_no"))
    assert [str(p.paid_on) for p in ps] == ["2025-02-28", "2025-03-04", "2025-04-30"]   # id order ≠ date order
    assert all(p.amount == D("120") for p in ps) and [p.is_late for p in ps] == [False, True, False]
    assert CashEntry.objects.filter(kind="payment_received").count() == 5


def test_investments_cash_outs_and_zero_amounts(old):
    run("--db", str(old))
    assert CashEntry.objects.get(kind="investment", account="USD").note == "gift"
    out = CashEntry.objects.get(kind="cash_out")
    assert (out.account, out.amount) == ("AZN", D("-100"))
    assert not CashEntry.objects.filter(account="EUR").exists()       # the zero-amount row is skipped


def test_transfers_with_csh_mapped_to_available_azn(old):
    run("--db", str(old))
    assert Transfer.objects.count() == 2
    t = Transfer.objects.get(from_account="LENDING")
    assert (t.to_account, t.from_amount, t.to_amount, t.rate) == ("AZN", D("500"), D("500"), D("1"))
    assert t.cash_entries.count() == 2
    assert Transfer.objects.get(to_account="USD").rate == D("0.588235")


def test_one_adjustment_makes_available_azn_match_the_old_balance(old):
    text = run("--db", str(old))
    adj = CashEntry.objects.get(kind="adjustment")
    assert adj.account == "LENDING" and adj.amount == D("2000") - REBUILT and adj.date == timezone.localdate()
    assert treasury.available_lending() == D("2000")
    assert "Added one adjustment" in text


def test_no_adjustment_when_balances_already_agree(tmp_path):
    run("--db", str(make_old_db(tmp_path / "o.sqlite3", balance=int(REBUILT))))
    assert not CashEntry.objects.filter(kind="adjustment").exists()


def test_summary_lists_counts_balances_and_remaining(old):
    text = run("--db", str(old), "--dry-run")
    for expected in ["Customers: 2", "Loans:     2 (1 active, 1 completed)", "Payments:  5", "Transfers: 2", "LENDING", "2,000.00",
                     "Remaining balance on active loans: 840.00"]:     # 10×120 − 3×120
        assert expected in text


def test_future_dated_payment_is_reported_not_blocked(tmp_path):
    path = make_old_db(tmp_path / "o.sqlite3")
    db = sqlite3.connect(path); db.execute("UPDATE loan_payment SET paid_at = '2099-01-01 10:00:00' WHERE id = 3"); db.commit(); db.close()
    assert "dated in the future" in run("--db", str(path)) and Payment.objects.count() == 5


def test_more_payments_than_term_is_reported(tmp_path):
    path = make_old_db(tmp_path / "o.sqlite3")
    db = sqlite3.connect(path); db.execute("UPDATE loan_loan SET term = 2 WHERE id = 1"); db.commit(); db.close()
    assert "3 payments but term is 2" in run("--db", str(path))


def test_dry_run_saves_nothing(old):
    assert "nothing saved" in run("--db", str(old), "--dry-run")
    assert not (Customer.objects.exists() or Loan.objects.exists() or CashEntry.objects.exists() or Transfer.objects.exists())


def test_refuses_a_database_that_already_has_data_and_never_imports_twice(old):
    run("--db", str(old))
    with pytest.raises(CommandError, match="already has customers or loans"):
        run("--db", str(old))
    assert Loan.objects.count() == 2


def test_allow_existing_overrides_the_guard(old):
    Customer.objects.create(first_name="Existing", last_name="One")
    run("--db", str(old), "--allow-existing")
    assert Customer.objects.count() == 3


def test_failure_midway_saves_nothing(tmp_path):
    path = make_old_db(tmp_path / "o.sqlite3")
    db = sqlite3.connect(path); db.execute("INSERT INTO loan_transfer VALUES (3,'AZN','GBP',10,5,0.5,'2025-03-01 09:00:00',NULL,'x')"); db.commit(); db.close()
    with pytest.raises(KeyError):
        run("--db", str(path))
    assert not (Customer.objects.exists() or Loan.objects.exists() or CashEntry.objects.exists())


def test_the_old_database_is_never_modified_or_created(old, tmp_path):
    before = old.read_bytes()
    run("--db", str(old))
    assert old.read_bytes() == before
    with pytest.raises(CommandError, match="Can't open"):
        run("--db", str(tmp_path / "missing.sqlite3"))
    assert not (tmp_path / "missing.sqlite3").exists()


def test_schema_option_prints_the_old_columns(old):
    text = run("--db", str(old), "--schema")
    assert "loan_loan: id, amount, term, start" in text and "loan_transfer:" in text
    assert not Customer.objects.exists()


def test_imported_data_behaves_like_native_data(old):
    run("--db", str(old))
    loan = Loan.objects.get(code="A1B2C3")
    assert loan.paid_count == 3 and loan.remaining == D("840")
    assert services.loan_health(loan) == "delayed"                   # a late payment on record
    services.record_payment(loan, paid_on=timezone.localdate())
    assert loan.payments.count() == 4 and loan.get_absolute_url().endswith("/A1B2C3/")
