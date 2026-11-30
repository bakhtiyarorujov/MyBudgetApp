from datetime import date

import pytest

from apps.core.dates import add_months


@pytest.mark.parametrize("start,months,expected", [
    (date(2025, 1, 31), 1, date(2025, 2, 28)),      # short month: last day
    (date(2024, 1, 31), 1, date(2024, 2, 29)),      # leap year
    (date(2025, 1, 31), 2, date(2025, 3, 31)),      # same day again when it exists
    (date(2025, 1, 31), 3, date(2025, 4, 30)),
    (date(2025, 12, 15), 1, date(2026, 1, 15)),     # year rollover
    (date(2025, 11, 30), 3, date(2026, 2, 28)),
    (date(2025, 5, 10), 24, date(2027, 5, 10)),
    (date(2025, 3, 15), -1, date(2025, 2, 15)),
])
def test_add_months(start, months, expected):
    assert add_months(start, months) == expected
