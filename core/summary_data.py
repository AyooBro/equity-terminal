"""Compact metrics dict feeding both summary modes (rule-based text and the Claude prompt).

`gather(profile, fund)` reuses the same cached data functions the tear-sheet sections call, so on a
page that has already rendered every fetch is a cache hit. The result is plain JSON (ratios and sizes
rounded to 4 significant figures by `r4`; prices, targets and fair values to 6 by `px`, so they print exactly
as the cards do; strings, None) and stays small (~2-3 KB). The 1-year return is the price chart's calendar
1Y return and the DCF uses the Valuation section's default drivers on its input grid, so numbers match. Every sub-part is guarded: a
failure sets that part to None and appends a short entry to `gaps`; `gather` never raises.
"""
from __future__ import annotations

import math
from typing import Any

import pandas as pd

from core import comps, dcf, risk, valuation
from core.data import BENCHMARK, get_history, get_risk_free
from core.dcf_inputs import build_setup
from core.fundamentals import Fundamentals
from core.models import CompanyProfile, Ratio
from core.normalize import NON_COMPANY_TYPES, quote_type_label
from core.peers import yahoo_metrics
from core.prices import calendar_return
from core.ratio_context import quote_major
from core.statements import cagr, row
from core.tech_read import build_readout
from core.summary_events import _part, events_part, news_part, px, r4
from core.technicals import indicator_frame

__all__ = ["gather", "px", "r4"]

DESC_MAX_CHARS = 240
GROUP_KEYS = {
    "profitability": ("gross_margin", "op_margin", "net_margin", "roe", "roic"),
    "health": ("current", "quick", "de", "nd_ebitda", "int_cov"),
    "multiples": ("pe", "fwd_pe", "ev_ebitda", "ps", "pb"),
}


def _short_desc(text: str | None) -> str | None:
    """First one or two sentences, capped at DESC_MAX_CHARS."""
    if not text:
        return None
    parts = [p.strip() for p in str(text).replace("\n", " ").split(". ") if p.strip()]
    out = ""
    for p in parts[:2]:
        cand = (out + " " + p).strip()
        if out and len(cand) > DESC_MAX_CHARS:
            break
        out = cand if cand.endswith(".") else cand + "."
        if len(out) > DESC_MAX_CHARS * 0.6:
            break
    if len(out) > DESC_MAX_CHARS:
        out = out[:DESC_MAX_CHARS - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return out or None


def _ratio_entry(r: Ratio | None) -> dict[str, Any] | None:
    """{'v': value, 'peer': median, 'vs': verdict, 'note': why N/A}; drops empty fields."""
    if r is None:
        return None
    d = {"v": r4(r.value), "peer": r4(r.peer_median), "vs": r.verdict}
    if r.value is None and r.note:
        d["note"] = str(r.note)[:60]
    d = {k: v for k, v in d.items() if v is not None}
    return d or None


# ------------------------------------------------------------------ parts
def _snapshot(p: CompanyProfile) -> dict[str, Any]:
    major = quote_major(p.currency)[0]
    d = {"name": p.name, "symbol": p.symbol, "quote_type": p.quote_type, "kind": quote_type_label(p.quote_type),
         "non_company": p.quote_type in NON_COMPANY_TYPES, "sector": p.sector,
         "industry": p.industry, "country": p.country, "currency": p.currency, "price": px(p.price),
         "is_fund": bool(p.is_fund), "is_financial": bool(p.is_financial), "desc": _short_desc(p.description)}
    if p.is_fund and p.net_assets is not None:
        d.update(net_assets=px(p.net_assets), cap_ccy=major)
    else:   # companies, and crypto / funds without AUM: market cap when Yahoo has one
        d.update(mcap=px(p.market_cap), cap_ccy=major)
    return d


def _growth(fund: Fundamentals) -> dict[str, Any]:
    by = {r.key: r for r in fund.ratios}
    ctx = fund.ctx
    y = yahoo_metrics(fund.info or {})
    rev, eps = by.get("rev_growth"), by.get("eps_growth")
    d: dict[str, Any] = {
        "basis": rev.basis if rev else None,
        "rev_fy": r4(rev.value) if rev else None,
        "eps_fy": r4(eps.value) if eps else None,
        "rev_cagr3": r4(cagr(ctx.revenue_annual, 3)) if ctx is not None else None,
        "eps_cagr3": r4(cagr(row(ctx.inc, "eps_diluted"), 3)) if ctx is not None else None,
        "rev_mrq": r4(y.get("rev_growth")),
        "eps_mrq": r4(y.get("eps_growth")),
        "rev_mrq_peer": r4(rev.peer_median) if rev else None,
        "rev_mrq_vs": rev.verdict if rev else None,
    }
    return {k: v for k, v in d.items() if v is not None}


def _group(fund: Fundamentals, keys: tuple[str, ...]) -> dict[str, Any]:
    by = {r.key: r for r in fund.ratios}
    return {k: e for k in keys if (e := _ratio_entry(by.get(k))) is not None}


def _dcf(p: CompanyProfile, fund: Fundamentals, gaps: list[str]) -> dict[str, Any] | None:
    if p.is_financial:
        return None                                   # FCFF DCF not meaningful for banks/insurers
    ctx = fund.ctx
    auto = fund.peers.peers if fund.peers else []
    em, em_src = valuation.exit_multiple(auto, fund.ratios)
    setup = build_setup(ctx, fund.info or {}, get_risk_free().value, em, em_src)
    a = valuation.default_assumptions(setup)     # Base preset on the widgets' 0.1% grid = the Valuation card
    if a is None:
        gaps.append(f"dcf: {setup.error or 'not computable'}")
        return None
    res = dcf.run(a)
    if res.error:
        gaps.append(f"dcf: {res.error}")
        return None
    fair = dcf.per_share(res.equity, ctx.mcap, p.price)
    if fair is None:
        gaps.append("dcf: no per-share value (price or market cap missing)")
        return None
    # negative equity or terminal cash flow: a fair value / range would only mislead; keep why (EV < 0, claims > EV)
    if not res.meaningful:
        note = {"note": "negative equity value: default DCF not meaningful", "wacc": r4(a.wacc),
                "ev_negative": bool(res.ev is not None and res.ev <= 0), "net_cash": bool(a.net_debt < 0)}
        if fair > 0:
            note.update(note="negative long-run cash flow: default DCF not meaningful", equity_positive=True)
        return note
    rng = valuation.dcf_range(a, ctx.mcap, p.price, dcf.max_terminal_growth(setup.rf))
    d = {"fair": px(fair), "upside": r4(dcf.upside(fair, p.price)), "verdict": dcf.verdict(fair, p.price),
         "low": px(rng[0]) if rng and rng[0] is not None and rng[0] > 0 else None,
         "high": px(rng[2]) if rng and rng[2] is not None and rng[2] > 0 else None,
         "tv_share": r4(res.tv_share), "wacc": r4(a.wacc)}
    return {k: v for k, v in d.items() if v is not None}


def _comps(p: CompanyProfile, fund: Fundamentals) -> dict[str, Any] | None:
    peers = fund.peers.peers if fund.peers else []
    if not peers:
        return None
    subject = valuation.subject_metrics(fund.ctx, fund.info or {}, p.price, p.is_financial)
    done = [i for i in comps.implied_all(subject, peers) if i.ok and i.mid is not None]
    d = {"n_peers": len(peers), "implied": {i.key: px(i.mid) for i in done if i.mid > 0}}
    if nonpos := [i.key for i in done if i.mid <= 0]:
        d["implied_not_positive"] = nonpos       # debt exceeds the implied enterprise value: say so, don't hide it
    return d if done else None


def _valuation(p: CompanyProfile, fund: Fundamentals, gaps: list[str]) -> dict[str, Any]:
    d: dict[str, Any] = {"multiples": _group(fund, GROUP_KEYS["multiples"])}
    d["dcf"] = _part(gaps, "dcf", _dcf, p, fund, gaps)
    d["comps"] = _part(gaps, "comps", _comps, p, fund)
    return {k: v for k, v in d.items() if v}


def _daily(sym: str) -> pd.DataFrame:
    res = get_history(sym, "max", "1d")
    if not res.ok or res.value is None or res.value.df.empty:
        raise ValueError(res.error or "no daily history")
    return res.value.df


def _technicals(p: CompanyProfile) -> dict[str, Any]:
    df = _daily(p.symbol)
    close = df["close"].dropna()
    ind = indicator_frame(df)
    ro = build_readout(df, ind)
    v = ro.values
    m, s = v.get("macd"), v.get("macd_signal")
    bench = None
    if p.symbol != BENCHMARK:
        b = get_history(BENCHMARK, "max", "1d")
        bench = b.value.df["close"] if b.ok and b.value is not None else None
    rep = risk.compute_risk(close, bench, "1Y", get_risk_free().value)
    w3, short3 = risk.window_close(close, risk.RISK_WINDOWS["3Y"])
    d = {"vs_sma50": r4(v.get("vs_sma50")), "vs_sma200": r4(v.get("vs_sma200")), "rsi": r4(v.get("rsi")),
         "macd": None if m is None or s is None or ro.sessions < 35 else ("bullish" if m >= s else "bearish"),
         "readout": ro.summary, "ret_1y": r4(calendar_return(df["close"])),   # = price chart's 1Y caption
         "cagr_3y": None if short3 else r4(risk.cagr(w3)), "vol_1y": r4(rep.volatility.value),
         "max_dd_1y": r4(rep.drawdown.max_dd), "beta_1y": r4(rep.beta.beta), "sessions": ro.sessions,
         "beta_short": bool((rep.beta.note or "").startswith("short history")) or None}
    return {k: v for k, v in d.items() if v is not None}


# ------------------------------------------------------------------ public
def gather(profile: CompanyProfile, fund: Fundamentals | None) -> dict[str, Any]:
    """One compact JSON-serializable metrics dict for the summary (never raises)."""
    gaps: list[str] = []
    out: dict[str, Any] = {"snapshot": _part(gaps, "snapshot", _snapshot, profile)}
    try:
        if profile.is_fund:
            out["technicals"] = _part(gaps, "technicals", _technicals, profile)
            out["events"] = {"news": _part(gaps, "news", news_part, profile)}
        else:
            has_fund = fund is not None and fund.ctx is not None
            if not has_fund:
                why = "; ".join(fund.errors) if fund is not None and fund.errors else "no statement data"
                gaps.append(f"fundamentals: {why[:120]}")
            for name, fn in (("growth", _growth),
                             ("profitability", lambda f: _group(f, GROUP_KEYS["profitability"])),
                             ("health", lambda f: _group(f, GROUP_KEYS["health"]))):
                out[name] = _part(gaps, name, fn, fund) if has_fund else None
            out["valuation"] = _part(gaps, "valuation", _valuation, profile, fund, gaps) if has_fund else None
            out["technicals"] = _part(gaps, "technicals", _technicals, profile)
            out["events"] = _part(gaps, "events", events_part, profile, fund, gaps)
    except Exception as exc:  # noqa: BLE001 - belt and braces: gather must never raise
        gaps.append(f"gather: {type(exc).__name__}")
    out["gaps"] = gaps
    return _clean(out)


def _clean(obj: Any) -> Any:
    """Recursively replace NaN/inf with None so json.dumps never fails."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    return str(obj)
