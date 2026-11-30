import calendar
from datetime import date


def add_months(start: date, months: int) -> date:
    """Same day of month, or the last day when the target month is shorter (31 Jan + 1 month = 28/29 Feb)."""
    index = start.year * 12 + (start.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))
