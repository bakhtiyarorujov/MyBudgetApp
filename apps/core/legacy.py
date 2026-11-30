"""Import from the old Budget app's db.sqlite3 (read-only).

The mapping is the one in the spec ("Importing data from the current app"). The exact old column
names were not available when this was written, so every column is looked up from a list of likely
names; if one cannot be found the importer stops and prints the table's real columns.
"""
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.customers.models import Customer
from apps.loans.models import Loan, Payment
from apps.treasury import services as treasury_services
from apps.treasury.models import CashEntry, Transfer

BAKU = ZoneInfo("Asia/Baku")
ACCOUNT_ALIASES = {"CSH": "LENDING", "CASH": "LENDING", "LENDING": "LENDING", "AZN": "AZN", "USD": "USD", "EUR": "EUR"}


class LegacyError(Exception):
    pass


class DryRun(Exception):
    """Raised at the end of a dry run to roll everything back."""


@dataclass
class Report:
    counts: dict = field(default_factory=lambda: defaultdict(int))
    warnings: list = field(default_factory=list)
    old_cash_balance: Decimal | None = None
    new_lending_before_adjustment: Decimal | None = None
    adjustment: Decimal = Decimal("0")
    balances: dict = field(default_factory=dict)
    totals: dict = field(default_factory=dict)


# ───────────────────────── reading the old database ─────────────────────────
class Legacy:
    def __init__(self, path):
        try:
            self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        except sqlite3.OperationalError as exc:
            raise LegacyError(f"Cannot open {path}: {exc}")
        self.db.row_factory = sqlite3.Row
        self.tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def columns(self, table):
        return [r[1] for r in self.db.execute(f'PRAGMA table_info("{table}")')]

    def has(self, table):
        return table in self.tables

    def rows(self, table, order=None):
        if not self.has(table):
            raise LegacyError(f"Table {table} not found. Tables present: {', '.join(sorted(self.tables))}")
        return self.db.execute(f'SELECT * FROM "{table}"' + (f" ORDER BY {order}" if order else "")).fetchall()

    def schema(self):
        return {t: self.columns(t) for t in sorted(self.tables) if t.startswith(("user_", "loan_"))}


def pick(row, table, names, required=True):
    """Value of the first matching column among `names` (case-insensitive)."""
    keys = {k.lower(): k for k in row.keys()}
    for n in names:
        if n.lower() in keys:
            return row[keys[n.lower()]]
    if required:
        raise LegacyError(f"Could not find any of {names} in {table}; its columns are: {', '.join(row.keys())}")
    return None


def to_decimal(value, what="amount") -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError):
        raise LegacyError(f"Bad {what}: {value!r}")


def to_date(value, *, utc_datetime=False) -> date:
    """A date column, or a datetime stored in UTC (converted to Baku time so an evening payment keeps its day)."""
    if value is None or value == "":
        raise LegacyError("Missing date")
    if isinstance(value, (int, float)):
        value = datetime.fromtimestamp(value, dt_timezone.utc).isoformat()
    text = str(value).strip().replace("Z", "+00:00")
    if len(text) <= 10:
        return date.fromisoformat(text)
    dt = datetime.fromisoformat(text.replace(" ", "T", 1))
    if utc_datetime:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_timezone.utc)
        return dt.astimezone(BAKU).date()
    return dt.date()


def truthy(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "t", "yes")


# ───────────────────────── the import ─────────────────────────
def run_import(path, *, dry_run=False, allow_non_empty=False, today: date | None = None) -> Report:
    today = today or timezone.localdate()
    legacy = Legacy(path)
    report = Report()
    if not allow_non_empty and (Customer.objects.exists() or Loan.objects.exists() or CashEntry.objects.exists()):
        raise LegacyError("The new database already has data. Import into an empty database (or pass --allow-non-empty).")
    try:
        with transaction.atomic():
            _import_all(legacy, report, today)
            report.balances = {a: treasury_balance(a) for a in ("LENDING", "AZN", "USD", "EUR")}
            report.totals = {
                "principal": Loan.objects.aggregate(s=Sum("principal"))["s"] or Decimal("0"),
                "payments": Payment.objects.aggregate(s=Sum("amount"))["s"] or Decimal("0"),
            }
            if dry_run:
                raise DryRun
    except DryRun:
        pass
    return report


def treasury_balance(account):
    from apps.treasury.selectors import balance

    return balance(account)


def _import_all(legacy: Legacy, report: Report, today: date):
    customers = _customers(legacy, report)
    _loans_and_payments(legacy, report, customers)
    _investments(legacy, report, today)
    _transfers(legacy, report, today)
    _reconcile_cash(legacy, report, today)


def _customers(legacy, report) -> dict:
    mapping = {}
    for row in legacy.rows("user_customer", "id"):
        first = (pick(row, "user_customer", ["name", "first_name"]) or "").strip()
        last = (pick(row, "user_customer", ["surname", "last_name"]) or "").strip()
        if not first and not last:
            report.warnings.append(f"user_customer {row['id']} has no name; imported as '?'")
            first = "?"
        mapping[row["id"]] = Customer.objects.create(first_name=first or "?", last_name=last)
        report.counts["customers"] += 1
    return mapping


def _loans_and_payments(legacy, report, customers):
    payments_by_loan = defaultdict(list)
    for row in legacy.rows("loan_payment", "id"):
        loan_ref = pick(row, "loan_payment", ["loan_id", "loan"])
        payments_by_loan[loan_ref].append(row)

    for row in legacy.rows("loan_loan", "id"):
        code = str(pick(row, "loan_loan", ["loan_id", "code"])).strip()
        owner = pick(row, "loan_loan", ["customer_id", "customer", "borrower_id"])
        if owner not in customers:
            raise LegacyError(f"Loan {code} refers to an unknown customer id {owner!r}")
        principal = to_decimal(pick(row, "loan_loan", ["amount", "principal"]), "loan amount")
        monthly = to_decimal(pick(row, "loan_loan", ["monthly_payment", "monthly"]), "monthly payment")
        term = int(pick(row, "loan_loan", ["term", "term_months"]))
        start = to_date(pick(row, "loan_loan", ["start", "start_date"]))
        done = truthy(pick(row, "loan_loan", ["is_completed", "completed"]))
        if not 1 <= term <= 60:
            report.warnings.append(f"Loan {code}: term {term} is outside 1-60 months (imported as is)")
        loan = Loan.objects.create(
            code=code, customer=customers[owner], principal=principal, term_months=term, monthly_payment=monthly,
            start_date=start, status=Loan.Status.COMPLETED if done else Loan.Status.ACTIVE,
            note=(pick(row, "loan_loan", ["note", "notes"], required=False) or ""),
        )
        CashEntry.objects.create(account="LENDING", amount=-principal, kind="loan_disbursed", date=start, loan=loan, note=code)
        report.counts["loans"] += 1

        # old key may be the numeric id or the 6-character loan_id
        pays = payments_by_loan.get(row["id"], []) + payments_by_loan.get(code, [])
        dated = sorted(((to_date(pick(p, "loan_payment", ["paid_at", "paid_on", "date"]), utc_datetime=True), p["id"], p) for p in pays),
                       key=lambda t: (t[0], t[1]))
        last_paid = None
        for n, (paid_on, _pid, p) in enumerate(dated, start=1):
            if n > term:
                report.warnings.append(f"Loan {code}: more payments than months; payment on {paid_on} skipped")
                continue
            payment = Payment.objects.create(
                loan=loan, installment_no=n, amount=monthly, paid_on=paid_on, due_date=loan.due_date(n),
                is_late=not truthy(pick(p, "loan_payment", ["is_not_delayed", "on_time"])),
            )
            CashEntry.objects.create(account="LENDING", amount=monthly, kind="payment_received", date=paid_on,
                                     loan=loan, payment=payment, note=code)
            last_paid = paid_on
            report.counts["payments"] += 1
        if done:
            loan.completed_at = last_paid or start
            loan.save(update_fields=["completed_at"])


def _account(value, report, what):
    key = str(value or "AZN").strip().upper()
    if key not in ACCOUNT_ALIASES:
        raise LegacyError(f"Unknown pot/currency {value!r} in {what}")
    return ACCOUNT_ALIASES[key]


def _investments(legacy, report, today):
    if not legacy.has("loan_investment"):
        report.warnings.append("No loan_investment table; no investments imported")
        return
    for row in legacy.rows("loan_investment", "id"):
        amount = to_decimal(pick(row, "loan_investment", ["amount", "value"]), "investment")
        raw_account = pick(row, "loan_investment", ["currency", "account", "type"], required=False)
        account = _account(raw_account, report, "loan_investment")
        if account == "LENDING":
            raise LegacyError("loan_investment refers to the lending pot; investments go to AZN/USD/EUR reserves")
        raw_date = pick(row, "loan_investment", ["date", "created_at", "created", "invested_at", "timestamp"], required=False)
        on = to_date(raw_date, utc_datetime=True) if raw_date else today
        kind = "investment" if amount >= 0 else "cash_out"
        CashEntry.objects.create(account=account, amount=amount, kind=kind, date=on, note="Legacy import")
        report.counts["investments" if amount >= 0 else "cash_outs"] += 1


def _transfers(legacy, report, today):
    if not legacy.has("loan_transfer"):
        report.warnings.append("No loan_transfer table; no transfers imported")
        return
    for row in legacy.rows("loan_transfer", "id"):
        frm = _account(pick(row, "loan_transfer", ["from_currency", "from_account", "source", "from"]), report, "loan_transfer")
        to = _account(pick(row, "loan_transfer", ["to_currency", "to_account", "target", "destination", "to"]), report, "loan_transfer")
        from_amount = to_decimal(pick(row, "loan_transfer", ["from_amount", "amount", "sent"]), "transfer amount")
        to_amount = to_decimal(pick(row, "loan_transfer", ["to_amount", "received", "converted_amount"]), "transfer received amount")
        raw_date = pick(row, "loan_transfer", ["date", "created_at", "created", "timestamp"], required=False)
        on = to_date(raw_date, utc_datetime=True) if raw_date else today
        treasury_services.make_transfer(from_account=frm, to_account=to, from_amount=from_amount, to_amount=to_amount,
                                        on=on, note="Legacy import")
        report.counts["transfers"] += 1


def _reconcile_cash(legacy, report, today):
    """loan_availablecash.balance is not imported; compare it with the rebuilt LENDING total instead."""
    new_total = treasury_balance("LENDING")
    report.new_lending_before_adjustment = new_total
    if not legacy.has("loan_availablecash"):
        report.warnings.append("No loan_availablecash table; no balance adjustment made")
        return
    rows = legacy.rows("loan_availablecash")
    if not rows:
        return
    old = to_decimal(pick(rows[0], "loan_availablecash", ["balance", "amount"]), "available cash")
    report.old_cash_balance = old
    diff = old - new_total
    if diff:
        CashEntry.objects.create(account="LENDING", amount=diff, kind="adjustment", date=today,
                                 note="Legacy import: match old available cash")
        report.adjustment = diff
        report.counts["adjustments"] += 1
