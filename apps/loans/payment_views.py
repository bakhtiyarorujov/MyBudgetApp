import csv
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.customers.models import Customer
from apps.customers.views import _csv_safe

from . import selectors, services
from .forms import PaymentForm
from .models import Loan, Payment
from .views import get_loan

PAGE_SIZE = 25


# ───────────────────────── list ─────────────────────────
def payment_list(request):
    filters = selectors.PaymentFilters.from_params(request.GET)
    qs = selectors.payment_queryset(filters)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    subtotals = selectors.month_subtotals(qs)
    groups = []  # consecutive rows of the page grouped by month, with full-month subtotals
    for p in page:
        key = (p.paid_on.year, p.paid_on.month)
        if not groups or groups[-1]["key"] != key:
            count, total = subtotals[key]
            groups.append({"key": key, "month": date(*key, 1), "count": count, "total": total, "rows": []})
        groups[-1]["rows"].append(p)
    ctx = {"page": page, "groups": groups, "filters": filters, "summary": selectors.payment_summary(qs)}
    if request.headers.get("HX-Request"):
        return render(request, "payments/_results.html", ctx)
    ctx["customers"] = Customer.objects.filter(is_archived=False)
    return render(request, "payments/list.html", ctx)


def payment_export(request):
    qs = selectors.payment_queryset(selectors.PaymentFilters.from_params(request.GET))
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="payments.csv"'
    response.write("﻿")
    w = csv.writer(response)
    w.writerow([_("Date"), _("Customer"), _("Loan"), _("Installment"), _("Due date"), _("Amount"), _("Paid late"), _("Note")])
    for p in qs:
        w.writerow([p.paid_on, _csv_safe(p.loan.customer.full_name), p.loan.code, f"{p.installment_no}/{p.loan.term_months}",
                    p.due_date, p.amount, _("Yes") if p.is_late else _("No"), _csv_safe(p.note)])
    return response


# ───────────────────────── record payment (modal) ─────────────────────────
def _loan_from_request(request):
    code = request.GET.get("loan") or request.POST.get("loan_code")
    return get_loan(code) if code else None


def payment_create(request):
    loan = _loan_from_request(request)
    htmx = bool(request.headers.get("HX-Request"))

    if request.method == "GET" and request.GET.get("preview"):
        if loan is None:
            raise Http404
        amount = request.GET.get("amount", "")
        try:
            amount = Decimal(amount) if amount else None
        except InvalidOperation:
            amount = None
        return render(request, "payments/_preview.html", {"loan": loan, "p": services.payment_preview(loan, amount)})

    form = PaymentForm(request.POST or None, loan=loan)
    if request.method == "GET" and loan is not None:
        form.initial["amount"] = loan.monthly_payment
    if request.method == "POST" and form.is_valid():
        target = form.cleaned_data["target_loan"]
        try:
            payment = services.record_payment(
                get_loan(target.code), amount=form.cleaned_data["amount"], paid_on=form.cleaned_data["paid_on"],
                is_late=form.cleaned_data["is_late"], note=form.cleaned_data["note"],
            )
        except ValidationError as exc:
            for e in exc.messages:
                form.add_error(None, e)
        else:
            messages.success(request, _("Payment %(n)s of %(t)s recorded.") % {"n": payment.installment_no, "t": target.term_months})
            if target.status == Loan.Status.ACTIVE and payment.installment_no == target.term_months:
                messages.success(request, _("Loan %(code)s is now completed.") % {"code": target.code})
            destination = request.POST.get("next") or target.get_absolute_url()
            if not destination.startswith("/") or destination.startswith("//"):
                destination = target.get_absolute_url()
            if htmx:
                return HttpResponse(status=204, headers={"HX-Redirect": destination})
            return redirect(destination)

    preview = None
    if loan is not None:
        raw = form["amount"].value()
        try:
            amount = Decimal(str(raw)) if raw not in (None, "") else None
        except InvalidOperation:
            amount = None
        preview = services.payment_preview(loan, amount)
    ctx = {"form": form, "loan": loan, "preview": preview, "htmx": htmx,
           "next": request.GET.get("next") or request.POST.get("next", "")}
    return render(request, "payments/_modal.html" if htmx else "payments/page.html", ctx)


@require_POST
def payment_delete(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("loan"), pk=pk)
    loan = payment.loan
    try:
        services.delete_payment(payment)
        messages.success(request, _("Payment deleted."))
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect(loan)
