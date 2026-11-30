from django.shortcuts import render

from apps.customers.selectors import search_customers
from apps.customers.models import Customer

RESULT_LIMIT = 6


def search(request):
    """Top-bar search (htmx). Customers by name/FIN/phone; loans by code arrive in Phase 3."""
    q = request.GET.get("q", "").strip()
    customers = []
    if q:
        customers = list(search_customers(Customer.objects.filter(is_archived=False), q)[:RESULT_LIMIT])
    return render(request, "core/_search_results.html", {"q": q, "customers": customers})
