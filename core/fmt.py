"""Pure number-formatting helpers (no Streamlit). Missing values render as "N/A"."""
from __future__ import annotations

import math

NA = "N/A"

_CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "INR": "₹",
    "KRW": "₩", "CHF": "CHF ", "CAD": "C$", "AUD": "A$", "HKD": "HK$", "ILS": "₪",
}
_SUBUNIT_CODES = {"GBp": "GBp", "GBX": "GBp", "ILA": "ILA", "ZAc": "ZAc"}


def is_missing(value: object) -> bool:
    """True for None, NaN, inf or non-numeric values."""
    if value is None:
        return True
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return True
    return math.isnan(f) or math.isinf(f)


def currency_symbol(currency: str | None) -> str:
    """Symbol for a currency code; falls back to the code plus a space."""
    if not currency:
        return ""
    if currency in _SUBUNIT_CODES:   # pence / agorot / cents quotes: never show the major-unit symbol
        return f"{_SUBUNIT_CODES[currency]} "
    return _CURRENCY_SYMBOLS.get(currency.upper(), f"{currency.upper()} ")


def fmt_big(value: float | None, prefix: str = "", decimals: int = 2) -> str:
    """Compact large numbers: 1.23T, 340.5B, 12.0M, 9.1K."""
    if is_missing(value):
        return NA
    v = float(value)  # type: ignore[arg-type]
    sign = "-" if v < 0 else ""
    v = abs(v)
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= div:
            return f"{sign}{prefix}{v / div:.{decimals}f}{suffix}"
    return f"{sign}{prefix}{v:.{decimals}f}"


def fmt_price(value: float | None, currency: str | None = None, decimals: int = 2) -> str:
    """Price with thousands separator and currency symbol."""
    if is_missing(value):
        return NA
    return f"{currency_symbol(currency)}{float(value):,.{decimals}f}"  # type: ignore[arg-type]


def fmt_num(value: float | None, decimals: int = 2) -> str:
    """Plain number with thousands separator."""
    if is_missing(value):
        return NA
    return f"{float(value):,.{decimals}f}"  # type: ignore[arg-type]


def fmt_pct(value: float | None, decimals: int = 2, signed: bool = False) -> str:
    """Format a FRACTION as percent: 0.124 -> '12.40%'. signed adds '+' for positives."""
    if is_missing(value):
        return NA
    v = float(value) * 100  # type: ignore[arg-type]
    return f"{v:+.{decimals}f}%" if signed else f"{v:.{decimals}f}%"


def fmt_change(abs_change: float | None, pct_change: float | None, decimals: int = 2) -> str:
    """'+1.23 (+0.45%)' style change string; pct_change is a fraction."""
    if is_missing(abs_change) and is_missing(pct_change):
        return NA
    parts = []
    if not is_missing(abs_change):
        parts.append(f"{float(abs_change):+,.{decimals}f}")  # type: ignore[arg-type]
    if not is_missing(pct_change):
        p = fmt_pct(pct_change, decimals, signed=True)
        parts.append(f"({p})" if parts else p)
    return " ".join(parts)
