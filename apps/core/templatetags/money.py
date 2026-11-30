from decimal import Decimal, InvalidOperation

from django import template
from django.utils.formats import number_format

register = template.Library()


@register.filter
def azn(value, symbol=True):
    """Format a Decimal as '₼ 12,400' (two decimals only when needed)."""
    if value in (None, ""):
        return ""
    try:
        d = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return value
    places = 0 if d == d.to_integral_value() else 2
    text = number_format(abs(d), decimal_pos=places, use_l10n=True, force_grouping=True)
    if d < 0:
        text = "−" + text
    return f"₼ {text}" if symbol else text


@register.filter
def initials(name):
    parts = str(name or "").split()
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


@register.filter
def pct(value):
    try:
        return f"{int(round(float(value)))}"
    except (TypeError, ValueError):
        return "0"


SYMBOLS = {"AZN": "₼", "LENDING": "₼", "USD": "$", "EUR": "€"}


@register.filter
def pot_money(value, account):
    """Format an amount in a pot's currency: '₼ 1,200', '$ 50.25', '€ −10'. Accepts a pot key or currency code."""
    if value in (None, ""):
        return ""
    d = Decimal(value)
    places = 0 if d == d.to_integral_value() else 2
    text = number_format(abs(d), decimal_pos=places, use_l10n=True, force_grouping=True)
    return f"{SYMBOLS.get(account, '')} {'−' if d < 0 else ''}{text}".strip()


@register.filter
def signed_pot_money(value, account):
    d = Decimal(value)
    text = pot_money(abs(d), account)
    return f"+{text}" if d > 0 else (f"−{text}" if d < 0 else text)


@register.filter
def rate(value):
    """Exchange rate to 4 decimals: 1.7 -> 1.7000."""
    if value in (None, ""):
        return ""
    return number_format(Decimal(value), decimal_pos=4, use_l10n=True)
