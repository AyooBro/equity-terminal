"""Peer set and peer-median comparison (pure; no network).

Peers are the largest companies in the subject's Yahoo industry (yf.Industry top_companies,
US-listed). Peer badges compare like with like: the subject's Yahoo `info` value against
the median of the peers' Yahoo `info` values (statements for every peer would cost ~20
extra calls). Only unitless ratios are compared, so peer currencies do not matter.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from core.fmt import is_missing
from core.ratio_context import quote_major

PEER_CANDIDATES = 9          # industry rows to try (some fail / are funds)
MIN_PEERS = 3                # fewer industry peers than this -> top up with sector leaders
MIN_MULTIPLE = 0.1    # Yahoo sometimes reports ~0.0x (BRK-B P/B 0.001, SKHY P/S): treat as missing
MIN_PEER_CAP = 2e9           # drop micro-caps, unless the subject itself is small (see min_peer_cap)
MIN_PEERS_FOR_MEDIAN = 3   # a "median" of 2 is just their mean; too noisy
IN_LINE_TOLERANCE = 0.05     # within ±5% of the median (relative) = "in line"
FINANCIAL_SECTORS = ("Financial Services",)
# Peer multiples above these are implausible as valuation anchors (near-zero earnings, e.g. CRWD P/E 2,124x):
# dropped from peer medians and implied prices, still shown in the comps table.
OUTLIER_CAPS: dict[str, float] = {"pe": 150.0, "fwd_pe": 150.0, "ev_ebitda": 100.0, "ev_sales": 50.0,
                                  "ps": 50.0, "pb": 100.0}


@dataclass
class PeerSet:
    """Chosen peers plus a human-readable description of where they came from."""

    peers: list["PeerSnapshot"]
    source: str


@dataclass
class PeerSnapshot:
    """A peer's identity plus its Yahoo-basis metrics (keys match Ratio.key)."""

    symbol: str
    name: str
    market_cap: float | None
    currency: str | None
    metrics: dict[str, float | None] = field(default_factory=dict)


def _f(info: dict[str, Any], key: str) -> float | None:
    v = info.get(key)
    return None if is_missing(v) else float(v)


def _pos(v: float | None) -> float | None:
    """Multiples are only meaningful when positive (negative P/E = losses)."""
    return v if v is not None and v > 0 else None


def _div(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None or b == 0 else a / b


def _div_yield(info: dict[str, Any]) -> float | None:
    """Dividend yield as a fraction: Yahoo `dividendYield` (percent) / 100, else trailing (fraction)."""
    pct = _f(info, "dividendYield")
    return pct / 100.0 if pct is not None else _f(info, "trailingAnnualDividendYield")


def _multiple(info: dict[str, Any], key: str) -> float | None:
    v = _f(info, key)
    return v if v is not None and v >= MIN_MULTIPLE else None


def yahoo_metrics(info: dict[str, Any]) -> dict[str, float | None]:
    """Unitless ratios from Ticker.info, converted to the app's conventions (fractions, x).

    Gotchas handled: debtToEquity is in PERCENT; dividendYield is in PERCENT (÷100), with the
    fraction `trailingAnnualDividendYield` only as a fallback because for sub-unit quotes it divides a
    GBP/USD dividend by a GBp price (SHEL.L 0.04% instead of ~3.4%); banks report placeholder 0.0 margins.
    """
    financial = str(info.get("sector") or "") in FINANCIAL_SECTORS
    ebitda = _f(info, "ebitda")
    ni = _f(info, "netIncomeToCommon")
    debt, cash = _f(info, "totalDebt"), _f(info, "totalCash")
    gross = _f(info, "grossMargins")
    de = _f(info, "debtToEquity")
    # Yahoo divides a market cap in the quote currency by statements in the reporting currency (TM: USD ÷ JPY,
    # P/S 0.005x), so those multiples are only usable when both are the same currency.
    major, fin = quote_major(info.get("currency"))[0], str(info.get("financialCurrency") or "").upper()
    mixed = bool(major and fin) and major != fin
    return {
        "pe": _pos(_f(info, "trailingPE")),
        "fwd_pe": _pos(_f(info, "forwardPE")),
        "peg": _pos(_f(info, "pegRatio")),
        "ps": None if mixed else _multiple(info, "priceToSalesTrailing12Months"),
        "pb": None if mixed else _multiple(info, "priceToBook"),
        "ev_ebitda": None if financial or mixed else _multiple(info, "enterpriseToEbitda"),
        "ev_sales": None if financial or mixed else _multiple(info, "enterpriseToRevenue"),
        "gross_margin": None if financial or not gross else gross,
        "op_margin": _f(info, "operatingMargins"),
        "net_margin": _f(info, "profitMargins"),
        "roe": _f(info, "returnOnEquity"),
        "roa": _f(info, "returnOnAssets"),
        "rev_growth": _f(info, "revenueGrowth"),
        "eps_growth": _f(info, "earningsGrowth"),
        "current": None if financial else _f(info, "currentRatio"),
        "quick": None if financial else _f(info, "quickRatio"),
        "de": None if de is None or de < 0 else de / 100.0,
        "nd_ebitda": (None if financial or ebitda is None or ebitda <= 0 or debt is None or cash is None
                      else (debt - cash) / ebitda),
        "fcf_conv": _div(_f(info, "freeCashflow"), ni) if ni and ni > 0 else None,
        "div_yield": _div_yield(info),
        "payout": _f(info, "payoutRatio"),
    }


def min_peer_cap(subject_cap_usd: float | None) -> float:
    """Smallest acceptable peer market cap: $2B, or 10% of a smaller subject's cap."""
    if subject_cap_usd is None or subject_cap_usd <= 0:
        return MIN_PEER_CAP
    return min(MIN_PEER_CAP, 0.1 * subject_cap_usd)


def same_company(a_symbol: str, a_name: str | None, b_symbol: str, b_name: str | None) -> bool:
    """True for two listings of one company (SHOP.TO vs SHOP, or identical long names)."""
    base = lambda s: s.upper().split(".")[0].replace("-", "")  # noqa: E731
    if base(a_symbol) == base(b_symbol):
        return True
    return bool(a_name and b_name and a_name.strip().lower() == b_name.strip().lower())


def accept_peer(snap: "PeerSnapshot", subject: str, subject_name: str | None, min_cap: float) -> bool:
    """Peer filter: an operating company, not the subject itself, at least `min_cap` in size."""
    if same_company(snap.symbol, snap.name, subject, subject_name):
        return False
    return snap.market_cap is not None and snap.market_cap >= min_cap


def peer_candidates(top: pd.DataFrame | None, exclude: str, limit: int = PEER_CANDIDATES) -> list[str]:
    """Symbols from yf.Industry/Sector.top_companies (index 'symbol', sorted by market weight), minus self."""
    if top is None or not isinstance(top, pd.DataFrame) or top.empty:
        return []
    df = top
    if "market weight" in df.columns:
        df = df.sort_values("market weight", ascending=False, na_position="last")
    out = []
    for sym in df.index.astype(str):
        s = sym.strip().upper()
        if s and s != exclude.upper() and s not in out:
            out.append(s)
        if len(out) >= limit:
            break
    return out


def snapshot_from_info(symbol: str, info: dict[str, Any]) -> PeerSnapshot | None:
    """PeerSnapshot for an operating company; None for funds / missing quote data."""
    if str(info.get("quoteType") or "").upper() != "EQUITY":
        return None
    name = info.get("longName") or (info.get("shortName") or "").strip() or symbol
    return PeerSnapshot(symbol=symbol, name=str(name), market_cap=_f(info, "marketCap"),
                        currency=info.get("currency"), metrics=yahoo_metrics(info))


def is_outlier(key: str, value: float | None) -> bool:
    """True when a peer multiple exceeds its OUTLIER_CAPS cap (keys without a cap never are)."""
    cap = OUTLIER_CAPS.get(key)
    return cap is not None and not is_missing(value) and float(value) > cap  # type: ignore[arg-type]


def peer_median(peers: list[PeerSnapshot], key: str) -> tuple[float | None, int]:
    """(median, count) of a metric across peers, outliers (OUTLIER_CAPS) left out; None when fewer
    than MIN_PEERS_FOR_MEDIAN values remain."""
    vals = [p.metrics.get(key) for p in peers]
    vals = [float(v) for v in vals if not is_missing(v) and not is_outlier(key, v)]
    if len(vals) < MIN_PEERS_FOR_MEDIAN:
        return None, len(vals)
    return statistics.median(vals), len(vals)


def verdict(value: float | None, median: float | None, higher_is_better: bool | None) -> str | None:
    """'better' / 'worse' / 'in line' vs the peer median; 'above' / 'below' when neutral; None if N/A."""
    if is_missing(value) or is_missing(median):
        return None
    v, m = float(value), float(median)
    if abs(v - m) <= IN_LINE_TOLERANCE * max(abs(m), 1e-12):
        return "in line"
    if higher_is_better is None:
        return "above" if v > m else "below"
    return "better" if (v > m) == higher_is_better else "worse"
