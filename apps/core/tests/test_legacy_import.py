import sqlite3
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.core import legacy
from apps.customers.models import Customer
from apps.loans import services
from apps.loans.models import Loan, Payment
from apps.treasury import selectors as treasury
from apps.treasury.models import CashEntry, Transfer

pytestmark = pytest.mark.django_db
D = Decimal


def make_old_db(path, *, balance=None, investment_currency=True, drop=(), extra_payments=False):
    """A stand-in for the old app's db.sqlite3 using the table names from the spec."""
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE user_customer (id integer primary key, name text, surname text);
    CREATE TABLE loan_loan (id integer primary key, loan_id text, customer_id integer, amount integer,
        monthly_payment integer, term integer, start date, is_completed bool, note text);
    CREATE TABLE loan_payment (id integer primary key, loan_id integer, paid_at datetime, is_not_delayed bool);
    CREATE TABLE loan_investment (id integer primary key, amount integer %s, date date);
    CREATE TABLE loan_transfer (id integer primary key, from_currency text, to_currency text, from_amount real, to_amount real, date date);
    CREATE TABLE loan_availablecash (id integer primary key, balance integer);
    """ % (", currency text" if investment_currency else ""))
    db.executemany("INSERT INTO user_customer VALUES (?,?,?)", [(1, "Aysel", "Mammadova"), (2, "Rashad", "Aliyev")])
    db.executemany("INSERT INTO loan_loan VALUES (?,?,?,?,?,?,?,?,?)", [
        (1, "A1B2C3", 1, 1000, 120, 10, "2025-01-31", 0, "pays cash"),
        (2, "D4E5F6", 2, 600, 310, 2, "2025-02-10", 1, ""),
    ])
    pays = [
        (1, 1, "2025-03-04 22:30:00", 0),        # 22:30 UTC = 02:30 on 5 March in Baku, and late
        (2, 1, "2025-02-28 10:00:00", 1),        # earlier date but higher id: must become installment 1
        (3, 1, "2025-04-30", 1),
        (4, 2, "2025-03-10 09:00:00", 1),
        (5, 2, "2025-04-10 09:00:00", 1),
    ]
    if extra_payments:
        pays.append((6, 2, "2025-05-10 09:00:00", 1))
    db.executemany("INSERT INTO loan_payment VALUES (?,?,?,?)", pays)
    inv = [(1, 500, "USD", "2025-01-01"), (2, -100, "AZN", "2025-06-01"), (3, 2000, "AZN", "2025-01-02")] if investment_currency else [(1, 500, "2025-01-01")]
    db.executemany(f"INSERT INTO loan_investment VALUES ({'?,?,?,?' if investment_currency else '?,?,?'})", inv)
    db.execute("INSERT INTO loan_transfer VALUES (1, 'AZN', 'USD', 1700, 1000, '2025-02-01')")      # AZN → USD
    db.execute("INSERT INTO loan_transfer VALUES (2, 'CSH', 'AZN', 500, 500, '2025-02-02')")        # CSH = Available AZN
    if balance is not None:
        db.execute("INSERT INTO loan_availablecash VALUES (1, ?)", (balance,))
    for t in drop:
        db.execute(f"DROP TABLE {t}")
    db.commit()
    db.close()
    return path


# Rebuilt LENDING: -1000 (loan 1) -600 (loan 2) +120*3 +310*2 -500 (CSH→AZN transfer)
REBUILT = D("-1000") - D("600") + D("360") + D("620") - D("500")


@pytest.fixture
def old(tmp_path):
    return make_old_db(tmp_path / "old.sqlite3", balance=2000)


# ───────── mapping ─────────
def test_customers_loans_and_codes(old):
    r = legacy.run_import(old)
    assert r.counts["customers"] == 2 and r.counts["loans"] == 2
    aysel = Customer.objects.get(first_name="Aysel")
    assert aysel.last_name == "Mammadova"
    loan = Loan.objects.get(code="A1B2C3")                                  # the old 6-character ID is kept
    assert (loan.customer, loan.principal, loan.monthly_payment, loan.term_months) == (aysel, D("1000"), D("120"), 10)
    assert str(loan.start_date) == "2025-01-31" and loan.status == "active" and loan.note == "pays cash"
    done = Loan.objects.get(code="D4E5F6")
    assert done.status == "completed" and str(done.completed_at) == "2025-04-10"   # date of its last payment


def test_each_loan_gets_a_disbursement_entry(old):
    legacy.run_import(old)
    entries = CashEntry.objects.filter(kind="loan_disbursed")
    assert sorted(e.amount for e in entries) == [D("-1000"), D("-600")]
    assert all(e.account == "LENDING" and e.loan_id for e in entries)
    assert str(CashEntry.objects.get(loan__code="A1B2C3", kind="loan_disbursed").date) == "2025-01-31"


def test_payments_numbered_by_date_with_monthly_amount_and_late_flag(old):
    legacy.run_import(old)
    ps = list(Payment.objects.filter(loan__code="A1B2C3").order_by("installment_no"))
    assert [p.installment_no for p in ps] == [1, 2, 3]
    assert [str(p.paid_on) for p in ps] == ["2025-02-28", "2025-03-05", "2025-04-30"]       # id order ≠ date order
    assert all(p.amount == D("120") for p in ps)                                           # amount = loan's monthly payment
    assert [p.is_late for p in ps] == [False, True, False]                                  # is_late = not is_not_delayed
    assert [str(p.due_date) for p in ps] == ["2025-02-28", "2025-03-31", "2025-04-30"]      # copied from the schedule
    assert CashEntry.objects.filter(kind="payment_received").count() == 5


def test_utc_timestamps_are_converted_to_baku_dates(old):
    legacy.run_import(old)
    assert str(Payment.objects.get(loan__code="A1B2C3", installment_no=2).paid_on) == "2025-03-05"


def test_investments_and_cash_outs(old):
    r = legacy.run_import(old)
    assert r.counts["investments"] == 2 and r.counts["cash_outs"] == 1
    assert CashEntry.objects.get(kind="investment", account="USD").amount == D("500")
    out = CashEntry.objects.get(kind="cash_out")
    assert (out.account, out.amount) == ("AZN", D("-100"))                                  # stored as cash_out, signed negative
    assert treasury.balance("USD") == D("1500")                                             # 500 + 1000 from the transfer


def test_transfers_and_csh_maps_to_lending(old):
    r = legacy.run_import(old)
    assert r.counts["transfers"] == 2 and Transfer.objects.count() == 2
    t = Transfer.objects.get(from_account="LENDING")
    assert (t.to_account, t.from_amount, t.to_amount) == ("AZN", D("500"), D("500"))
    assert t.cash_entries.count() == 2
    usd = Transfer.objects.get(to_account="USD")
    assert usd.rate == D("0.588235") and usd.from_account == "AZN"


# ───────── cash reconciliation ─────────
def test_adjustment_entry_matches_the_old_available_cash(old):
    r = legacy.run_import(old)
    assert r.old_cash_balance == D("2000") and r.new_lending_before_adjustment == REBUILT
    assert r.adjustment == D("2000") - REBUILT and r.counts["adjustments"] == 1
    adj = CashEntry.objects.get(kind="adjustment")
    assert adj.account == "LENDING" and adj.amount == D("2000") - REBUILT
    assert treasury.available_lending() == D("2000")


def test_no_adjustment_when_the_balances_already_agree(tmp_path):
    path = make_old_db(tmp_path / "old.sqlite3", balance=int(REBUILT))
    r = legacy.run_import(path)
    assert r.adjustment == 0 and not CashEntry.objects.filter(kind="adjustment").exists()


def test_old_balance_row_itself_is_not_imported(old):
    legacy.run_import(old)
    assert CashEntry.objects.count() == 2 + 5 + 3 + 4 + 1   # disbursements, payments, investments, 2 transfers × 2, adjustment


def test_missing_available_cash_table_only_warns(tmp_path):
    path = make_old_db(tmp_path / "old.sqlite3", balance=1, drop=["loan_availablecash"])
    r = legacy.run_import(path)
    assert any("loan_availablecash" in w for w in r.warnings) and r.adjustment == 0


# ───────── dry run, safety and errors ─────────
def test_dry_run_reports_but_saves_nothing(old):
    r = legacy.run_import(old, dry_run=True)
    assert r.counts["loans"] == 2 and r.balances["LENDING"] == D("2000")
    assert Customer.objects.count() == 0 and Loan.objects.count() == 0 and CashEntry.objects.count() == 0


def test_refuses_to_import_into_a_database_with_data(old):
    Customer.objects.create(first_name="Existing", last_name="One")
    with pytest.raises(legacy.LegacyError, match="already has data"):
        legacy.run_import(old)
    assert Customer.objects.count() == 1
    legacy.run_import(old, allow_non_empty=True)
    assert Customer.objects.count() == 3


def test_running_twice_is_blocked_so_nothing_is_duplicated(old):
    legacy.run_import(old)
    with pytest.raises(legacy.LegacyError):
        legacy.run_import(old)
    assert Loan.objects.count() == 2


def test_unknown_column_stops_with_the_real_columns_listed_and_saves_nothing(tmp_path):
    path = tmp_path / "bad.sqlite3"
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE user_customer (id integer primary key, full_name text);
                        INSERT INTO user_customer VALUES (1, 'Aysel Mammadova');""")
    db.commit(); db.close()
    with pytest.raises(legacy.LegacyError, match="id, full_name"):
        legacy.run_import(path)
    assert Customer.objects.count() == 0


def test_error_midway_rolls_everything_back(tmp_path):
    path = make_old_db(tmp_path / "old.sqlite3", balance=1)
    db = sqlite3.connect(path)
    db.execute("INSERT INTO loan_transfer VALUES (3, 'AZN', 'GBP', 10, 5, '2025-03-01')")   # unknown currency
    db.commit(); db.close()
    with pytest.raises(legacy.LegacyError, match="GBP"):
        legacy.run_import(path)
    assert Customer.objects.count() == 0 and Loan.objects.count() == 0 and CashEntry.objects.count() == 0


def test_loan_pointing_at_unknown_customer(tmp_path):
    path = make_old_db(tmp_path / "old.sqlite3")
    db = sqlite3.connect(path); db.execute("UPDATE loan_loan SET customer_id = 99 WHERE id = 1"); db.commit(); db.close()
    with pytest.raises(legacy.LegacyError, match="unknown customer"):
        legacy.run_import(path)


def test_more_payments_than_months_are_skipped_with_a_warning(tmp_path):
    path = make_old_db(tmp_path / "old.sqlite3", extra_payments=True)
    r = legacy.run_import(path)
    assert Payment.objects.filter(loan__code="D4E5F6").count() == 2 and any("more payments than months" in w for w in r.warnings)


def test_payments_may_reference_the_loan_by_its_code(tmp_path):
    path = make_old_db(tmp_path / "old.sqlite3")
    db = sqlite3.connect(path)
    db.execute("UPDATE loan_payment SET loan_id = 'A1B2C3' WHERE loan_id = 1")
    db.commit(); db.close()
    legacy.run_import(path)
    assert Payment.objects.filter(loan__code="A1B2C3").count() == 3


def test_investments_without_a_currency_column_go_to_the_azn_reserve(tmp_path):
    path = make_old_db(tmp_path / "old.sqlite3", investment_currency=False)
    legacy.run_import(path)
    assert CashEntry.objects.get(kind="investment", account="AZN").amount == D("500")


def test_missing_file_is_a_clear_error(tmp_path):
    with pytest.raises(legacy.LegacyError):
        legacy.run_import(tmp_path / "nope.sqlite3")
    assert not (tmp_path / "nope.sqlite3").exists()          # read-only open must not create it


def test_the_old_database_is_never_modified(old):
    before = old.read_bytes()
    legacy.run_import(old)
    assert old.read_bytes() == before


def test_imported_data_behaves_like_native_data(old):
    legacy.run_import(old)
    loan = Loan.objects.get(code="A1B2C3")
    assert loan.paid_count == 3 and loan.remaining == D("1200") - D("360")
    assert services.loan_health(loan) == "delayed"                                           # a late payment and overdue months
    services.record_payment(loan, paid_on=services.timezone.localdate())
    assert loan.payments.count() == 4
    assert loan.get_absolute_url().endswith("A1B2C3/")


# ───────── the management command ─────────
def run_cmd(*args):
    out = StringIO()
    call_command("import_legacy", *args, stdout=out)
    return out.getvalue()


def test_command_dry_run_prints_the_comparison_summary(old):
    text = run_cmd("--db", str(old), "--dry-run")
    for expected in ["DRY RUN", "customers", "loans", "payments", "LENDING", "USD", "Old available cash", "Adjustment entry added"]:
        assert expected in text
    assert Loan.objects.count() == 0


def test_command_real_run_saves(old):
    assert "Import finished" in run_cmd("--db", str(old))
    assert Loan.objects.count() == 2


def test_command_schema_lists_the_old_columns(old):
    text = run_cmd("--db", str(old), "--schema")
    assert "loan_loan: id, loan_id, customer_id, amount" in text and "user_customer: id, name, surname" in text


def test_command_reports_failures_as_command_errors(tmp_path):
    with pytest.raises(CommandError, match="nothing was saved"):
        run_cmd("--db", str(tmp_path / "missing.sqlite3"))
