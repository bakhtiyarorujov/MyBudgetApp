import csv

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _

from . import selectors
from .forms import CustomerForm
from .models import Customer

PAGE_SIZE = 25


def _csv_safe(value):
    """Stop spreadsheet formula injection from user-typed text."""
    value = "" if value is None else str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def customer_list(request):
    filters = selectors.Filters.from_params(request.GET)
    qs, counts = selectors.customer_list(filters)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    for c in page:
        c.reliability_state = selectors.reliability(c)
    labels = {"all": _("All"), "active": _("Active"), "delayed": _("Delayed"),
              "paid_off": _("Paid off"), "none": _("No loans")}
    tabs = [(key, labels[key], counts[key]) for key in selectors.TABS]
    ctx = {"page": page, "filters": filters, "tabs": tabs}
    template = "customers/_results.html" if request.headers.get("HX-Request") else "customers/list.html"
    if template == "customers/list.html":
        ctx["summary"] = selectors.summary()
    return render(request, template, ctx)


def customer_create(request):
    form = CustomerForm(request.POST or None, creating=True)
    if request.method == "POST" and form.is_valid():
        customer = form.save()
        messages.success(request, _("Customer %(name)s added.") % {"name": customer.full_name})
        return redirect(customer)
    return render(request, "customers/form.html", {"form": form, "customer": None})


def customer_detail(request, pk):
    customer = selectors.customer_detail(pk)
    if customer is None:
        raise Http404
    try:
        new_loan_url = reverse("loans:create") + f"?customer={customer.pk}"
    except NoReverseMatch:
        new_loan_url = ""  # Loans arrive in Phase 3
    tab = request.GET.get("tab", "all")
    tab = tab if tab in ("all", "active", "completed") else "all"
    return render(request, "customers/detail.html", {
        "customer": customer,
        "loans": selectors.customer_loans(customer, tab),
        "tab": tab,
        "loan_tabs": [("all", _("All")), ("active", _("Active")), ("completed", _("Completed"))],
        "timeline": selectors.customer_timeline(customer),
        "paid_pct": int(customer.total_paid * 100 / (customer.total_paid + customer.remaining)) if (customer.total_paid + customer.remaining) > 0 else 0,
        "reliability": selectors.reliability(customer),
        "new_loan_url": new_loan_url,
    })


def customer_edit(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    form = CustomerForm(request.POST or None, instance=customer)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Customer saved."))
        return redirect(customer)
    return render(request, "customers/form.html", {"form": form, "customer": customer})


def customer_export(request):
    filters = selectors.Filters.from_params(request.GET)
    qs, _counts = selectors.customer_list(filters)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="customers.csv"'
    response.write("﻿")  # BOM so Excel reads UTF-8
    w = csv.writer(response)
    w.writerow([_("First name"), _("Last name"), _("FIN"), _("Phone"), _("City"), _("Active loans"),
                _("Total loaned"), _("Paid"), _("Remaining"), _("Monthly payment"), _("Revenue")])
    for c in qs:
        w.writerow([_csv_safe(c.first_name), _csv_safe(c.last_name), _csv_safe(c.fin), _csv_safe(c.phone),
                    _csv_safe(c.city), c.active_loans, c.total_loaned, c.total_paid, c.remaining,
                    c.monthly_active, c.revenue])
    return response
