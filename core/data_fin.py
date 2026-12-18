"""yfinance access for fundamentals: statements, dividends, unadjusted closes, FX, peers.

Same contract as core/data.py: public functions return FetchResult and never raise;
transient failures raise DataUnavailable inside the cached function (not cached),
while "no data" (empty frames, e.g. ETFs) is a normal cached value.
Calls are made sequentially: the explorer found parallel yfinance calls slower.
"""
from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st
import yfinance as yf

from core.data import FUNDAMENTALS_TTL_S, DataUnavailable, _info_cached, _now
from core.fetch import FetchResult, call_with_retry
from core.models import STATEMENT_KINDS, Financials
from core.normalize import is_info_valid, normalize_symbol
from core.peers import (MIN_PEERS, PEER_CANDIDATES, PeerSet, PeerSnapshot, accept_peer, min_peer_cap,
                        peer_candidates, snapshot_from_info)
from core.statements import clean_statement

_GETTERS = {"income": "get_income_stmt", "balance": "get_balance_sheet", "cashflow": "get_cashflow"}


# ---------------------------------------------------------------- statements
def _yf_statement(symbol: str, kind: str, freq: str) -> pd.DataFrame:
    getter = getattr(yf.Ticker(symbol), _GETTERS[kind])
    out = getter(pretty=True, freq=freq)
    return out if isinstance(out, pd.DataFrame) else pd.DataFrame()


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _financials_cached(symbol: str, currency: str | None) -> Financials:
    fin = Financials(symbol=symbol, currency=currency, fetched_at=_now())
    errors = 0
    for kind in STATEMENT_KINDS:
        for freq, target in (("yearly", fin.annual), ("quarterly", fin.quarterly)):
            res = call_with_retry(_yf_statement, symbol, kind, freq, retries=2, timeout_s=15)
            errors += 0 if res.ok else 1
            target[kind] = clean_statement(res.value if res.ok else None)
    for kind in ("income", "cashflow"):   # balance sheet has no trailing frame
        res = call_with_retry(_yf_statement, symbol, kind, "trailing", retries=2, timeout_s=15)
        fin.ttm[kind] = clean_statement(res.value if res.ok else None)
    if errors and fin.is_empty:
        raise DataUnavailable("statements unavailable")
    return fin


def get_financials(symbol: str, currency: str | None) -> FetchResult[Financials]:
    """Annual, quarterly and TTM statements. `currency` = the filer's financialCurrency."""
    try:
        return FetchResult(value=_financials_cached(normalize_symbol(symbol), currency))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


# ---------------------------------------------------------------- dividends
def _yf_dividends(symbol: str) -> pd.Series:
    s = yf.Ticker(symbol).dividends
    return s if isinstance(s, pd.Series) else pd.Series(dtype=float)


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _dividends_cached(symbol: str) -> pd.Series:
    res = call_with_retry(_yf_dividends, symbol, retries=2, timeout_s=15)
    if not res.ok:
        raise DataUnavailable(res.error)
    s = res.value
    if s is None or len(s) == 0:
        return pd.Series(dtype=float)
    return pd.to_numeric(s, errors="coerce").astype(float).dropna().sort_index()


def get_dividends(symbol: str) -> FetchResult[pd.Series]:
    """Split-adjusted cash dividends per share (quote currency), tz-aware index; empty if none."""
    try:
        return FetchResult(value=_dividends_cached(normalize_symbol(symbol)))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


# ---------------------------------------------------------------- closes (split-adjusted only)
def _yf_close_unadjusted(symbol: str) -> pd.DataFrame:
    return yf.Ticker(symbol).history(period="10y", interval="1d", auto_adjust=False)


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _close_cached(symbol: str) -> pd.Series:
    res = call_with_retry(_yf_close_unadjusted, symbol, retries=2,
                          is_empty=lambda df: df is None or df.empty)
    if not res.ok:
        raise DataUnavailable(res.error)
    df = res.value
    if "Close" not in df.columns:
        return pd.Series(dtype=float)
    s = pd.to_numeric(df["Close"], errors="coerce").astype(float).dropna()
    idx = pd.DatetimeIndex(s.index)
    s.index = idx.tz_localize(None) if idx.tz is not None else idx   # exchange-local dates
    return s.sort_index()


def get_close_series(symbol: str) -> FetchResult[pd.Series]:
    """Daily closes adjusted for splits but NOT dividends (pairs with as-reported EPS), 10 years."""
    try:
        return FetchResult(value=_close_cached(normalize_symbol(symbol)))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


def get_fx_series(from_ccy: str, to_ccy: str) -> FetchResult[pd.Series]:
    """Daily `to_ccy` per 1 `from_ccy` (Yahoo pair FROMTO=X); identity pairs are not fetched."""
    a, b = (from_ccy or "").upper(), (to_ccy or "").upper()
    if not a or not b:
        return FetchResult(value=None, error="currency unknown")
    if a == b:
        return FetchResult(value=pd.Series(dtype=float))
    return get_close_series(f"{a}{b}=X")


# ---------------------------------------------------------------- peers
def _yf_top_companies(kind: str, key: str) -> pd.DataFrame:
    obj = yf.Industry(key) if kind == "industry" else yf.Sector(key)
    top = obj.top_companies
    return top if isinstance(top, pd.DataFrame) else pd.DataFrame()


def _yf_group_name(kind: str, key: str) -> str:
    obj = yf.Industry(key) if kind == "industry" else yf.Sector(key)
    return str(obj.name or key)


def _collect(kind: str, key: str, symbol: str, name: str | None, min_cap: float, limit: int,
             chosen: list[PeerSnapshot]) -> bool:
    """Append acceptable peers from one Yahoo industry/sector list; False if the list failed."""
    res = call_with_retry(_yf_top_companies, kind, key, retries=2, timeout_s=15)
    if not res.ok:
        return False
    for sym in peer_candidates(res.value, exclude=symbol, limit=PEER_CANDIDATES + len(chosen)):
        if len(chosen) >= limit or any(p.symbol == sym for p in chosen):
            continue
        try:
            info: dict[str, Any] = _info_cached(sym)
        except DataUnavailable:
            continue
        snap = snapshot_from_info(sym, info) if is_info_valid(info) else None
        if snap is not None and accept_peer(snap, symbol, name, min_cap):
            chosen.append(snap)
    return True


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False)
def _peers_cached(symbol: str, name: str | None, industry_key: str | None, sector_key: str | None,
                  min_cap: float, limit: int) -> PeerSet:
    chosen: list[PeerSnapshot] = []
    ok_any, parts = False, []
    if industry_key:
        ok_any |= _collect("industry", industry_key, symbol, name, min_cap, limit, chosen)
        if chosen:
            label = call_with_retry(_yf_group_name, "industry", industry_key, retries=1).value
            parts.append(f"largest US-listed companies in Yahoo industry '{label or industry_key}'")
    if len(chosen) < MIN_PEERS and sector_key:
        before = len(chosen)
        ok_any |= _collect("sector", sector_key, symbol, name, min_cap, limit, chosen)
        if len(chosen) > before:
            label = call_with_retry(_yf_group_name, "sector", sector_key, retries=1).value
            parts.append(f"{'topped up with ' if parts else ''}sector leaders in '{label or sector_key}'")
    if not ok_any:
        raise DataUnavailable("peer lists unavailable")
    return PeerSet(peers=chosen, source="; ".join(parts) or "no peers found")


def get_peers(symbol: str, name: str | None, industry_key: str | None, sector_key: str | None,
              subject_cap_usd: float | None = None, limit: int = 6) -> FetchResult[PeerSet]:
    """Peer companies for badges/comps: same Yahoo industry, else sector leaders; >= min_peer_cap."""
    if not industry_key and not sector_key:
        return FetchResult(value=PeerSet(peers=[], source="no industry classification"))
    cap = float(f"{min_peer_cap(subject_cap_usd):.1g}")   # rounded so the cache key is stable
    try:
        return FetchResult(value=_peers_cached(normalize_symbol(symbol), name, industry_key, sector_key, cap, limit))
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


def get_peer_snapshot(symbol: str) -> FetchResult[PeerSnapshot]:
    """PeerSnapshot for a manually added peer; value None (no error) when it is not an operating company."""
    sym = normalize_symbol(symbol)
    if not sym:
        return FetchResult(value=None, error="empty symbol")
    try:
        info = _info_cached(sym)
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))
    if not is_info_valid(info):
        return FetchResult(value=None, error="not_found")
    return FetchResult(value=snapshot_from_info(sym, info))
