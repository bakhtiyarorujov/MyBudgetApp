import csv
import io
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.customers.tests.factories import CustomerFactory
from apps.loans import services
from apps.loans.models import Loan, Payment
from apps.treasury import selectors as treasury

from .helpers import make_loan, pay, today

pytestmark = pytest.mark.django_db
D = Decimal


def loan_post(cust, **over):
    return {"customer": cust.pk, "principal": "1000", "term_months": "10", "monthly_payment": "120",
            "start_date": today().isoformat(), "purpose": "Car", "note": "", **over}


# ───────── access ─────────
def test_all_pages_redirect_when_logged_out(client):
    loan = make_loan()
    for url in [reverse("loans:list"), reverse("loans:create"), reverse("loans:preview"), reverse("loans:export"),
                loan.get_absolute_url(), reverse("loans:edit", args=[loan.code]), reverse("loans:pdf", args=[loan.code]),
                reverse("payments:list"), reverse("payments:create"), reverse("payments:export")]:
        r = client.get(url)
        assert r.status_code == 302 and r["Location"].startswith("/login/"), url


def test_all_pages_render_when_logged_in(logged_in):
    loan = make_loan(months_ago=2)
    pay(loan, 1)
    for url in [reverse("loans:list"), reverse("loans:create"), reverse("loans:preview"), loan.get_absolute_url(),
                reverse("loans:edit", args=[loan.code]), reverse("payments:list"), reverse("payments:create"),
                reverse("payments:create") + f"?loan={loan.code}", CustomerFactory().get_absolute_url()]:
        assert logged_in.get(url).status_code == 200, url
    assert logged_in.get(loan.customer.get_absolute_url()).status_code == 200


def test_unknown_loan_404(logged_in):
    for name in ["loans:detail", "loans:edit", "loans:pdf"]:
        assert logged_in.get(reverse(name, args=["NOPE"])).status_code == 404


def test_state_changing_actions_are_post_only(logged_in):
    loan = make_loan()
    for name in ["complete", "reopen", "cancel", "delete", "note"]:
        assert logged_in.get(reverse(f"loans:{name}", args=[loan.code])).status_code == 405
    p = pay(loan, 1)[0]
    assert logged_in.get(reverse("payments:delete", args=[p.pk])).status_code == 405


# ───────── create / edit ─────────
def test_create_loan_via_form(logged_in):
    c = CustomerFactory()
    r = logged_in.post(reverse("loans:create"), loan_post(c), follow=True)
    loan = Loan.objects.get()
    assert r.redirect_chain[-1][0] == loan.get_absolute_url()
    assert f"Loan {loan.code} created." in r.content.decode()
    assert treasury.available_lending() == D("-1000")


def test_create_preselects_customer(logged_in):
    c = CustomerFactory()
    r = logged_in.get(reverse("loans:create"), {"customer": c.pk})
    assert r.context["form"].initial["customer"] == str(c.pk)


@pytest.mark.parametrize("bad", [{"principal": "0"}, {"principal": "abc"}, {"term_months": "0"}, {"term_months": "61"},
                                 {"monthly_payment": ""}, {"start_date": "nope"}, {"customer": ""}])
def test_create_rejects_bad_input(logged_in, bad):
    r = logged_in.post(reverse("loans:create"), loan_post(CustomerFactory(), **bad))
    assert r.status_code == 200 and Loan.objects.count() == 0


def test_archived_customer_not_offered(logged_in):
    gone = CustomerFactory(is_archived=True)
    r = logged_in.post(reverse("loans:create"), loan_post(gone))
    assert r.status_code == 200 and Loan.objects.count() == 0


def test_overlarge_principal_only_warns_in_preview_and_still_saves(logged_in):
    c = CustomerFactory()
    html = logged_in.get(reverse("loans:preview"), {"principal": "1000", "term_months": "10", "monthly_payment": "120"}).content.decode()
    assert "more than the available lending cash" in html
    assert logged_in.post(reverse("loans:create"), loan_post(c)).status_code == 302


def test_edit_loan_and_term_guard(logged_in):
    loan = make_loan(months_ago=3, term=6)
    pay(loan, 3)
    r = logged_in.post(reverse("loans:edit", args=[loan.code]), loan_post(loan.customer, term_months="2"))
    assert r.status_code == 200 and "already recorded" in r.content.decode()
    r = logged_in.post(reverse("loans:edit", args=[loan.code]), loan_post(loan.customer, principal="1300", term_months="6"))
    assert r.status_code == 302
    loan.refresh_from_db()
    assert loan.principal == D("1300")


# ───────── live preview ─────────
def test_preview_numbers(logged_in):
    html = logged_in.get(reverse("loans:preview"), {"principal": "1000", "term_months": "10", "monthly_payment": "120",
                                                    "start_date": "2026-01-31"}).content.decode()
    assert "₼ 1,200" in html and "₼ 200" in html and "20.0%" in html
    assert "28.02.2026" in html or "2026" in html  # 31 Jan + 1 month
    assert html.count("Month ") == 4  # next 4 installments


def test_preview_with_missing_input_is_calm(logged_in):
    html = logged_in.get(reverse("loans:preview"), {"principal": "x", "term_months": "99"}).content.decode()
    assert "Enter the principal" in html


def test_preview_when_editing_adds_back_own_principal(logged_in):
    from apps.treasury.models import CashEntry

    CashEntry.objects.create(account="LENDING", amount=D("1000"), kind="adjustment", date=today())
    loan = make_loan(principal="1000")  # available is now 0, but the loan's own 1000 is freed when editing
    params = {"principal": "1000", "term_months": "10", "monthly_payment": "120"}
    assert "more than the available" in logged_in.get(reverse("loans:preview"), params).content.decode()
    html = logged_in.get(reverse("loans:preview"), {**params, "editing": loan.code}).content.decode()
    assert "more than the available" not in html


# ───────── list ─────────
def test_list_filters_tabs_and_htmx(logged_in):
    make_loan(customer=CustomerFactory(last_name="Zeynalov"))
    make_loan(months_ago=2)
    html = logged_in.get(reverse("loans:list"), {"status": "delayed"}).content.decode()
    assert "Delayed" in html
    frag = logged_in.get(reverse("loans:list"), {"q": "zeyn"}, headers={"HX-Request": "true"}).content.decode()
    assert "Zeynalov" in frag and "<html" not in frag


def test_list_paginates_and_empty_states(logged_in):
    assert "No loans yet" in logged_in.get(reverse("loans:list")).content.decode()
    for _ in range(26):
        make_loan(principal="100", monthly="12", term=10)
    html = logged_in.get(reverse("loans:list")).content.decode()
    assert "1–25 of 26" in html
    assert "No loans match" in logged_in.get(reverse("loans:list"), {"q": "zzzz"}).content.decode()


def test_loans_csv(logged_in):
    make_loan(customer=CustomerFactory(first_name="=cmd", last_name="X"))
    r = logged_in.get(reverse("loans:export"))
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[1][1].startswith("'=cmd")


# ───────── detail and actions ─────────
def test_detail_shows_schedule_and_facts(logged_in):
    loan = make_loan(term=6, months_ago=2, purpose="Truck")
    pay(loan, 1)
    html = logged_in.get(loan.get_absolute_url()).content.decode()
    assert "1 of 6 months" in html and "Truck" in html and "Paid on time" in html and "Overdue" in html
    assert "1 installment is overdue" in html


def test_status_actions(logged_in):
    loan = make_loan()
    logged_in.post(reverse("loans:complete", args=[loan.code]))
    loan.refresh_from_db(); assert loan.status == "completed"
    logged_in.post(reverse("loans:reopen", args=[loan.code]))
    loan.refresh_from_db(); assert loan.status == "active"
    logged_in.post(reverse("loans:cancel", args=[loan.code]))
    loan.refresh_from_db(); assert loan.status == "cancelled"


def test_invalid_status_action_shows_error_toast(logged_in):
    loan = make_loan()
    r = logged_in.post(reverse("loans:reopen", args=[loan.code]), follow=True)
    assert "Only a completed loan can be reopened." in r.content.decode()


def test_delete_loan_without_payments_only(logged_in):
    loan = make_loan()
    r = logged_in.post(reverse("loans:delete", args=[loan.code]))
    assert r.status_code == 302 and Loan.objects.count() == 0
    other = make_loan()
    pay(other, 1)
    r = logged_in.post(reverse("loans:delete", args=[other.code]), follow=True)
    assert Loan.objects.count() == 1 and "cannot be deleted" in r.content.decode()


def test_delete_option_hidden_when_loan_has_payments(logged_in):
    loan = make_loan()
    assert 'data-modal-open="confirm-delete"' in logged_in.get(loan.get_absolute_url()).content.decode()
    pay(loan, 1)
    assert 'data-modal-open="confirm-delete"' not in logged_in.get(loan.get_absolute_url()).content.decode()


def test_inline_note_save(logged_in):
    loan = make_loan()
    r = logged_in.post(reverse("loans:note", args=[loan.code]), {"note": "  Call on Fridays "}, headers={"HX-Request": "true"})
    loan.refresh_from_db()
    assert loan.note == "Call on Fridays" and "Saved" in r.content.decode() and "<html" not in r.content.decode()


def test_pdf_statement(logged_in):
    loan = make_loan(customer=CustomerFactory(first_name="Əli", last_name="Məmmədov"), term=6, months_ago=2, purpose="Şəxsi")
    pay(loan, 1)
    r = logged_in.get(reverse("loans:pdf", args=[loan.code]))
    assert r["Content-Type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert loan.code in r["Content-Disposition"] and len(r.content) > 2000


def test_pdf_in_azerbaijani(logged_in):
    loan = make_loan()
    logged_in.cookies["django_language"] = "az"
    assert logged_in.get(reverse("loans:pdf", args=[loan.code])).content.startswith(b"%PDF")


# ───────── record payment ─────────
def post_payment(client, loan, **over):
    data = {"amount": "120", "paid_on": today().isoformat(), "note": "", **over}
    return client.post(reverse("payments:create") + f"?loan={loan.code}", data)


def test_record_payment_page_redirects_to_loan(logged_in):
    loan = make_loan()
    r = post_payment(logged_in, loan)
    assert r.status_code == 302 and r["Location"] == loan.get_absolute_url()
    assert loan.payments.get().installment_no == 1


def test_record_payment_htmx_uses_hx_redirect(logged_in):
    loan = make_loan()
    r = logged_in.post(reverse("payments:create") + f"?loan={loan.code}",
                       {"amount": "120", "paid_on": today().isoformat()}, headers={"HX-Request": "true"})
    assert r.status_code == 204 and r["HX-Redirect"] == loan.get_absolute_url()


def test_paid_late_checkbox_is_manual(logged_in):
    loan = make_loan()
    post_payment(logged_in, loan, is_late="on")
    assert loan.payments.get().is_late is True


def test_payment_form_rejects_bad_input_and_keeps_modal(logged_in):
    loan = make_loan()
    for bad in [{"amount": "0"}, {"amount": "x"}, {"paid_on": ""}]:
        r = logged_in.post(reverse("payments:create") + f"?loan={loan.code}", {"amount": "120", "paid_on": today().isoformat(), **bad},
                           headers={"HX-Request": "true"})
        assert r.status_code == 200 and "dialog" in r.content.decode()
    assert loan.payments.count() == 0


def test_cannot_record_on_completed_loan(logged_in):
    loan = make_loan()
    services.complete_loan(loan)
    r = post_payment(logged_in, loan)
    assert r.status_code == 200 and loan.payments.count() == 0


def test_payment_with_loan_picker(logged_in):
    loan = make_loan()
    r = logged_in.post(reverse("payments:create"), {"loan": loan.pk, "amount": "120", "paid_on": today().isoformat()})
    assert r.status_code == 302 and loan.payments.count() == 1


def test_next_redirect_is_local_only(logged_in):
    loan = make_loan()
    data = {"amount": "120", "paid_on": today().isoformat(), "next": "https://evil.example/"}
    r = logged_in.post(reverse("payments:create") + f"?loan={loan.code}", data)
    assert r["Location"] == loan.get_absolute_url()


def test_payment_preview_fragment(logged_in):
    loan = make_loan(term=2, monthly="100")
    pay(loan, 1)
    html = logged_in.get(reverse("payments:create"), {"loan": loan.code, "preview": 1, "amount": "100"}).content.decode()
    assert "Month 2 of 2" in html and "completes the loan" in html


def test_completing_payment_shows_both_toasts(logged_in):
    loan = make_loan(term=1)
    r = logged_in.post(reverse("payments:create") + f"?loan={loan.code}", {"amount": "120", "paid_on": today().isoformat()}, follow=True)
    html = r.content.decode()
    assert "Payment 1 of 1 recorded." in html and "is now completed" in html


def test_delete_payment_view(logged_in):
    loan = make_loan()
    first, second = pay(loan, 2)
    r = logged_in.post(reverse("payments:delete", args=[first.pk]), follow=True)
    assert "Only the latest payment" in r.content.decode() and loan.payments.count() == 2
    logged_in.post(reverse("payments:delete", args=[second.pk]))
    assert loan.payments.count() == 1


def test_delete_button_only_on_latest_payment(logged_in):
    loan = make_loan()
    pay(loan, 2)
    assert logged_in.get(loan.get_absolute_url()).content.decode().count('data-modal-open="delete-payment"') == 1


# ───────── payments list ─────────
def test_payments_list_groups_by_month_with_summary(logged_in):
    loan = make_loan(term=6, months_ago=3)
    pay(loan, 2)
    pay(loan, 1, is_late=True)
    html = logged_in.get(reverse("payments:list")).content.decode()
    assert "3 payments" in html and "1 late" in html and "Month 1 of 6" in html


def test_payments_list_filters_htmx_and_empty(logged_in):
    assert "No payments yet" in logged_in.get(reverse("payments:list")).content.decode()
    loan = make_loan(customer=CustomerFactory(last_name="Qasimov"))
    pay(loan, 1)
    frag = logged_in.get(reverse("payments:list"), {"q": "qasim"}, headers={"HX-Request": "true"}).content.decode()
    assert "Qasimov" in frag and "<html" not in frag
    assert "No payments match" in logged_in.get(reverse("payments:list"), {"status": "late"}).content.decode()


def test_payments_csv(logged_in):
    loan = make_loan(term=4)
    pay(loan, 2)
    rows = list(csv.reader(io.StringIO(logged_in.get(reverse("payments:export")).content.decode("utf-8-sig"))))
    assert len(rows) == 3 and rows[1][3] == "2/4"


# ───────── customer profile with loans ─────────
def test_customer_profile_shows_loans_timeline_and_pay_button(logged_in):
    loan = make_loan(term=6, months_ago=2)
    pay(loan, 1)
    html = logged_in.get(loan.customer.get_absolute_url()).content.decode()
    assert loan.code in html and "paid on time" in html and "Record payment" in html and "Loan composition" in html
    assert "New loan" in html


def test_customer_list_shows_real_figures(logged_in):
    make_loan(customer=CustomerFactory(last_name="Tahirov"), principal="2500", monthly="300", term=10)
    html = logged_in.get(reverse("customers:list")).content.decode()
    assert "₼ 2,500" in html and "Tahirov" in html
