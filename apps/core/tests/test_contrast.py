"""Spec accessibility rule: text contrast at least 4.5:1 in both themes (tokens in static/src/input.css)."""
import re
from pathlib import Path

import pytest

CSS = (Path(__file__).resolve().parents[3] / "static/src/input.css").read_text()


def tokens(block: str) -> dict:
    body = re.search(block + r"\s*\{(.*?)\n\}", CSS, re.S).group(1)
    return {m.group(1): tuple(int(x) for x in m.group(2).split()) for m in re.finditer(r"--c-([\w-]+):\s*(\d+ \d+ \d+);", body)}


LIGHT, DARK = tokens(r":root"), tokens(r"\.dark")


def lum(rgb):
    f = lambda c: (c / 255) / 12.92 if c / 255 <= 0.03928 else (((c / 255) + 0.055) / 1.055) ** 2.4
    r, g, b = map(f, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    hi, lo = sorted([lum(a), lum(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# (text token, background token): every pair the templates actually use for text
PAIRS = [
    ("on-surface", "surface"), ("on-surface", "surface-container-lowest"), ("on-surface", "surface-container-low"),
    ("on-surface", "surface-container"), ("on-surface-variant", "surface"), ("on-surface-variant", "surface-container-lowest"),
    ("on-surface-variant", "surface-container-low"), ("on-surface-variant", "surface-container"),
    ("primary", "surface"), ("primary", "surface-container-lowest"), ("primary", "surface-container-low"),
    ("secondary", "surface-container-lowest"), ("secondary", "surface-container-low"), ("secondary", "secondary-fixed"),
    ("tertiary", "surface-container-lowest"), ("error", "surface-container-lowest"),
    ("success-strong", "surface-container-lowest"), ("success-strong", "surface-container-low"),
    ("on-action", "primary-container"),                       # primary button
    ("on-secondary", "secondary"),                            # secondary button
    ("on-error", "error"),                                    # danger button
    ("on-primary-container", "primary-container"),            # active nav pill
    ("on-success-container", "success-container"), ("on-info-container", "info-container"),
    ("on-error-container", "error-container"),
    ("inverse-on-surface", "inverse-surface"),                # toasts
    ("on-surface", "secondary-fixed"),
]


@pytest.mark.parametrize("theme,t", [("light", LIGHT), ("dark", DARK)])
@pytest.mark.parametrize("fg,bg", PAIRS)
def test_text_pairs_meet_aa(theme, t, fg, bg):
    assert ratio(t[fg], t[bg]) >= 4.5, f"{theme}: {fg} on {bg} = {ratio(t[fg], t[bg]):.2f}"


def test_both_themes_define_the_same_tokens():
    assert LIGHT.keys() == DARK.keys()
