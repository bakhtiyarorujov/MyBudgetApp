import csv

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.customers.models import Customer
from apps.customers.views import _csv_safe
from apps.treasury.selectors import available_lending

from . import selectors, services
from .forms import TERM_CHOICES, LoanForm
from .models import Loan
from .pdf import build_statement

PAGE_SIZE = 25


def _error_text(exc: ValidationError) -> str:
    return " ".join(exc.messages)


def get_loan(code) -> Loan:
    try:
        return selectors.loans_with_stats(Loan.objects.filter(code=code)).get()
    except Loan.DoesNotExist:
        raise Http404


# ───────────────────────── list ─────────────────────────
def loan_list(request):
    filters = selectors.LoanFilters.from_params(request.GET)
    loans, counts = selectors.loan_list(filters)
    page = Paginator(loans, PAGE_SIZE).get_page(request.GET.get("page"))
    labels = {"all": _("All"), "active": _("Active"), "delayed": _("Delayed"), "completed": _("Completed")}
    ctx = {"page": page, "filters": filters, "tabs": [(k, labels[k], counts[k]) for k in selectors.TABS]}
    if request.headers.get("HX-Request"):
        ctx["customer_filter"] = Customer.objects.filter(pk=filters.customer).first() if filters.customer else None
        return render(request, "loans/_results.html", ctx)
    ctx.update(
        stats=selectors.loan_stats(), customers=Customer.objects.filter(is_archived=False),
        years=selectors.loan_years(),
        customer_filter=Customer.objects.filter(pk=filters.customer).first() if filters.customer else None,
    )
    return render(request, "loans/list.html", ctx)


def loan_export(request):
    loans, _counts = selectors.loan_list(selectors.LoanFilters.from_params(request.GET))
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="loans.csv"'
    response.write("﻿")
    w = csv.writer(response)
    w.writerow([_("Code"), _("Customer"), _("Principal"), _("Monthly payment"), _("Term (months)"), _("Start date"),
                _("Paid"), _("Remaining"), _("Revenue"), _("Markup %"), _("Next payment"), _("Status")])
    for l in loans:
        w.writerow([l.code, _csv_safe(l.customer.full_name), l.principal, l.monthly_payment, l.term_months, l.start_date,
                    l.paid_amount, l.remaining, l.revenue, round(l.markup_pct, 1), l.next_due_date or "", l.health])
    return response


# ───────────────────────── create / edit / preview ─────────────────────────
def _form_context(form, loan=None):
    return {"form": form, "loan": loan, "term_choices": TERM_CHOICES,
            "available": available_lending() + (loan.principal if loan else 0)}


def _save_loan_form(request, form, loan=None):
    data = form.cleaned_data
    args = dict(customer=data["customer"], principal=data["principal"], term_months=data["term_months"],
                monthly_payment=data["monthly_payment"], start_date=data["start_date"],
                purpose=data["purpose"], note=data["note"])
    try:
        return services.update_loan(loan, **args) if loan else services.create_loan(**args)
    except ValidationError as exc:
        for field, errors in exc.message_dict.items() if hasattr(exc, "error_dict") else [(None, exc.messages)]:
            for e in errors:
                form.add_error(field if field in form.fields else None, e)
        return None


def loan_create(request):
    initial = {}
    if request.GET.get("customer", "").isdigit():
        initial["customer"] = request.GET["customer"]
    form = LoanForm(request.POST or None, initial=initial, default_term=request.user.default_term)
    if request.method == "POST" and form.is_valid():
        loan = _save_loan_form(request, form)
        if loan:
            messages.success(request, _("Loan %(code)s created.") % {"code": loan.code})
            return redirect(loan)
    return render(request, "loans/form.html", _form_context(form))


def loan_edit(request, code):
    loan = get_loan(code)
    form = LoanForm(request.POST or None, instance=loan)
    if request.method == "POST" and form.is_valid():
        if _save_loan_form(request, form, loan):
            messages.success(request, _("Loan saved."))
            return redirect(loan)
    return render(request, "loans/form.html", _form_context(form, loan))


def loan_preview(request):
    """Live summary fragment (htmx): totals, due dates, available AZN after, next 4 installments."""
    from decimal import Decimal, InvalidOperation

    from apps.core.dates import add_months

    def dec(key):
        try:
            v = Decimal(request.GET.get(key, ""))
            return v if v > 0 else None
        except InvalidOperation:
            return None

    principal, monthly = dec("principal"), dec("monthly_payment")
    term = request.GET.get("term_months", "")
    term = int(term) if term.isdigit() and 1 <= int(term) <= 60 else None
    try:
        start = timezone.datetime.fromisoformat(request.GET.get("start_date", "")).date()
    except ValueError:
        start = None
    editing = Loan.objects.filter(code=request.GET.get("editing", "")).first()
    ctx = {"ready": bool(principal and monthly and term), "principal": principal, "monthly": monthly, "term": term}
    if ctx["ready"]:
        total = monthly * term
        available = available_lending() + (editing.principal if editing else 0)
        ctx.update(total=total, revenue=total - principal, markup=(total - principal) / principal * 100,
                   available_after=available - principal, over=principal > available)
        if start:
            ctx.update(first_due=add_months(start, 1), last_due=add_months(start, term),
                       upcoming=[(n, add_months(start, n)) for n in range(1, min(term, 4) + 1)])
    return render(request, "loans/_preview.html", ctx)


# ───────────────────────── detail and actions ─────────────────────────
def loan_detail(request, code):
    loan = get_loan(code)
    schedule = services.build_schedule(loan)
    payments = list(loan.payments.order_by("-installment_no"))
    latest = payments[0] if payments else None
    return render(request, "loans/detail.html", {
        "loan": loan, "health": services.loan_health(loan), "schedule": schedule,
        "payments": payments, "latest_payment_id": latest.pk if latest else None,
        "overdue": services.overdue_months(loan),
    })


def _action(request, code, fn, success):
    loan = get_loan(code)
    try:
        fn(loan)
        messages.success(request, success)
    except ValidationError as exc:
        messages.error(request, _error_text(exc))
    return loan


@require_POST
def loan_complete(request, code):
    loan = _action(request, code, services.complete_loan, _("Loan marked as completed."))
    return redirect(loan)


@require_POST
def loan_reopen(request, code):
    loan = _action(request, code, services.reopen_loan, _("Loan reopened."))
    return redirect(loan)


@require_POST
def loan_cancel(request, code):
    loan = _action(request, code, services.cancel_loan, _("Loan cancelled."))
    return redirect(loan)


@require_POST
def loan_delete(request, code):
    loan = get_loan(code)
    try:
        services.delete_loan(loan)
    except ValidationError as exc:
        messages.error(request, _error_text(exc))
        return redirect(loan)
    messages.success(request, _("Loan %(code)s deleted.") % {"code": code})
    return redirect("loans:list")


@require_POST
def loan_note(request, code):
    loan = get_loan(code)
    services.save_note(loan, request.POST.get("note", "").strip())
    return render(request, "loans/_note.html", {"loan": loan, "saved": True})


def loan_pdf(request, code):
    loan = get_loan(code)
    response = HttpResponse(build_statement(loan), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="statement-{loan.code}.pdf"'
    return response
