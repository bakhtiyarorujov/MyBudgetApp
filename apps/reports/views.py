from decimal import Decimal

from django.shortcuts import render


def dashboard(request):
    """Placeholder dashboard (Phase 1): sample values only. Real KPIs come in Phase 5."""
    sample = {
        "portfolio": Decimal("142850"),
        "remaining": Decimal("68400"),
        "due": Decimal("12600"),
        "available": Decimal("41850.50"),
    }
    statuses = ["paid", "paid_late", "overdue", "due_soon", "upcoming", "active", "delayed", "completed", "cancelled"]
    return render(request, "reports/dashboard.html", {"sample": sample, "statuses": statuses})
