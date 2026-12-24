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


def _signed(prefix: str, negative: bool, body: str) -> str:
    """Place the minus sign: before a glyph symbol ('-$0.53'), after a code prefix ('GBp -1.20', 'CHF -3.00')."""
    if not negative:
        return f"{prefix}{body}"
    if prefix.endswith(" "):
        return f"{prefix}-{body}"
    return f"-{prefix}{body}"


def fmt_big(value: float | None, prefix: str = "", decimals: int = 2) -> str:
    """Compact large numbers: 1.23T, 340.5B, 12.0M, 9.1K (negatives: '-$2.50B', 'GBp -1.20M')."""
    if is_missing(value):
        return NA
    v = float(value)  # type: ignore[arg-type]
    neg = v < 0
    v = abs(v)
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= div:
            return _signed(prefix, neg, f"{v / div:.{decimals}f}{suffix}")
    return _signed(prefix, neg, f"{v:.{decimals}f}")


def _digits(v: float, decimals: int) -> str:
    """|v| with `decimals` places; values under 1 get up to 4 significant digits (never fewer than `decimals`)."""
    if not 0 < v < 1:
        return f"{v:,.{decimals}f}"
    places = min(decimals + 12, 3 - math.floor(math.log10(v)))
    text = f"{v:.{max(places, decimals)}f}"
    whole, _, frac = text.partition(".")
    return f"{whole}.{frac.rstrip('0').ljust(decimals, '0')}" if decimals else whole


def price_decimals(symbol: str | None, quote_type: str | None = None, price: float | None = None) -> int:
    """Decimal places for prices of this instrument: 4 for exchange rates (EURUSD=X moves in the 4th decimal),
    2 otherwise. With `price` below 1: enough for 4 significant digits (changes and chart axes of cheap coins)."""
    base = 4 if (quote_type or "").upper() == "CURRENCY" or (symbol or "").upper().endswith("=X") else 2
    if is_missing(price) or not 0 < abs(float(price)) < 1:  # type: ignore[arg-type]
        return base
    return max(base, min(14, 3 - math.floor(math.log10(abs(float(price))))))  # type: ignore[arg-type]


def fmt_price(value: float | None, currency: str | None = None, decimals: int = 2) -> str:
    """Price with thousands separator and currency symbol; negatives read '-$0.53' / 'GBp -1.20'.
    Below 1 it keeps 4 significant digits when they matter ('$0.00001234', '$0.8567', but '$0.53')."""
    if is_missing(value):
        return NA
    v = float(value)  # type: ignore[arg-type]
    body = _digits(abs(v), decimals)
    return _signed(currency_symbol(currency), v < 0 and body.strip("0.,") != "", body)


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
