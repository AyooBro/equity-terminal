"""All yfinance access lives here: guarded calls, caching and normalization.

Public functions return FetchResult objects and never raise. Transient failures are
NOT cached (the cached inner function raises, which st.cache_data does not store);
a definitive "symbol not found" IS cached so bad input doesn't hammer Yahoo.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st
import yfinance as yf

from core.fetch import FetchResult, call_with_retry
from core.models import CompanyProfile, MacroQuote, PriceData, SearchMatch
from core.normalize import (last_and_change, normalize_history, normalize_search,
                            normalize_symbol, profile_from_info)

PRICE_TTL_S = 5 * 60        # prices: 5 minutes
FUNDAMENTALS_TTL_S = 60 * 60  # info / search / fundamentals / news: 1 hour

MACRO_TICKERS: list[tuple[str, str, str, str]] = [   # key, label, symbol, kind
    ("spx", "S&P 500", "^GSPC", "index"),
    ("ndx", "Nasdaq Comp.", "^IXIC", "index"),
    ("vix", "VIX", "^VIX", "index"),
    ("tnx", "US 10Y Yield", "^TNX", "yield"),   # quoted in percent (4.97 = 4.97%)
    ("dxy", "US Dollar Idx", "DX-Y.NYB", "fx"),
]
BENCHMARK = "^GSPC"


class DataUnavailable(Exception):
    """Transient fetch failure; raised inside cached functions so it is not cached."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- search
def _yf_search(query: str, limit: int) -> list[dict[str, Any]]:
    res = yf.Search(query, max_results=limit, news_count=0, lists_count=0, recommended=0,
                    include_cb=False, enable_fuzzy_query=True, timeout=10, raise_errors=False)
    return list(res.quotes or [])


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _search_cached(query: str, limit: int) -> list[SearchMatch]:
    res = call_with_retry(_yf_search, query, limit, retries=2, timeout_s=12)
    if not res.ok:
        raise DataUnavailable(res.error)
    matches = normalize_search(res.value, limit=limit)
    if not matches and "." in query:   # 'brk.b' -> 'BRK-B'
        alt = normalize_symbol(query)
        if alt != query.upper():
            alt_res = call_with_retry(_yf_search, alt, limit, retries=1, timeout_s=12)
            matches = normalize_search(alt_res.value, limit=limit) if alt_res.ok else []
    return matches


def search_tickers(query: str, limit: int = 8) -> FetchResult[list[SearchMatch]]:
    """Ticker / company-name search. Empty query -> empty list."""
    q = (query or "").strip()
    if not q:
        return FetchResult(value=[])
    try:
        return FetchResult(value=_search_cached(q, limit))
    except DataUnavailable as exc:
        return FetchResult(value=[], error=str(exc))


# ---------------------------------------------------------------- profile
def _yf_info(symbol: str) -> dict[str, Any]:
    return yf.Ticker(symbol).info or {}


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _info_cached(symbol: str) -> dict[str, Any]:
    """Raw Ticker.info (shared by the profile, ratios and peers). Transient errors not cached."""
    res = call_with_retry(_yf_info, symbol, retries=3)
    if not res.ok:
        raise DataUnavailable(res.error)
    return dict(res.value or {})


def get_info(symbol: str) -> FetchResult[dict[str, Any]]:
    """Raw Ticker.info dict ({} or a tiny dict for unknown symbols; check is_info_valid)."""
    try:
        return FetchResult(value=_info_cached(normalize_symbol(symbol)))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _profile_cached(symbol: str) -> CompanyProfile | None:
    return profile_from_info(symbol, _info_cached(symbol), now=_now())   # None = not found (cached)


def get_profile(symbol: str) -> FetchResult[CompanyProfile]:
    """Header-card profile. error='not_found' for unknown symbols."""
    sym = normalize_symbol(symbol)
    if not sym:
        return FetchResult(value=None, error="not_found")
    try:
        prof = _profile_cached(sym)
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))
    return FetchResult(value=prof) if prof else FetchResult(value=None, error="not_found")


# ---------------------------------------------------------------- prices
def _yf_history(symbol: str, period: str, interval: str) -> pd.DataFrame:
    return yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=True)


def _history(symbol: str, period: str, interval: str) -> PriceData:
    res = call_with_retry(_yf_history, symbol, period, interval,
                          is_empty=lambda df: df is None or df.empty)
    if not res.ok:
        raise DataUnavailable(res.error)
    return PriceData(symbol=symbol, interval=interval, df=normalize_history(res.value), fetched_at=_now())


@st.cache_data(ttl=PRICE_TTL_S, show_spinner=False)
def _history_cached(symbol: str, period: str, interval: str) -> PriceData:
    return _history(symbol, period, interval)


def get_history(symbol: str, period: str = "max", interval: str = "1d") -> FetchResult[PriceData]:
    """OHLCV history (normalized). Daily 'max' is the base for most chart ranges and SMAs."""
    try:
        return FetchResult(value=_history_cached(normalize_symbol(symbol), period, interval))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


# ---------------------------------------------------------------- macro bar
def _macro_one(spec: tuple[str, str, str, str]) -> MacroQuote:
    key, label, symbol, kind = spec
    res = call_with_retry(_yf_history, symbol, "5d", "1d", retries=2,
                          is_empty=lambda df: df is None or df.empty)
    if not res.ok:
        return MacroQuote(key, label, symbol, None, None, None, kind, error=res.error)
    last, chg, pct, ts = last_and_change(normalize_history(res.value)["close"])
    return MacroQuote(key, label, symbol, last, chg, pct, kind, as_of=ts)


@st.cache_data(ttl=PRICE_TTL_S, show_spinner=False)
def _macro_cached() -> tuple[list[MacroQuote], datetime]:
    with ThreadPoolExecutor(max_workers=len(MACRO_TICKERS)) as pool:
        quotes = list(pool.map(_macro_one, MACRO_TICKERS))
    if all(q.error for q in quotes):
        raise DataUnavailable(quotes[0].error)
    return quotes, _now()


def get_macro() -> FetchResult[tuple[list[MacroQuote], datetime]]:
    """Macro bar quotes plus fetch time. Individual failed cells carry .error."""
    try:
        return FetchResult(value=_macro_cached())
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


def get_risk_free() -> FetchResult[float]:
    """Current US 10-year Treasury yield as a fraction (^TNX is quoted in percent), from the macro cache."""
    res = get_macro()
    if not res.ok or res.value is None:
        return FetchResult(value=None, error=res.error or "macro data unavailable")
    tnx = next((q for q in res.value[0] if q.key == "tnx"), None)
    if tnx is None or tnx.last is None:
        return FetchResult(value=None, error=(tnx.error if tnx else None) or "^TNX unavailable")
    return FetchResult(value=float(tnx.last) / 100.0)
