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
