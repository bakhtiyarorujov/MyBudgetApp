import csv
import io

import pytest
from django import forms
from django.db import IntegrityError, transaction
from django.urls import reverse

from apps.customers import selectors
from apps.customers.forms import CustomerForm
from apps.customers.models import Customer
from .factories import CustomerFactory

pytestmark = pytest.mark.django_db


# ── model ──
def test_full_name_and_url():
    c = CustomerFactory(first_name="Aysel", last_name="Mammadova")
    assert str(c) == "Aysel Mammadova"
    assert c.get_absolute_url() == f"/customers/{c.pk}/"


def test_fin_unique_when_set():
    CustomerFactory(fin="ABC1234")
    with pytest.raises(IntegrityError), transaction.atomic():
        CustomerFactory(fin="ABC1234")


def test_blank_fin_is_not_unique():
    CustomerFactory(fin="")
    CustomerFactory(fin="")
    assert Customer.objects.count() == 2


# ── form ──
def form(**data):
    base = {"first_name": "Aysel", "last_name": "Mammadova"}
    return CustomerForm({**base, **data}, creating=True)


def test_form_requires_names():
    f = CustomerForm({"first_name": "", "last_name": ""}, creating=True)
    assert not f.is_valid() and {"first_name", "last_name"} <= set(f.errors)


def test_optional_fields_may_be_blank():
    assert form().is_valid()


def test_fin_normalised_and_validated():
    f = form(fin=" abc1234 ")
    assert f.is_valid() and f.cleaned_data["fin"] == "ABC1234"
    assert not form(fin="AB12").is_valid()
    assert not form(fin="AB-1234").is_valid()


def test_duplicate_fin_rejected_by_form():
    CustomerFactory(fin="ABC1234")
    f = form(fin="abc1234")
    assert not f.is_valid()


def test_edit_form_can_archive_create_form_cannot():
    assert "is_archived" not in form().fields
    assert "is_archived" in CustomerForm(instance=CustomerFactory()).fields


# ── selectors ──
def names(filters):
    qs, _ = selectors.customer_list(filters)
    return [c.last_name for c in qs]


def test_search_matches_name_fin_phone_all_terms():
    CustomerFactory(first_name="Aysel", last_name="Mammadova", fin="ABC1234", phone="+994501112233")
    CustomerFactory(first_name="Aysel", last_name="Aliyeva")
    f = lambda q: selectors.Filters(q=q)
    assert names(f("aysel")) == ["Aliyeva", "Mammadova"]
    assert names(f("aysel mamm")) == ["Mammadova"]
    assert names(f("abc12")) == ["Mammadova"]
    assert names(f("1112233")) == ["Mammadova"]
    assert names(f("zzz")) == []


def test_archived_customers_hidden_from_list_and_search():
    CustomerFactory(last_name="Gone", is_archived=True)
    assert names(selectors.Filters()) == []
    assert selectors.summary()["total"] == 0


def test_sorting():
    CustomerFactory(last_name="B")
    CustomerFactory(last_name="A")
    assert names(selectors.Filters(sort="name")) == ["A", "B"]
    assert names(selectors.Filters(sort="newest")) == ["A", "B"]


def test_tabs_without_loans():
    CustomerFactory.create_batch(2)
    _, counts = selectors.customer_list(selectors.Filters())
    assert counts == {"all": 2, "active": 0, "delayed": 0, "paid_off": 0, "none": 2}
    assert names(selectors.Filters(tab="none")) != []
    assert names(selectors.Filters(tab="active")) == []


def test_filter_params_fall_back_to_defaults():
    f = selectors.Filters.from_params({"status": "bogus", "sort": "bogus", "q": "  x "})
    assert (f.tab, f.sort, f.q) == ("all", "name", "x")


def test_summary_counts_new_this_month():
    CustomerFactory.create_batch(3)
    s = selectors.summary()
    assert s["total"] == 3 and s["new_this_month"] == 3 and s["active"] == 0 and s["collection_rate"] is None


def test_reliability_needs_loans():
    c = selectors.customer_detail(CustomerFactory().pk)
    assert selectors.reliability(c) is None


# ── views ──
def test_pages_redirect_when_logged_out(client):
    c = CustomerFactory()
    for url in [reverse("customers:list"), reverse("customers:create"), c.get_absolute_url(),
                reverse("customers:edit", args=[c.pk]), reverse("customers:export"), reverse("core:search")]:
        r = client.get(url)
        assert r.status_code == 302 and r["Location"].startswith("/login/"), url


def test_pages_render_when_logged_in(logged_in):
    c = CustomerFactory(notes="Pays in cash")
    for url in [reverse("customers:list"), reverse("customers:create"), c.get_absolute_url(),
                reverse("customers:edit", args=[c.pk])]:
        assert logged_in.get(url).status_code == 200, url
    assert "Pays in cash" in logged_in.get(c.get_absolute_url()).content.decode()


def test_unknown_customer_404(logged_in):
    assert logged_in.get("/customers/9999/").status_code == 404
    assert logged_in.get("/customers/9999/edit/").status_code == 404


def test_create_customer_toast_and_redirect(logged_in):
    r = logged_in.post(reverse("customers:create"), {"first_name": "Aysel", "last_name": "Mammadova"}, follow=True)
    assert r.redirect_chain and Customer.objects.count() == 1
    assert "Customer Aysel Mammadova added." in r.content.decode()


def test_create_rejects_bad_input(logged_in):
    r = logged_in.post(reverse("customers:create"), {"first_name": "", "last_name": "X", "fin": "bad"})
    assert r.status_code == 200 and Customer.objects.count() == 0


def test_edit_and_archive(logged_in):
    c = CustomerFactory()
    r = logged_in.post(reverse("customers:edit", args=[c.pk]),
                       {"first_name": "New", "last_name": "Name", "is_archived": "on"})
    assert r.status_code == 302
    c.refresh_from_db()
    assert (c.first_name, c.is_archived) == ("New", True)
    assert logged_in.get(c.get_absolute_url()).status_code == 200  # still reachable by URL


def test_list_paginates_at_25_and_keeps_filters(logged_in):
    CustomerFactory.create_batch(30)
    html = logged_in.get(reverse("customers:list"), {"sort": "name"}).content.decode()
    assert "1–25 of 30" in html and "sort=name" in html and "page=2" in html
    assert len(logged_in.get(reverse("customers:list"), {"page": 2}).context["page"].object_list) == 5


def test_htmx_request_returns_fragment_only(logged_in):
    CustomerFactory(last_name="Zeynalov")
    r = logged_in.get(reverse("customers:list"), {"q": "zeyn"}, headers={"HX-Request": "true"})
    html = r.content.decode()
    assert "Zeynalov" in html and "<html" not in html


def test_empty_states(logged_in):
    assert "No customers yet" in logged_in.get(reverse("customers:list")).content.decode()
    CustomerFactory()
    assert "No customers match" in logged_in.get(reverse("customers:list"), {"q": "nobody"}).content.decode()


def test_search_endpoint(logged_in):
    CustomerFactory(first_name="Aysel", last_name="Mammadova")
    html = logged_in.get(reverse("core:search"), {"q": "aysel"}).content.decode()
    assert "Aysel Mammadova" in html
    assert "No results" in logged_in.get(reverse("core:search"), {"q": "zzzz"}).content.decode()
    assert logged_in.get(reverse("core:search"), {"q": ""}).content.decode().strip() == ""


def test_export_csv_respects_filter_and_neutralises_formulas(logged_in):
    CustomerFactory(first_name="=HYPERLINK()", last_name="Keep")
    CustomerFactory(last_name="Other")
    r = logged_in.get(reverse("customers:export"), {"q": "keep"})
    assert r["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[1][0] == "'=HYPERLINK()"


def test_collection_rate_is_formatted_on_the_list(logged_in):
    from apps.loans.tests.helpers import make_loan, pay
    loan = make_loan(term=6, months_ago=3)
    pay(loan, 2)
    pay(loan, 1, is_late=True)
    html = logged_in.get(reverse("customers:list")).content.decode()
    assert "66.7%" in html and "66.666" not in html
