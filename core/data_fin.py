"""yfinance access for fundamentals: statements, dividends, unadjusted closes, FX, peers.

Same contract as core/data.py: public functions return FetchResult and never raise;
transient failures raise DataUnavailable inside the cached function (not cached),
while "no data" (empty frames, e.g. ETFs) comes back as EmptyAnswer and is kept for minutes only, because
yfinance also returns empty frames when a request failed. When only SOME parts fail
after retries, PartialData carries the partial value out of the cached function: the wrapper
returns it with error "partial: ..." and the next rerun retries (not cached for an hour).
Statements and peer-candidate infos are fetched in parallel; an earlier "parallel is slower" finding
was the per-thread DNS stall that core.data's shared curl session now removes.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pandas as pd
import streamlit as st
import yfinance as yf

from core.data import FUNDAMENTALS_TTL_S, DataUnavailable, PartialData, _info_cached, _now, get_info
from core.fetch import BriefCache, FetchResult, call_with_retry
from core.info_fallback import FALLBACK_SOURCE_KEY
from core.models import STATEMENT_KINDS, Financials
from core.normalize import clean_symbol, is_info_valid, normalize_symbol
from core.peers import (MIN_PEERS, PEER_CANDIDATES, PeerSet, PeerSnapshot, accept_peer, min_peer_cap,
                        peer_candidates, same_company, snapshot_from_info)
from core.statements import clean_statement

_GETTERS = {"income": "get_income_stmt", "balance": "get_balance_sheet", "cashflow": "get_cashflow"}
_BRIEF = BriefCache()       # empty answers


class EmptyAnswer(PartialData):
    """Nothing (or no yearly statement) came back without an error: maybe true, maybe a hidden failure."""


# ---------------------------------------------------------------- statements
def _yf_statement(symbol: str, kind: str, freq: str) -> pd.DataFrame:
    getter = getattr(yf.Ticker(symbol), _GETTERS[kind])
    out = getter(pretty=True, freq=freq)
    return out if isinstance(out, pd.DataFrame) else pd.DataFrame()


# 3 kinds x yearly/quarterly + the 2 trailing frames (the balance sheet has no TTM)
_STMT_JOBS = [(k, f) for k in STATEMENT_KINDS for f in ("yearly", "quarterly")] + [
    ("income", "trailing"), ("cashflow", "trailing")]


def _fetch_statement(job: tuple[str, str], symbol: str) -> FetchResult[pd.DataFrame]:
    return call_with_retry(_yf_statement, symbol, job[0], job[1], retries=2, timeout_s=15)


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False, max_entries=150)
def _financials_cached(symbol: str, currency: str | None) -> Financials:
    """All statements; DataUnavailable if every fetched frame is empty after errors, PartialData if some failed."""
    fin = Financials(symbol=symbol, currency=currency, fetched_at=_now())
    with ThreadPoolExecutor(max_workers=len(_STMT_JOBS), thread_name_prefix="stmt") as pool:
        results = list(pool.map(lambda job: _fetch_statement(job, symbol), _STMT_JOBS))
    failed: list[str] = []
    for (kind, freq), res in zip(_STMT_JOBS, results, strict=True):
        if not res.ok:
            failed.append(f"{kind} {freq}: {res.error}")
        frame = clean_statement(res.value if res.ok else None)
        target = fin.ttm if freq == "trailing" else fin.annual if freq == "yearly" else fin.quarterly
        target[kind] = frame
    if failed and fin.is_empty:
        raise DataUnavailable(f"statements unavailable ({failed[0]})")
    if failed:
        raise PartialData(f"{len(failed)} of {len(_STMT_JOBS)} statements failed ({failed[0]})", fin)
    if any(fin.annual[k].empty for k in STATEMENT_KINDS):
        raise EmptyAnswer("a yearly statement is empty", fin)
    return fin


def get_financials(symbol: str, currency: str | None) -> FetchResult[Financials]:
    """Annual, quarterly and TTM statements. `currency` = the filer's financialCurrency.

    Some statements failed -> value = the partial Financials (failed frames empty), error = "partial: ..."."""
    sym = normalize_symbol(symbol)
    if (kept := _BRIEF.get(("statements", sym, currency))) is not None:
        return FetchResult(value=kept)
    try:
        return FetchResult(value=_financials_cached(sym, currency))
    except EmptyAnswer as exc:
        _BRIEF.put(("statements", sym, currency), exc.value)
        return FetchResult(value=exc.value)
    except PartialData as exc:
        return FetchResult(value=exc.value, error=f"partial: {exc}")
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


# ---------------------------------------------------------------- dividends
def _yf_dividends(symbol: str) -> pd.Series:
    s = yf.Ticker(symbol).dividends
    return s if isinstance(s, pd.Series) else pd.Series(dtype=float)


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False, max_entries=300)
def _dividends_cached(symbol: str) -> pd.Series:
    res = call_with_retry(_yf_dividends, symbol, retries=2, timeout_s=15)
    if not res.ok:
        raise DataUnavailable(res.error)
    s = res.value
    if s is None or len(s) == 0:
        raise EmptyAnswer("no dividends", pd.Series(dtype=float))
    return pd.to_numeric(s, errors="coerce").astype(float).dropna().sort_index()


def get_dividends(symbol: str) -> FetchResult[pd.Series]:
    """Split-adjusted cash dividends per share (quote currency), tz-aware index; empty if none."""
    sym = normalize_symbol(symbol)
    if (kept := _BRIEF.get(("dividends", sym))) is not None:
        return FetchResult(value=kept)
    try:
        return FetchResult(value=_dividends_cached(sym))
    except EmptyAnswer as exc:
        _BRIEF.put(("dividends", sym), exc.value)
        return FetchResult(value=exc.value)
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


# ---------------------------------------------------------------- closes (split-adjusted only)
def _yf_close_unadjusted(symbol: str) -> pd.DataFrame:
    return yf.Ticker(symbol).history(period="10y", interval="1d", auto_adjust=False)


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False, max_entries=200)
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
    if not isinstance(top, pd.DataFrame) or top.empty:    # yfinance hides a failed request as None
        raise DataUnavailable(f"no company list for {key}")
    return top


def _yf_group_name(kind: str, key: str) -> str:
    obj = yf.Industry(key) if kind == "industry" else yf.Sector(key)
    return str(obj.name or key)


def _collect(kind: str, key: str, symbol: str, name: str | None, min_cap: float, limit: int,
             chosen: list[PeerSnapshot], failed: list[str]) -> bool:
    """Append acceptable peers from one Yahoo industry/sector list; False if the list failed.

    Candidate infos are warmed concurrently, then accepted in list order (same peers as a sequential walk).
    Candidates whose info failed before the limit was reached are appended to `failed`."""
    res = call_with_retry(_yf_top_companies, kind, key, retries=2, timeout_s=15)
    if not res.ok:
        failed.append(f"{kind} list: {res.error}")
        return False
    cands = [s for s in peer_candidates(res.value, exclude=symbol, limit=PEER_CANDIDATES + len(chosen))
             if not any(p.symbol == s for p in chosen)]
    with ThreadPoolExecutor(max_workers=max(1, len(cands)), thread_name_prefix="peerinfo") as pool:
        infos = dict(zip(cands, pool.map(get_info, cands), strict=True))   # get_info never raises
    for sym in cands:
        if len(chosen) >= limit:
            break
        info_res = infos[sym]
        if not info_res.ok:
            failed.append(f"{sym}: {info_res.error}")
            continue
        info: dict[str, Any] = info_res.value or {}
        if info.get(FALLBACK_SOURCE_KEY):       # basics only: no multiples to compare, ask again later
            failed.append(f"{sym}: full profile not available")
            continue
        snap = snapshot_from_info(sym, info) if is_info_valid(info) else None
        if snap is not None and accept_peer(snap, symbol, name, min_cap) and not any(
                same_company(snap.symbol, snap.name, c.symbol, c.name) for c in chosen):   # GOOGL and GOOG: one peer
            chosen.append(snap)
    return True


@st.cache_data(ttl=FUNDAMENTALS_TTL_S, show_spinner=False, max_entries=200)
def _peers_cached(symbol: str, name: str | None, industry_key: str | None, sector_key: str | None,
                  min_cap: float, limit: int) -> PeerSet:
    chosen: list[PeerSnapshot] = []
    failed: list[str] = []
    ok_any, parts = False, []
    if industry_key:
        ok_any |= _collect("industry", industry_key, symbol, name, min_cap, limit, chosen, failed)
        if chosen:
            label = call_with_retry(_yf_group_name, "industry", industry_key, retries=1).value
            parts.append(f"largest US-listed companies in Yahoo industry '{label or industry_key}'")
    if len(chosen) < MIN_PEERS and sector_key:
        before = len(chosen)
        ok_any |= _collect("sector", sector_key, symbol, name, min_cap, limit, chosen, failed)
        if len(chosen) > before:
            label = call_with_retry(_yf_group_name, "sector", sector_key, retries=1).value
            parts.append(f"{'topped up with ' if parts else ''}sector leaders in '{label or sector_key}'")
    if not ok_any:
        raise DataUnavailable("peer lists unavailable")
    peers = PeerSet(peers=chosen, source="; ".join(parts) or "no peers found")
    if failed:   # a smaller / sector-only set is not cached for an hour: the next rerun retries
        raise PartialData(f"{len(failed)} peer lookup(s) failed ({failed[0]})", peers)
    return peers


def get_peers(symbol: str, name: str | None, industry_key: str | None, sector_key: str | None,
              subject_cap_usd: float | None = None, limit: int = 6) -> FetchResult[PeerSet]:
    """Peer companies for badges/comps: same Yahoo industry, else sector leaders; >= min_peer_cap.

    Some lookups failed -> value = the peers found so far, error = "partial: ..." (not cached)."""
    if not industry_key and not sector_key:
        return FetchResult(value=PeerSet(peers=[], source="no industry classification"))
    cap = float(f"{min_peer_cap(subject_cap_usd):.1g}")   # rounded so the cache key is stable
    try:
        return FetchResult(value=_peers_cached(normalize_symbol(symbol), name, industry_key, sector_key, cap, limit))
    except PartialData as exc:
        return FetchResult(value=exc.value, error=f"partial: {exc}")
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))


def get_peer_snapshot(symbol: str) -> FetchResult[PeerSnapshot]:
    """PeerSnapshot for a manually added peer; value None (no error) when it is not an operating company."""
    sym = clean_symbol(symbol)
    if not sym:
        return FetchResult(value=None, error="not a ticker")
    try:
        info = _info_cached(sym)
    except DataUnavailable as exc:
        return FetchResult(value=None, error=str(exc))
    if not is_info_valid(info):
        return FetchResult(value=None, error="not_found")
    if info.get(FALLBACK_SOURCE_KEY):
        return FetchResult(value=None, error="full profile not available right now")
    return FetchResult(value=snapshot_from_info(sym, info))
