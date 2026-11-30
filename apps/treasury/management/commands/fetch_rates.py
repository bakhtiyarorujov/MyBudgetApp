from django.core.management.base import BaseCommand, CommandError

from apps.treasury import rates, selectors


class Command(BaseCommand):
    help = "Fetch today's USD and EUR rates (CBAR first, then open.er-api.com). Run daily from the PythonAnywhere Tasks tab."

    def handle(self, *args, **options):
        result = rates.fetch_rates()
        if result.ok:
            line = ", ".join(f"{c} {v:.4f}" for c, v in sorted(result.rates.items()))
            self.stdout.write(self.style.SUCCESS(f"Rates saved from {result.source}: {line}"))
            return
        last = {c: selectors.latest_rate(c) for c in rates.CURRENCIES}
        kept = ", ".join(f"{c} {r.azn_per_unit:.4f} ({r.date})" for c, r in last.items() if r) or "none stored"
        raise CommandError(f"Could not fetch rates ({'; '.join(result.errors)}). Keeping last stored: {kept}")
