from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import rates, selectors, services
from .forms import ManualRateForm, MovementForm, TransferForm
from .models import CURRENCY_OF, CashEntry

PAGE_SIZE = 25


def index(request):
    pot = request.GET.get("pot")
    pot = pot if pot in dict(CashEntry.Account.choices) else None
    page = Paginator(selectors.ledger(pot), PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "treasury/index.html", {
        "pots": selectors.pots(), "page": page, "pot": pot,
        "rate_rows": [(c, selectors.latest_rate(c)) for c in rates.CURRENCIES],
        "today": timezone.localdate(), "accounts": CashEntry.Account.choices,
        "manual_form": ManualRateForm(),
    })


# ───────────────────────── modal-form plumbing ─────────────────────────
def _done(request, message: str):
    messages.success(request, message)
    destination = request.POST.get("next") or "treasury:index"
    if destination.startswith("//") or ("://" in destination):
        destination = "treasury:index"
    if request.headers.get("HX-Request"):
        from django.urls import reverse
        url = destination if destination.startswith("/") else reverse(destination)
        return HttpResponse(status=204, headers={"HX-Redirect": url})
    return redirect(destination)


def _render_form(request, form, *, title, action, submit, extra=None):
    ctx = {"form": form, "title": title, "action": action, "submit": submit, "next": request.GET.get("next") or request.POST.get("next", ""),
           "htmx": bool(request.headers.get("HX-Request")), **(extra or {})}
    return render(request, "treasury/_modal.html" if ctx["htmx"] else "treasury/page.html", ctx)


def _add_service_errors(form, exc: ValidationError):
    if hasattr(exc, "error_dict"):
        for field, errs in exc.message_dict.items():
            for e in errs:
                form.add_error(field if field in form.fields else None, e)
    else:
        for e in exc.messages:
            form.add_error(None, e)


def _movement(request, *, kind):
    from django.urls import reverse

    investing = kind == "investment"
    form = MovementForm(request.POST or None, initial={k: v for k, v in request.GET.items() if k in ("account",)})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        fn = services.add_investment if investing else services.cash_out
        try:
            fn(account=d["account"], amount=d["amount"], on=d["date"], note=d["note"])
        except ValidationError as exc:
            _add_service_errors(form, exc)
        else:
            return _done(request, _("Investment added.") if investing else _("Cash out recorded."))
    return _render_form(request, form, title=_("Add investment") if investing else _("Cash out"),
                        action=reverse("treasury:investment" if investing else "treasury:cash_out"),
                        submit=_("Add investment") if investing else _("Cash out"))


def investment(request):
    return _movement(request, kind="investment")


def cash_out(request):
    return _movement(request, kind="cash_out")


# ───────────────────────── transfer ─────────────────────────
def _dec(value):
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError):
        return None


def transfer(request):
    from django.urls import reverse

    accounts = dict(CashEntry.Account.choices)
    if request.method == "POST":
        form = TransferForm(request.POST)
    else:
        g = request.GET
        frm = g.get("from_account") if g.get("from_account") in accounts else "LENDING"
        to = g.get("to_account") if g.get("to_account") in accounts else ("USD" if frm != "USD" else "LENDING")
        direction = "inverse" if g.get("rate_direction") == "inverse" else "forward"
        initial = {"from_account": frm, "to_account": to, "rate_direction": direction,
                   "from_amount": g.get("from_amount"), "date": g.get("date") or timezone.localdate(), "note": g.get("note", "")}
        cross = selectors.cross_rate(frm, to) if frm != to else None
        if cross:  # pre-fill today's rate, in whichever direction is shown
            shown = cross if direction == "forward" else Decimal(1) / cross
            initial["rate"] = shown.quantize(Decimal("0.000001")).normalize()
        form = TransferForm(initial=initial)

    if request.method == "GET" and request.GET.get("preview"):
        amount, rate = _dec(request.GET.get("from_amount")), _dec(request.GET.get("rate"))
        got = None
        if amount and rate and amount > 0 and rate > 0:
            got = services.to_amount_from_rate(amount, rate, inverse=request.GET.get("rate_direction") == "inverse")
        return render(request, "treasury/_transfer_preview.html", {"got": got, "to_currency": CURRENCY_OF.get(request.GET.get("to_account"), "")})

    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            services.make_transfer(from_account=d["from_account"], to_account=d["to_account"], from_amount=d["from_amount"],
                                   to_amount=d["to_amount"], on=d["date"], note=d["note"])
        except ValidationError as exc:
            _add_service_errors(form, exc)
        else:
            return _done(request, _("Transfer recorded."))

    frm, to = form["from_account"].value(), form["to_account"].value()
    direction = form["rate_direction"].value() or "forward"
    amount, rate = _dec(form["from_amount"].value()), _dec(form["rate"].value())
    got = None
    if amount and rate and amount > 0 and rate > 0:
        got = services.to_amount_from_rate(amount, rate, inverse=direction == "inverse")
    return _render_form(request, form, title=_("Transfer"), action=reverse("treasury:transfer"), submit=_("Transfer"), extra={
        "is_transfer": True, "direction": direction, "got": got,
        "from_cur": CURRENCY_OF.get(frm, ""), "to_cur": CURRENCY_OF.get(to, ""), "to_account_value": to,
    })


# ───────────────────────── rates ─────────────────────────
@require_POST
def refresh_rates(request):
    result = rates.fetch_rates()
    if result.ok:
        source = "CBAR" if result.source == "cbar" else "open.er-api.com"
        messages.success(request, _("Rates updated from %(source)s.") % {"source": source})
    else:
        messages.error(request, _("Could not fetch rates; the last stored rates are still in use. You can enter a rate by hand."))
    return redirect(request.POST.get("next") if (request.POST.get("next") or "").startswith("/") and not (request.POST.get("next") or "").startswith("//") else "treasury:index")


@require_POST
def manual_rate(request):
    form = ManualRateForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        rates.save_manual_rate(d["currency"], d["azn_per_unit"], d["date"])
        messages.success(request, _("%(c)s rate saved.") % {"c": d["currency"]})
    else:
        messages.error(request, _("Enter a currency, a rate greater than zero and a date."))
    return redirect("treasury:index")
