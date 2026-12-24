"""Orchestrates the fundamentals fetches for one ticker and runs the ratio engine.

Shared by the ratios and financials sections; every fetch underneath is st.cache_data'd,
so calling `load_fundamentals` from several sections costs only the (cheap) pure math.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

from core.data import get_info
from core.data_fin import get_close_series, get_dividends, get_financials, get_fx_series, get_peers
from core.models import CompanyProfile, Financials, Ratio
from core.peers import PeerSet, yahoo_metrics
from core.ratio_context import RatioContext, build_context, quote_major
from core.ratios_extra import attach_peers, compute_ratios
from core.statements import row

PEER_LIMIT = 8   # spec: 5–8 auto-selected peers (comps and ratio badges share the set)


@dataclass
class Fundamentals:
    """Statements, ratio context, ratios and peers for one ticker (None/empty = unavailable)."""

    financials: Financials | None
    ctx: RatioContext | None
    ratios: list[Ratio] = field(default_factory=list)
    peers: PeerSet | None = None
    errors: list[str] = field(default_factory=list)
    info: dict = field(default_factory=dict)      # raw Ticker.info (beta, analyst targets, forward P/E)


def subject_cap_usd(profile: CompanyProfile, ctx: RatioContext | None) -> float | None:
    """Market cap in USD when cheaply known (quote or statements in USD), else None."""
    major, _ = quote_major(profile.currency)
    if major == "USD":
        return profile.market_cap
    if ctx is not None and (ctx.fin_ccy or "").upper() == "USD":
        return ctx.mcap
    return None


def _looks_like_bank(fin: Financials) -> bool:
    """Banks and insurers report no current assets. Only used when Yahoo withheld the industry."""
    bal = fin.get("balance")
    return not bal.empty and not row(bal, "current_assets").notna().any()


def load_fundamentals(profile: CompanyProfile) -> Fundamentals:
    """Fetch (cached) and compute everything the ratio dashboard and financials need.

    Partial fetches (some statements or peer lookups failed) are kept: the partial value is used and the
    error is listed in `errors`, so the UI shows what arrived plus a note."""
    errors: list[str] = []
    if profile.basic_only and not profile.financial_currency:
        # Statements in an unknown currency would give ratios that are off by the exchange rate: show none.
        return Fundamentals(None, None, errors=["Yahoo sent only basic data for this ticker just now; "
                                                "statements are asked again in a few minutes"])
    fin_res = get_financials(profile.symbol, profile.financial_currency or profile.currency)
    if fin_res.value is None:
        return Fundamentals(None, None, errors=[f"statements: {fin_res.error}"])
    if fin_res.error:
        errors.append(f"statements: {fin_res.error}")
    fin = fin_res.value
    if fin.is_empty:
        return Fundamentals(fin, None, errors=["Yahoo has no financial statements for this ticker"])
    if profile.basic_only and _looks_like_bank(fin):
        profile.is_financial = True     # industry unknown: later sections must not value it by free cash flow
    info_res = get_info(profile.symbol)
    info = info_res.value or {}
    closes_res = get_close_series(profile.symbol)
    if not closes_res.ok:
        errors.append(f"price history: {closes_res.error}")
    major, _ = quote_major(profile.currency)
    fx_res = get_fx_series(major or "", fin.currency or "")
    if not fx_res.ok:
        errors.append(f"FX {major}->{fin.currency}: {fx_res.error}")
    div_res = get_dividends(profile.symbol)
    if not div_res.ok:
        errors.append(f"dividends: {div_res.error}")
    ctx = build_context(fin, price=profile.price, market_cap=profile.market_cap, quote_ccy=profile.currency,
                        is_financial=profile.is_financial, closes=closes_res.value, fx=fx_res.value)
    now = pd.Timestamp(datetime.now(timezone.utc)).tz_localize(None)
    ratios = compute_ratios(ctx, info, div_res.value if div_res.ok else None, profile.price, now)
    peers = None
    peer_res = get_peers(profile.symbol, profile.name, info.get("industryKey"), info.get("sectorKey"),
                         subject_cap_usd(profile, ctx), limit=PEER_LIMIT)
    if peer_res.value is not None:
        peers = peer_res.value
        attach_peers(ratios, yahoo_metrics(info), peers.peers)
    if peer_res.error:
        errors.append(f"peers: {peer_res.error}")
    return Fundamentals(fin, ctx, ratios, peers, errors, info)
