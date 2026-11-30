"""The one end-to-end test from the spec: create customer, create loan, record two payments, check the dashboard.

Needs Playwright (requirements-dev.txt) and a Chromium. Point E2E_CHROME at a Chrome/Chromium binary
if Playwright's own browser is not installed. The test is skipped, not failed, when no browser can start.
"""
import os
import re

import pytest

from apps.accounts.tests.factories import UserFactory

playwright_sync = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def page(live_server):
    UserFactory(username="owner")      # before Playwright starts its event loop (the ORM refuses to run inside one)
    with playwright_sync.sync_playwright() as p:
        try:
            kwargs = {"executable_path": os.environ["E2E_CHROME"]} if os.environ.get("E2E_CHROME") else {}
            browser = p.chromium.launch(args=["--no-sandbox"], **kwargs)
        except Exception as exc:  # no browser installed
            pytest.skip(f"No browser for Playwright: {str(exc).splitlines()[0]}")
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.route(re.compile(r"fonts\.(googleapis|gstatic)\.com"), lambda r: r.abort())   # keep the test offline
        page.set_default_timeout(10_000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        yield page, errors
        browser.close()


def test_customer_loan_two_payments_dashboard(page, live_server):
    page, errors = page
    base = live_server.url

    # sign in
    page.goto(f"{base}/login/")
    page.fill("#id_username", "owner")
    page.fill("#id_password", "pass12345!x")
    page.click("main button:has-text('Sign in')")
    page.wait_for_url(f"{base}/", wait_until="domcontentloaded")

    # customer
    page.goto(f"{base}/customers/new/", wait_until="domcontentloaded")
    page.fill("#id_first_name", "Aysel")
    page.fill("#id_last_name", "Mammadova")
    page.click("form button:has-text('Save')")
    page.wait_for_selector("text=Customer Aysel Mammadova added.")

    # loan: 1000 principal, 10 months, 120 a month (typed, not calculated); the live summary appears
    page.click("header >> text=New loan")
    page.wait_for_url(re.compile(r"/loans/new/\?customer="))
    page.fill("#id_principal", "1000")
    page.fill("#id_term_months", "10")
    page.fill("#id_monthly_payment", "120")
    page.wait_for_selector("#loan-preview >> text=Total repayable")
    assert "₼ 1,200" in page.inner_text("#loan-preview") and "20.0%" in page.inner_text("#loan-preview")
    page.click("form button:has-text('Create loan')")
    page.wait_for_selector("text=created.")
    assert re.search(r"/loans/L-\d{4}-001/", page.url)

    # two payments through the modal
    for n in (1, 2):
        page.click("header >> text=Record payment")
        page.wait_for_selector("dialog[open]")
        page.click("dialog button:has-text('Confirm payment')")
        page.wait_for_selector(f"text=Payment {n} of 10 recorded.")
    assert "2 of 10 months" in page.inner_text("main")
    assert "₼ 960" in page.inner_text("main")                      # 1200 - 2 × 120

    # dashboard: remaining 960; cash = -1000 + 240 = -760 (nothing invested yet); portfolio 960 - 760 = 200
    page.goto(f"{base}/", wait_until="domcontentloaded")
    text = page.inner_text("main")
    assert "₼ 960" in text and "₼ −760" in text and "₼ 200" in text
    assert "Aysel Mammadova" in text
    assert errors == []
