"""All yfinance access lives here: guarded calls, caching and normalization.

Public functions return FetchResult objects and never raise. Transient failures are
NOT cached (the cached inner function raises, which st.cache_data does not store);
a definitive "symbol not found" IS cached so bad input doesn't hammer Yahoo.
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
from core.info_fallback import FALLBACK_SOURCE_KEY, chart_info
from core.models import CompanyProfile, MacroQuote, PriceData, SearchMatch
from core.normalize import (is_info_valid, last_and_change, normalize_history, normalize_search,
                            normalize_symbol, profile_from_info)

PRICE_TTL_S = 5 * 60        # prices: 5 minutes
FUNDAMENTALS_TTL_S = 60 * 60  # info / search / fundamentals / news: 1 hour
THIN_RETRY_S = 3 * 60      # an empty Yahoo profile: basics from the price feed, full profile re-asked after this
SHARES_LOOKBACK_DAYS = 120

MACRO_TICKERS: list[tuple[str, str, str, str]] = [   # key, label, symbol, kind
    ("spx", "S&P 500", "^GSPC", "index"),
    ("ndx", "Nasdaq Comp.", "^IXIC", "index"),
    ("vix", "VIX", "^VIX", "index"),
    ("tnx", "US 10Y Yield", "^TNX", "yield"),   # quoted in percent (4.97 = 4.97%)
    ("dxy", "US Dollar Idx", "DX-Y.NYB", "fx"),
]
BENCHMARK = "^GSPC"
log = logging.getLogger(__name__)


class DataUnavailable(Exception):
    """Transient fetch failure; raised inside cached functions so it is not cached."""


class PartialData(DataUnavailable):
    """Some parts of a bundle failed after retries: raised inside the cached function (so the
    incomplete bundle is NOT cached for an hour) carrying the partial value for the public wrapper."""

    def __init__(self, message: str, value: Any) -> None:
        super().__init__(message)
        self.value = value


# ---------------------------------------------------------------- shared HTTP session
# curl_cffi gives each thread its own curl handle; fresh handles resolving DNS at the same time stall
# 2-8 s on Windows (macro bar, prefetch, any parallel fetch). One session with a shared DNS + TLS-session
# cache removes the stall. YfData is a process-wide singleton, so installing it covers every yf.Ticker.
_SESSION: Any = None


def yf_session() -> Any:
    """The shared curl_cffi session (None if it could not be created); pass to yf.download(session=...)."""
    return _SESSION


def _shared_new_session() -> Any:
    from yfinance._http import new_session
    return _SESSION if _SESSION is not None else new_session()


def ensure_shared_session() -> None:
    """(Re)install the shared session on yfinance's YfData singleton; silent no-op on any failure.

    yf.download(session=None) swaps a fresh default session into the singleton (stalling in-flight prefetch
    threads on DNS again), so yfinance.multi's session factory is pointed at the shared session too."""
    global _SESSION
    try:
        from yfinance.data import YfData
        if _SESSION is None:
            from curl_cffi import requests as curl_requests
            from curl_cffi.curl import CurlShare
            _SESSION = curl_requests.Session(impersonate="chrome",
                                             curl_share=CurlShare(dns=True, ssl_session=True))
        data = YfData()
        if getattr(data, "_session", None) is not _SESSION:
            YfData(session=_SESSION)
        import yfinance.multi as yf_multi   # yf.download(session=None) would swap in yfinance's default session
        if getattr(yf_multi, "new_session", None) is not _shared_new_session:
            yf_multi.new_session = _shared_new_session
    except Exception:  # noqa: BLE001 - fall back to yfinance's default session
        log.debug("shared curl session not installed", exc_info=True)


ensure_shared_session()


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- search
def _yf_search(query: str, limit: int) -> list[dict[str, Any]]:
    res = yf.Search(query, max_results=limit, news_count=0, lists_count=0, recommended=0,
                    include_cb=False, enable_fuzzy_query=True, timeout=10, raise_errors=False)
    if "quotes" not in (res.response or {}):   # yfinance swallows non-JSON replies into {}: retry, don't cache
        raise DataUnavailable("search returned no data")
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
            if not alt_res.ok:   # a failed alt search is not "no match": don't cache it
                raise DataUnavailable(alt_res.error)
            matches = normalize_search(alt_res.value, limit=limit)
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
    hist = t.history(period="5d", auto_adjust=True)
    closes = hist["Close"] if hist is not None and "Close" in hist else None
    meta = t.history_metadata or {}
    shares = _latest_shares(t) if str(meta.get("instrumentType", "")).upper() == "EQUITY" else None
    return chart_info(symbol, meta, closes, shares)


class _ThinInfo(DataUnavailable):
    """Ticker.info came back empty/invalid. Raised inside the 1-hour cache so it is never stored there."""


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _full_info_cached(symbol: str) -> dict[str, Any]:
    """Yahoo's full Ticker.info; only a valid answer is cached."""
    res = call_with_retry(_yf_info, symbol, retries=3)
    if not res.ok:
        raise DataUnavailable(res.error)
    info = dict(res.value or {})
    if not is_info_valid(info):
        raise _ThinInfo(f"{len(info)} keys")
    return info


@st.cache_data(ttl=THIN_RETRY_S, show_spinner=False)
def _fallback_info_cached(symbol: str) -> dict[str, Any]:
    """Chart-endpoint basics, cached briefly; {} = the price feed does not know the symbol either."""
    fb = call_with_retry(_yf_chart_info, symbol, retries=2)
    if not fb.ok:
        raise DataUnavailable(fb.error)
    return dict(fb.value or {})


_thin_until: dict[str, float] = {}    # symbol -> monotonic time before which the full info is not re-asked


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
            _thin_until[symbol] = time.monotonic() + THIN_RETRY_S
    return _fallback_info_cached(symbol)


def get_info(symbol: str) -> FetchResult[dict[str, Any]]:
    """Raw Ticker.info dict ({} or a tiny dict for unknown symbols; check is_info_valid)."""
    try:
        return FetchResult(value=_info_cached(normalize_symbol(symbol)))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _profile_cached(symbol: str, source: str) -> CompanyProfile | None:
    """`source` ('full' / 'chart') is only a cache key: a basics-only profile never hides the full one."""
    return profile_from_info(symbol, _info_cached(symbol), now=_now())   # None = not found (cached)


def get_profile(symbol: str) -> FetchResult[CompanyProfile]:
    """Header-card profile. error='not_found' for unknown symbols."""
    sym = normalize_symbol(symbol)
    if not sym:
        return FetchResult(value=None, error="not_found")
    try:
        source = "chart" if _info_cached(sym).get(FALLBACK_SOURCE_KEY) else "full"
        prof = _profile_cached(sym, source)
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
