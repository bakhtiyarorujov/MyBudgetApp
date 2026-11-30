
from django.core.management.base import BaseCommand, CommandError

from apps.core import legacy


class Command(BaseCommand):
    help = "Import customers, loans, payments, investments and transfers from the old app's db.sqlite3."

    def add_arguments(self, parser):
        parser.add_argument("--db", required=True, help="Path to the old app's db.sqlite3 (opened read-only)")
        parser.add_argument("--dry-run", action="store_true", help="Do everything, print the summary, then roll back")
        parser.add_argument("--schema", action="store_true", help="Only print the old tables' columns and exit")
        parser.add_argument("--allow-non-empty", action="store_true", help="Import even if the new database already has data")

    def handle(self, *args, **o):
        if o["schema"]:
            try:
                for table, cols in legacy.Legacy(o["db"]).schema().items():
                    self.stdout.write(f"{table}: {', '.join(cols)}")
            except legacy.LegacyError as exc:
                raise CommandError(str(exc))
            return
        try:
            r = legacy.run_import(o["db"], dry_run=o["dry_run"], allow_non_empty=o["allow_non_empty"])
        except legacy.LegacyError as exc:
            raise CommandError(f"Import failed, nothing was saved. {exc}")
        out = self.stdout.write
        out(self.style.WARNING("DRY RUN: nothing was saved") if o["dry_run"] else self.style.SUCCESS("Import finished"))
        out("")
        for key in ("customers", "loans", "payments", "investments", "cash_outs", "transfers", "adjustments"):
            out(f"  {key:<12} {r.counts.get(key, 0)}")
        out("")
        out(f"  Total principal lent   {r.totals['principal']:>14,.2f}")
        out(f"  Total payments         {r.totals['payments']:>14,.2f}")
        out("")
        out("Pot balances after import (compare with the old dashboard):")
        for account, bal in r.balances.items():
            out(f"  {account:<8} {bal:>14,.2f}")
        out("")
        if r.old_cash_balance is not None:
            out(f"Old available cash:            {r.old_cash_balance:>14,.2f}")
            out(f"Rebuilt LENDING before fix:    {r.new_lending_before_adjustment:>14,.2f}")
            out(f"Adjustment entry added:        {r.adjustment:>14,.2f}")
            if r.adjustment:
                out(self.style.WARNING("  A non-zero adjustment means the old balance was not explained by its own rows. Review it."))
        for w in r.warnings:
            out(self.style.WARNING(f"warning: {w}"))
