"""yfinance access for event-style data: earnings, ownership/insiders, news, analyst views.

Same contract as core/data.py: public functions return FetchResult and never raise.
Each cached function returns a *raw* bundle (frames/dicts as yfinance gives them, empty
when Yahoo has nothing, e.g. ETFs or non-US upgrades); normalization lives in
core/earnings.py, core/ownership.py, core/news.py and core/analyst.py.
A part that fails transiently is recorded in `errors`; if every part fails the whole
bundle raises DataUnavailable inside the cached function so the failure is not cached. If only
some parts fail, PartialData carries the bundle out uncached: the wrapper returns it with
error "partial: ..." (bundle.errors lists the failed parts) and the next rerun retries.
Schema notes: docs/DATA_NOTES.md ("Phase 4").
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

import pandas as pd
import streamlit as st
import yfinance as yf

from core.data import FUNDAMENTALS_TTL_S, DataUnavailable, PartialData, _now
from core.fetch import FetchResult, call_with_retry
from core.normalize import normalize_symbol

# yfinance logs "HTTP Error 404 ... No fundamentals data found" for ETFs/indices; that is a normal empty result.
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

EARNINGS_DATES_LIMIT = 16   # ~4 years of quarterly reports (Yahoo max is 100)
NEWS_COUNT = 40


@dataclass
class EarningsRaw:
    """Raw earnings bundle: Yahoo calendar, earnings dates and earnings history, plus failed parts."""

    calendar: dict = field(default_factory=dict)            # Ticker.calendar ({} for funds)
    dates: pd.DataFrame = field(default_factory=pd.DataFrame)    # get_earnings_dates: newest first, NY tz, Surprise(%) in PERCENT
    history: pd.DataFrame = field(default_factory=pd.DataFrame)  # earnings_history: 4 rows, surprisePercent FRACTION
    errors: list[str] = field(default_factory=list)
    fetched_at: datetime | None = None


@dataclass
class OwnershipRaw:
    """Raw ownership bundle: major/institutional/mutual-fund holders and insider transactions."""

    major: pd.DataFrame = field(default_factory=pd.DataFrame)          # index labels, column "Value" (fractions + count)
    institutional: pd.DataFrame = field(default_factory=pd.DataFrame)  # <=10 rows
    mutualfund: pd.DataFrame = field(default_factory=pd.DataFrame)     # <=10 rows
    insider_tx: pd.DataFrame = field(default_factory=pd.DataFrame)     # <=150 rows, newest first
    errors: list[str] = field(default_factory=list)
    fetched_at: datetime | None = None


@dataclass
class AnalystRaw:
    """Raw analyst bundle: monthly recommendation counts, rating changes and price targets."""

    recommendations: pd.DataFrame = field(default_factory=pd.DataFrame)  # period 0m,-1m,..; strongBuy..strongSell
    upgrades: pd.DataFrame = field(default_factory=pd.DataFrame)         # GradeDate index, newest first; US only
    targets: dict = field(default_factory=dict)                          # current/low/high/mean/median (quote ccy)
    errors: list[str] = field(default_factory=list)
    fetched_at: datetime | None = None


def _frame(value: Any) -> pd.DataFrame:
    return value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()


def _parts(symbol: str, getters: dict[str, Callable[[yf.Ticker], Any]]) -> tuple[dict[str, Any], list[str]]:
    """Run each getter on one shared Ticker (ownership attrs share one quoteSummary fetch)."""
    tk = yf.Ticker(symbol)
    out: dict[str, Any] = {}
    errors: list[str] = []
    for name, getter in getters.items():
        res = call_with_retry(getter, tk, retries=2, timeout_s=15)
        if res.ok:
            out[name] = res.value
        else:
            errors.append(f"{name}: {res.error}")
    if getters and len(errors) == len(getters):
        raise DataUnavailable(errors[0])
    return out, errors


def _complete(bundle: Any) -> Any:
    """Return a bundle with no failed parts; raise PartialData (not cached) when some parts failed."""
    if bundle.errors:
        raise PartialData("; ".join(bundle.errors), bundle)
    return bundle


def _guard(fn: Callable[[str], Any], symbol: str) -> FetchResult:
    try:
        return FetchResult(value=fn(normalize_symbol(symbol)))
    except PartialData as exc:
        return FetchResult(value=exc.value, error=f"partial: {exc}")
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


# ---------------------------------------------------------------- earnings
@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _earnings_cached(symbol: str) -> EarningsRaw:
    got, errors = _parts(symbol, {
        "calendar": lambda t: t.calendar,
        "dates": lambda t: t.get_earnings_dates(limit=EARNINGS_DATES_LIMIT),
        "history": lambda t: t.earnings_history,
    })
    cal = got.get("calendar")
    return _complete(EarningsRaw(calendar=dict(cal) if isinstance(cal, dict) else {}, dates=_frame(got.get("dates")),
                                 history=_frame(got.get("history")), errors=errors, fetched_at=_now()))


def get_earnings_raw(symbol: str) -> FetchResult[EarningsRaw]:
    """Earnings calendar, reported-vs-estimate history (raw)."""
    return _guard(_earnings_cached, symbol)


# ---------------------------------------------------------------- ownership + insiders
@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _ownership_cached(symbol: str) -> OwnershipRaw:
    got, errors = _parts(symbol, {
        "major": lambda t: t.major_holders,
        "institutional": lambda t: t.institutional_holders,
        "mutualfund": lambda t: t.mutualfund_holders,
        "insider_tx": lambda t: t.insider_transactions,
    })
    return _complete(OwnershipRaw(**{k: _frame(got.get(k)) for k in
                                     ("major", "institutional", "mutualfund", "insider_tx")},
                                  errors=errors, fetched_at=_now()))


def get_ownership_raw(symbol: str) -> FetchResult[OwnershipRaw]:
    """Major/institutional/fund holders and insider transactions (raw)."""
    return _guard(_ownership_cached, symbol)


# ---------------------------------------------------------------- news
def _yf_news(symbol: str, count: int) -> list[dict]:
    items = yf.Ticker(symbol).get_news(count=count, tab="news")
    return list(items) if isinstance(items, list) else []


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _news_cached(symbol: str, count: int) -> list[dict]:
    res = call_with_retry(_yf_news, symbol, count, retries=2, timeout_s=15)
    if not res.ok:
        raise DataUnavailable(res.error)
    return res.value or []


def get_news_raw(symbol: str, count: int = NEWS_COUNT) -> FetchResult[list[dict]]:
    """Raw news items ({'id', 'content': {...}}), unsorted; [] when none."""
    try:
        return FetchResult(value=_news_cached(normalize_symbol(symbol), count))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


# ---------------------------------------------------------------- analyst views
@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _analyst_cached(symbol: str) -> AnalystRaw:
    got, errors = _parts(symbol, {
        "recommendations": lambda t: t.recommendations,
        "upgrades": lambda t: t.upgrades_downgrades,
        "targets": lambda t: t.analyst_price_targets,
    })
    tg = got.get("targets")
    return _complete(AnalystRaw(recommendations=_frame(got.get("recommendations")),
                                upgrades=_frame(got.get("upgrades")),
                                targets=dict(tg) if isinstance(tg, dict) else {}, errors=errors, fetched_at=_now()))


def get_analyst_raw(symbol: str) -> FetchResult[AnalystRaw]:
    """Recommendation counts, rating changes and price targets (raw)."""
    return _guard(_analyst_cached, symbol)
