"""
Import data from the old Budget app's db.sqlite3 into the new app.

Usage:
    python manage.py import_legacy --db /path/to/old/db.sqlite3 --dry-run   # check only, nothing saved
    python manage.py import_legacy --db /path/to/old/db.sqlite3             # real import

What it imports (old table -> new model, as in the spec's "Importing data" table):
    user_customer       -> customers.Customer
    loan_loan           -> loans.Loan  (+ CashEntry LENDING -principal, kind=loan_disbursed)
    loan_payment        -> loans.Payment (+ CashEntry LENDING +amount, kind=payment_received)
    loan_investment     -> CashEntry on AZN/USD/EUR (kind=investment if > 0, cash_out if < 0)
    loan_transfer       -> treasury.Transfer + 2 CashEntry rows (CSH is mapped to LENDING)
    loan_availablecash  -> not copied; one 'adjustment' CashEntry makes LENDING match it

The old database is opened read-only and never changed.
Everything runs in one transaction: if anything fails, nothing is saved.
The old column names below are the real ones from the old app (see `--schema` to print them again).
"""
import sqlite3
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.dates import add_months

# ---- FIELD NAMES / MODELS (adjust here if the models change) ----
CUSTOMER = "customers.Customer"
LOAN = "loans.Loan"
PAYMENT = "loans.Payment"
CASH_ENTRY = "treasury.CashEntry"
TRANSFER = "treasury.Transfer"

ACCOUNT_MAP = {"CSH": "LENDING", "AZN": "AZN", "USD": "USD", "EUR": "EUR"}
LOCAL_TZ = ZoneInfo("Asia/Baku")
# -----------------------------------------------------------------


class DryRun(Exception):
    pass


def parse_dt(value: str) -> datetime:
    """Old app stored UTC datetimes as text, e.g. '2025-05-01 14:27:30.636394'."""
    value = value.replace("T", " ").split("+")[0]
    fmt = "%Y-%m-%d %H:%M:%S.%f" if "." in value else "%Y-%m-%d %H:%M:%S"
    return datetime.strptime(value, fmt).replace(tzinfo=ZoneInfo("UTC"))


def parse_date(value: str) -> date:
    return date.fromisoformat(value[:10])


class Command(BaseCommand):
    help = "Import customers, loans, payments and cash data from the old Budget db.sqlite3."

    def add_arguments(self, parser):
        parser.add_argument("--db", required=True, help="Path to the old app's db.sqlite3")
        parser.add_argument("--dry-run", action="store_true", help="Run everything, then roll back")
        parser.add_argument("--schema", action="store_true", help="Only print the old tables' columns and exit")
        parser.add_argument(
            "--allow-existing", action="store_true",
            help="Import even if the new database already has customers or loans",
        )

    def handle(self, *args, **opts):
        try:
            src = sqlite3.connect(f"file:{opts['db']}?mode=ro", uri=True)
            src.execute("SELECT 1 FROM sqlite_master LIMIT 1")
        except sqlite3.Error as e:
            raise CommandError(f"Can't open {opts['db']}: {e}")
        src.row_factory = sqlite3.Row
        q = lambda sql: src.execute(sql).fetchall()

        if opts["schema"]:
            try:
                for (table,) in q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                    if table.startswith(("user_", "loan_")):
                        cols = ", ".join(r["name"] for r in q(f'PRAGMA table_info("{table}")'))
                        self.stdout.write(f"{table}: {cols}")
            finally:
                src.close()
            return

        Customer = apps.get_model(CUSTOMER)
        Loan = apps.get_model(LOAN)
        Payment = apps.get_model(PAYMENT)
        CashEntry = apps.get_model(CASH_ENTRY)
        Transfer = apps.get_model(TRANSFER)

        if not opts["allow_existing"] and (Customer.objects.exists() or Loan.objects.exists()):
            src.close()
            raise CommandError(
                "The new database already has customers or loans. Run on an empty database, "
                "or pass --allow-existing if you really want to add to it."
            )

        warnings = []
        today = timezone.localdate()

        try:
            with transaction.atomic():
                # ---- Customers ----
                customers = {}
                for r in q("SELECT * FROM user_customer ORDER BY id"):
                    c = Customer.objects.create(first_name=r["name"].strip(), last_name=r["surname"].strip())
                    # keep the original "customer since" date
                    Customer.objects.filter(pk=c.pk).update(created_at=parse_dt(r["created_at"]))
                    customers[r["id"]] = c

                # ---- Loans + payments ----
                loans = {}
                for r in q("SELECT * FROM loan_loan ORDER BY start, id"):
                    start_date = parse_dt(r["start"]).astimezone(LOCAL_TZ).date()
                    pays = q(f"SELECT * FROM loan_payment WHERE loan_id = {int(r['id'])} ORDER BY paid_at, id")
                    if len(pays) > r["term"]:
                        warnings.append(f"Loan {r['loan_id']}: {len(pays)} payments but term is {r['term']}.")
                    completed = bool(r["is_completed"])
                    loan = Loan.objects.create(
                        code=r["loan_id"],
                        customer=customers[r["customer_id"]],
                        principal=Decimal(r["amount"]),
                        term_months=r["term"],
                        monthly_payment=Decimal(r["monthly_payment"]),
                        start_date=start_date,
                        status="completed" if completed else "active",
                        completed_at=(parse_date(pays[-1]["paid_at"]) if completed and pays else (start_date if completed else None)),
                        note=r["note"] or "",
                    )
                    loans[r["id"]] = loan
                    CashEntry.objects.create(
                        account="LENDING", amount=-Decimal(r["amount"]), kind="loan_disbursed",
                        date=start_date, loan=loan, note=f"Imported loan {r['loan_id']}",
                    )

                    for n, p in enumerate(pays, start=1):
                        paid_on = parse_date(p["paid_at"])
                        if paid_on > today:
                            warnings.append(f"Loan {r['loan_id']}: payment #{n} is dated in the future ({paid_on}).")
                        payment = Payment.objects.create(
                            loan=loan,
                            installment_no=n,
                            amount=Decimal(r["monthly_payment"]),
                            paid_on=paid_on,
                            due_date=add_months(start_date, n),
                            is_late=not bool(p["is_not_delayed"]),
                        )
                        CashEntry.objects.create(
                            account="LENDING", amount=Decimal(r["monthly_payment"]), kind="payment_received",
                            date=paid_on, loan=loan, payment=payment,
                        )

                # ---- Investments / cash outs ----
                for r in q("SELECT * FROM loan_investment ORDER BY added_at, id"):
                    if r["amount"] == 0:
                        continue
                    CashEntry.objects.create(
                        account=ACCOUNT_MAP[r["currency"]],
                        amount=Decimal(r["amount"]),
                        kind="investment" if r["amount"] > 0 else "cash_out",
                        date=parse_date(r["added_at"]),
                        note=r["note"] or "",
                    )

                # ---- Transfers ----
                for r in q("SELECT * FROM loan_transfer ORDER BY transferred_at, id"):
                    frm, to = ACCOUNT_MAP[r["from_currency"]], ACCOUNT_MAP[r["to_currency"]]
                    d = parse_date(r["transferred_at"])
                    t = Transfer.objects.create(
                        from_account=frm, to_account=to,
                        from_amount=Decimal(r["from_amount"]), to_amount=Decimal(r["to_amount"]),
                        rate=Decimal(str(r["rate"])), date=d, note=r["note"] or "",
                    )
                    CashEntry.objects.create(account=frm, amount=-Decimal(r["from_amount"]),
                                             kind="transfer_out", date=d, transfer=t, note=r["note"] or "")
                    CashEntry.objects.create(account=to, amount=Decimal(r["to_amount"]),
                                             kind="transfer_in", date=d, transfer=t, note=r["note"] or "")

                # ---- Reconcile Available AZN with the old stored balance ----
                old_balance = Decimal(q("SELECT balance FROM loan_availablecash ORDER BY id LIMIT 1")[0]["balance"])
                lending = CashEntry.objects.filter(account="LENDING").aggregate(s=Sum("amount"))["s"] or Decimal(0)
                diff = old_balance - lending
                if diff:
                    CashEntry.objects.create(
                        account="LENDING", amount=diff, kind="adjustment", date=today,
                        note="Opening balance correction from old app",
                    )
                    warnings.append(
                        f"Available AZN rebuilt from history was {lending}, old app showed {old_balance}. "
                        f"Added one adjustment of {diff:+} so they match."
                    )

                # ---- Summary ----
                def pot(acc):
                    return CashEntry.objects.filter(account=acc).aggregate(s=Sum("amount"))["s"] or Decimal(0)

                self.stdout.write(self.style.MIGRATE_HEADING("Imported"))
                self.stdout.write(f"  Customers: {len(customers)}")
                active = sum(1 for l in loans.values() if l.status == "active")
                self.stdout.write(f"  Loans:     {len(loans)} ({active} active, {len(loans) - active} completed)")
                self.stdout.write(f"  Payments:  {Payment.objects.filter(loan__in=loans.values()).count()}")
                self.stdout.write(f"  Transfers: {Transfer.objects.count()}")
                self.stdout.write(self.style.MIGRATE_HEADING("Balances (compare with the old dashboard)"))
                for acc in ("LENDING", "AZN", "USD", "EUR"):
                    self.stdout.write(f"  {acc:8} {pot(acc):>12,.2f}")
                remaining = sum(
                    (l.monthly_payment * l.term_months) - (l.monthly_payment * Payment.objects.filter(loan=l).count())
                    for l in loans.values() if l.status == "active"
                )
                self.stdout.write(f"  Remaining balance on active loans: {remaining:,.2f}")
                if warnings:
                    self.stdout.write(self.style.WARNING("Notes"))
                    for w in warnings:
                        self.stdout.write(self.style.WARNING(f"  - {w}"))

                if opts["dry_run"]:
                    raise DryRun()
        except DryRun:
            self.stdout.write(self.style.NOTICE("Dry run: everything rolled back, nothing saved."))
            return
        finally:
            src.close()

        self.stdout.write(self.style.SUCCESS("Import finished and saved."))
