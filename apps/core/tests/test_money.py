from decimal import Decimal

import pytest
from django.template import Context, Template
from django.utils import translation

from apps.core.templatetags.money import azn, initials


def test_whole_amounts_have_no_decimals():
    assert azn(Decimal("12400.00")) == "₼ 12,400"


def test_fractions_keep_two_decimals():
    assert azn(Decimal("12400.5")) == "₼ 12,400.50"
    assert azn(Decimal("0.07")) == "₼ 0.07"


def test_negative_amounts():
    assert azn(Decimal("-300")) == "₼ −300"


def test_none_and_junk():
    assert azn(None) == ""
    assert azn("abc") == "abc"


def test_azerbaijani_uses_local_separators():
    with translation.override("az"):
        assert azn(Decimal("1234.5")) == "₼ 1\xa0234,50"  # Azerbaijani: space thousands, comma decimals


def test_initials():
    assert initials("Aysel Mammadova") == "AM"
    assert initials("Admin") == "AD"
    assert initials("") == "?"


@pytest.mark.parametrize("status,word", [
    ("paid", "Paid on time"), ("paid_late", "Paid late"), ("overdue", "Overdue"),
    ("due_soon", "Due soon"), ("upcoming", "Upcoming"), ("active", "Active"),
    ("delayed", "Delayed"), ("completed", "Completed"), ("cancelled", "Cancelled"),
])
def test_status_pill_labels(status, word):
    html = Template('{% include "components/status_pill.html" with status=s %}').render(Context({"s": status}))
    assert word in html


def test_status_colours_are_only_status_colours():
    def render(s):
        return Template('{% include "components/status_pill.html" with status=s %}').render(Context({"s": s}))
    assert "info-container" in render("due_soon")
    assert "primary" not in render("due_soon") and "tertiary" not in render("overdue")
