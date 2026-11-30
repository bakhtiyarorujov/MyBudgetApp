import re
from pathlib import Path

import pytest
from django.urls import reverse

from apps.customers.tests.factories import CustomerFactory
from apps.loans import services as loan_services
from apps.loans.tests.helpers import make_loan, pay, today
from apps.treasury import services as treasury_services

PO = Path(__file__).resolve().parents[3] / "locale/az/LC_MESSAGES/django.po"
PLACEHOLDER = re.compile(r"%\(\w+\)[sd]")


STRING = r'((?:"(?:[^"\\]|\\.)*"\n?)+)'


def joined(chunk: str) -> str:
    return "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', chunk))


def parse_po():
    entries = []
    for block in PO.read_text(encoding="utf-8").split("\n\n")[1:]:
        if not block.strip():
            continue
        msgid = re.search(r"^msgid " + STRING, block, re.M)
        plural = re.search(r"^msgid_plural " + STRING, block, re.M)
        strs = [joined(m) for m in re.findall(r"^msgstr(?:\[\d\])? " + STRING, block, re.M)]
        entries.append({"id": joined(msgid.group(1)), "plural": bool(plural), "strs": strs, "fuzzy": "#, fuzzy" in block})
    return entries


ENTRIES = parse_po()


def test_the_po_file_is_not_empty():
    assert len(ENTRIES) > 300


def test_every_string_is_translated_and_none_are_fuzzy():
    bad = [e["id"] for e in ENTRIES if e["fuzzy"] or not e["strs"] or any(not s for s in e["strs"])]
    assert bad == []


def test_placeholders_survive_translation():
    for e in ENTRIES:
        for s in e["strs"]:
            assert sorted(PLACEHOLDER.findall(s)) == sorted(PLACEHOLDER.findall(e["id"])), e["id"]


def test_plural_entries_have_two_forms():
    assert all(len(e["strs"]) == 2 for e in ENTRIES if e["plural"])


# ───────── rendering in Azerbaijani ─────────
@pytest.fixture
def az_in(az, user):
    az.force_login(user)
    return az


@pytest.mark.django_db
def test_login_page_in_azerbaijani(az):
    html = az.get(reverse("login")).content.decode()
    assert "Daxil ol" in html and "İstifadəçi adı" in html and "Parol" in html and 'lang="az"' in html


@pytest.mark.django_db
def test_navigation_and_dashboard_in_azerbaijani(az_in):
    html = az_in.get(reverse("dashboard")).content.decode()
    for text in ["İdarə paneli", "Müştərilər", "Kreditlər", "Ödənişlər", "Hesabatlar", "Xəzinə", "Yeni kredit", "Ödəniş qeyd et", "Ümumi portfel"]:
        assert text in html, text


@pytest.mark.django_db
def test_no_english_chrome_left_on_azerbaijani_pages(az_in):
    make_loan(months_ago=2, customer=CustomerFactory())
    english = ["New loan", "Record payment", "Customers", "Dashboard", "Add investment", "Sign out", "View all", "Search customers"]
    pages = [reverse(n) for n in ["dashboard", "customers:list", "loans:list", "payments:list", "reports:index", "treasury:index", "accounts:settings", "loans:create"]]
    for url in pages:
        html = az_in.get(url).content.decode()
        for word in english:
            assert word not in html, f"{word!r} untranslated on {url}"


@pytest.mark.django_db
def test_statuses_in_azerbaijani(az_in):
    loan = make_loan(months_ago=3, term=6)
    pay(loan, 1, is_late=True)
    html = az_in.get(loan.get_absolute_url()).content.decode()
    for text in ["Gec ödənilib", "Gecikmiş", "Gecikən", "Ödəniş cədvəli", "Qalıq", "PDF yüklə"]:
        assert text in html, text


@pytest.mark.django_db
def test_messages_and_plurals_in_azerbaijani(az_in):
    loan = make_loan(months_ago=2)
    html = az_in.get(loan.get_absolute_url()).content.decode()
    assert "2 taksit gecikib." in html
    r = az_in.post(reverse("loans:cancel", args=[loan.code]), follow=True)
    assert "Kredit ləğv edildi." in r.content.decode()


@pytest.mark.django_db
def test_validation_errors_in_azerbaijani(az_in):
    html = az_in.post(reverse("customers:create"), {"first_name": "A", "last_name": "B", "fin": "bad"}).content.decode()
    assert "FİN 7 hərf və ya rəqəmdən ibarət olmalıdır." in html


@pytest.mark.django_db
def test_numbers_follow_the_language(az_in, user, client):
    make_loan(principal="12400", monthly="1300", term=10)
    assert "12\xa0400" in az_in.get(reverse("loans:list")).content.decode()   # Azerbaijani: space thousands separator
    client.force_login(user)
    client.cookies["django_language"] = "en"
    assert "12,400" in client.get(reverse("loans:list")).content.decode()


@pytest.mark.django_db
def test_csv_headers_and_pdf_in_azerbaijani(az_in):
    loan = make_loan()
    pay(loan, 1)
    assert "Ödəniş" in az_in.get(reverse("payments:export")).content.decode("utf-8-sig")
    assert az_in.get(reverse("loans:pdf", args=[loan.code])).content.startswith(b"%PDF")


@pytest.mark.django_db
def test_treasury_in_azerbaijani(az_in):
    treasury_services.cash_out(account="USD", amount=5)
    html = az_in.get(reverse("treasury:index")).content.decode()
    assert "Mövcud AZN" in html and "USD ehtiyatı" in html and "sıfırdan aşağı" in html


@pytest.mark.django_db
def test_language_switch_round_trip(client, user):
    client.force_login(user)
    client.post(reverse("set_language"), {"language": "az", "next": "/"})
    user.refresh_from_db()
    assert user.language == "az" and client.cookies["django_language"].value == "az"
