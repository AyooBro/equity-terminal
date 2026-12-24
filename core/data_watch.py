"""Watchlist quotes: one batched yf.download for every saved symbol (cached 5 minutes).

Same conventions as core/data.py: the cached inner function raises DataUnavailable on
transient failures (so they are not cached); the public function returns a FetchResult
and never raises. Parsing lives in core.watchlist.parse_download (pure, unit-tested).

auto_adjust=False on purpose: the "Close" column is the unadjusted (split-adjusted only) close, the same
basis as Yahoo's quote and previous close, so the sidebar's day change matches the header on
ex-dividend days (with dividend-adjusted closes SPY showed +1.03% vs +1.36% on its ex-date).
"""
from __future__ import annotations

import pandas as pd
import streamlit as st
import yfinance as yf

from core.data import PRICE_TTL_S, DataUnavailable, yf_session
from core.fetch import FetchResult, call_with_retry
from core.normalize import normalize_symbol
from core.watchlist import WatchQuote, parse_download

__all__ = ["WatchQuote", "get_watch_quotes"]


def _yf_download(symbols: list[str]) -> pd.DataFrame:
    return yf.download(symbols, period="1mo", interval="1d", group_by="ticker", auto_adjust=False,
                       progress=False, threads=True, session=yf_session())   # shared DNS-cached session


@st.cache_data(ttl=PRICE_TTL_S, show_spinner=False, max_entries=100)
def _quotes_cached(symbols: tuple[str, ...]) -> dict[str, WatchQuote]:
    res = call_with_retry(_yf_download, list(symbols), retries=2, timeout_s=25,
                          is_empty=lambda df: df is None or df.empty)
    if not res.ok:
        raise DataUnavailable(res.error)
    quotes = parse_download(res.value, symbols)
    if not quotes:   # yf.download swallows network errors into all-NaN columns: treat as transient
        raise DataUnavailable("no prices returned")
    return quotes


def get_watch_quotes(symbols: tuple[str, ...]) -> FetchResult[dict[str, WatchQuote]]:
    """{symbol: WatchQuote} for the given symbols; symbols without data are absent from the dict."""
    syms = tuple(sorted({normalize_symbol(s) for s in symbols if normalize_symbol(s)}))
    if not syms:
        return FetchResult(value={})
    try:
        return FetchResult(value=_quotes_cached(syms))
    except DataUnavailable as exc:
        return FetchResult(value={}, error=str(exc))
