"""All yfinance access lives here: guarded calls, caching and normalization.

Public functions return FetchResult objects and never raise. Transient failures are
NOT cached (the cached inner function raises, which st.cache_data does not store);
a definitive "symbol not found" is cached for a few minutes so bad input doesn't hammer Yahoo.
Every cache has max_entries: one process serves all visitors, so memory must stay bounded.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
import streamlit as st
import yfinance as yf

from core.fetch import FetchResult, call_with_retry
from core.info_fallback import chart_info
from core.models import CompanyProfile, MacroQuote, PriceData, SearchMatch
from core.normalize import (clean_symbol, is_info_valid, last_and_change, normalize_history, normalize_search,
                            normalize_symbol, profile_from_info)
from core.yf_session import (DataUnavailable, PartialData, chart_status, ensure_shared_session, statement_currency,
                             yf_session)

__all__ = ["DataUnavailable", "PartialData", "ensure_shared_session", "yf_session"]   # re-exported

PRICE_TTL_S = 5 * 60        # prices: 5 minutes
FUNDAMENTALS_TTL_S = 60 * 60  # info / search / fundamentals / news: 1 hour
THIN_RETRY_S = 3 * 60      # an empty Yahoo profile: basics from the price feed, full profile re-asked after this
SHARES_LOOKBACK_DAYS = 120
MAX_QUERY_CHARS = 60        # longer search text is cut (it is a cache key)
FETCHED_KEY = "_fetchedAt"  # when Yahoo really answered, kept inside the cached info dict

MACRO_TICKERS: list[tuple[str, str, str, str]] = [   # key, label, symbol, kind
    ("spx", "S&P 500", "^GSPC", "index"),
    ("ndx", "Nasdaq Comp.", "^IXIC", "index"),
    ("vix", "VIX", "^VIX", "index"),
    ("tnx", "US 10Y Yield", "^TNX", "yield"),   # quoted in percent (4.97 = 4.97%)
    ("dxy", "US Dollar Idx", "DX-Y.NYB", "fx"),
]
BENCHMARK = "^GSPC"
log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- search
def _yf_search(query: str, limit: int) -> list[dict[str, Any]]:
    res = yf.Search(query, max_results=limit, news_count=0, lists_count=0, recommended=0,
                    include_cb=False, enable_fuzzy_query=True, timeout=10, raise_errors=False)
    if "quotes" not in (res.response or {}):   # yfinance swallows non-JSON replies into {}: retry, don't cache
        raise DataUnavailable("search returned no data")
    return list(res.quotes or [])


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False, max_entries=500)
def _search_cached(query: str, limit: int) -> list[SearchMatch]:
    res = call_with_retry(_yf_search, query, limit, retries=2, timeout_s=12)
    if not res.ok:
        raise DataUnavailable(res.error)
    matches = normalize_search(res.value, limit=limit)
    if not matches and "." in query:   # 'brk.b' -> 'BRK-B'
        alt = normalize_symbol(query)
        if alt != query.upper():
            alt_res = call_with_retry(_yf_search, alt, limit, retries=1, timeout_s=12)
            if not alt_res.ok:   # a failed alt search is not "no match": don't cache it
                raise DataUnavailable(alt_res.error)
            matches = normalize_search(alt_res.value, limit=limit)
    return matches


def search_tickers(query: str, limit: int = 8) -> FetchResult[list[SearchMatch]]:
    """Ticker / company-name search. Empty query -> empty list."""
    q = (query or "").strip()[:MAX_QUERY_CHARS]
    if not q:
        return FetchResult(value=[])
    try:
        return FetchResult(value=_search_cached(q, limit))
    except DataUnavailable as exc:
        return FetchResult(value=[], error=str(exc))


# ---------------------------------------------------------------- profile
def _yf_info(symbol: str) -> dict[str, Any]:
    return yf.Ticker(symbol).info or {}


def _latest_shares(t: Any) -> float | None:
    """Latest share count (Yahoo fundamentals timeseries), None if unavailable."""
    try:
        start = (_now() - timedelta(days=SHARES_LOOKBACK_DAYS)).date().isoformat()
        s = t.get_shares_full(start=start)
        s = pd.to_numeric(s, errors="coerce").dropna() if s is not None else None
        return float(s.iloc[-1]) if s is not None and len(s) else None
    except Exception as exc:     # optional extra: never fail the fallback over it
        log.info("shares lookup failed: %s", exc)
        return None


def _yf_chart_info(symbol: str) -> dict[str, Any]:
    """Ticker.info-shaped basics from the chart endpoint (see core/info_fallback.py); equities also get an
    estimated market cap from the latest share count."""
    t = yf.Ticker(symbol)
    hist = t.history(period="5d", auto_adjust=False)    # unadjusted: the previous close must match the quote's basis
    closes = hist["Close"] if hist is not None and "Close" in hist else None
    meta = t.history_metadata or {}
    if meta.get("regularMarketPrice") is None:   # yfinance hides errors: tell "unknown ticker" from an outage
        code = chart_status(symbol)
        if code not in (200, 400, 404, 422):
            raise DataUnavailable(f"price feed answered HTTP {code}")
        return {}
    equity = str(meta.get("instrumentType", "")).upper() == "EQUITY"
    info = chart_info(symbol, meta, closes, _latest_shares(t) if equity else None)
    if equity and info:
        try:
            info["financialCurrency"] = statement_currency(symbol)
        except Exception as exc:  # noqa: BLE001 - without it the statement sections stay hidden (never guessed)
            log.info("statement currency lookup failed: %s", exc)
    return {k: v for k, v in info.items() if v is not None}


class _ThinInfo(DataUnavailable):
    """Ticker.info came back empty/invalid. Raised inside the 1-hour cache so it is never stored there."""


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False, max_entries=500)
def _full_info_cached(symbol: str) -> dict[str, Any]:
    """Yahoo's full Ticker.info; only a valid answer is cached."""
    res = call_with_retry(_yf_info, symbol, retries=3)
    if not res.ok:
        raise DataUnavailable(res.error)
    info = dict(res.value or {})
    if not is_info_valid(info):
        raise _ThinInfo(f"{len(info)} keys")
    info[FETCHED_KEY] = _now()
    return info


@st.cache_data(ttl=THIN_RETRY_S, show_spinner=False, max_entries=500)
def _fallback_info_cached(symbol: str) -> dict[str, Any]:
    """Chart-endpoint basics, cached briefly; {} = the price feed does not know the symbol either."""
    fb = call_with_retry(_yf_chart_info, symbol, retries=2)
    if not fb.ok:
        raise DataUnavailable(fb.error)
    return {**fb.value, FETCHED_KEY: _now()} if fb.value else {}


_thin_until: dict[str, float] = {}    # symbol -> monotonic time before which the full info is not re-asked
_MAX_THIN = 1000


def _info_cached(symbol: str) -> dict[str, Any]:
    """Raw Ticker.info (shared by the profile, ratios and peers). Raises DataUnavailable on transient errors.

    Yahoo sometimes answers cloud hosts with an empty profile. Then the chart endpoint's basics are used
    (marked `_infoSource: chart`) and the full profile is asked again after THIN_RETRY_S, so a thin answer
    never sticks for the whole hour. An unknown symbol comes back as an empty/invalid dict.
    """
    if time.monotonic() >= _thin_until.get(symbol, 0.0):
        try:
            return _full_info_cached(symbol)
        except DataUnavailable as exc:      # thin or failed: fall back, retry the full one later
            log.warning("info for %s unavailable (%s) - using chart fallback for %ds", symbol, exc, THIN_RETRY_S)
            if len(_thin_until) >= _MAX_THIN:
                _thin_until.clear()
            _thin_until[symbol] = time.monotonic() + THIN_RETRY_S
    return _fallback_info_cached(symbol)


def get_info(symbol: str) -> FetchResult[dict[str, Any]]:
    """Raw Ticker.info dict ({} or a tiny dict for unknown symbols; check is_info_valid)."""
    sym = clean_symbol(symbol)
    if not sym:
        return FetchResult(value={})
    try:
        return FetchResult(value=_info_cached(sym))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


def get_profile(symbol: str) -> FetchResult[CompanyProfile]:
    """Header-card profile (cheap: built from the cached info). error='not_found' for unknown symbols."""
    sym = clean_symbol(symbol)
    if not sym:
        return FetchResult(value=None, error="not_found")
    try:
        info = _info_cached(sym)
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))
    prof = profile_from_info(sym, info, now=_now())
    if prof is not None and info.get(FETCHED_KEY) is not None:
        prof.fetched_at = info[FETCHED_KEY]         # when Yahoo answered, not when this page was drawn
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


@st.cache_data(ttl=PRICE_TTL_S, show_spinner=False, max_entries=100)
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


@st.cache_data(ttl=PRICE_TTL_S, show_spinner=False, max_entries=1)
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
