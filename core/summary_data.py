"""Compact metrics dict feeding both summary modes (rule-based text and the Claude prompt).

`gather(profile, fund)` reuses the same cached data functions the tear-sheet sections call, so on a
page that has already rendered every fetch is a cache hit. The result is plain JSON (floats rounded
to 4 significant figures, strings, None) and stays small (~2-3 KB). Every sub-part is guarded: a
failure sets that part to None and appends a short entry to `gaps`; `gather` never raises.
"""
from __future__ import annotations

import math
from typing import Any, Callable

import pandas as pd

from core import comps, dcf, risk, valuation
from core.analyst import build_analyst
from core.data import BENCHMARK, get_history, get_risk_free
from core.data_events import get_analyst_raw, get_earnings_raw, get_news_raw, get_ownership_raw
from core.dcf_inputs import build_setup
from core.earnings import build_earnings
from core.fmt import is_missing
from core.fundamentals import Fundamentals
from core.models import CompanyProfile, Ratio
from core.news import parse_news, subject_terms, tally
from core.ownership import build_ownership
from core.peers import yahoo_metrics
from core.ratio_context import quote_major
from core.statements import cagr, row
from core.tech_read import build_readout
from core.technicals import indicator_frame

DESC_MAX_CHARS = 240
EPS_QUARTERS = 8                     # beats/misses tally over the last N reported quarters
GROUP_KEYS = {
    "profitability": ("gross_margin", "op_margin", "net_margin", "roe", "roic"),
    "health": ("current", "quick", "de", "nd_ebitda", "int_cov"),
    "multiples": ("pe", "fwd_pe", "ev_ebitda", "ps", "pb"),
}


def r4(value: Any) -> float | None:
    """Float rounded to 4 significant figures; None for missing / NaN / inf."""
    if is_missing(value):
        return None
    v = float(value)
    return 0.0 if v == 0 else float(f"{v:.4g}")


def _part(gaps: list[str], name: str, fn: Callable[..., Any], *args: Any) -> Any:
    """Run one sub-part; any exception -> None plus a gap entry."""
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 - one bad part must not sink the summary
        gaps.append(f"{name}: {type(exc).__name__}: {str(exc)[:80]}")
        return None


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
    d = {"name": p.name, "symbol": p.symbol, "quote_type": p.quote_type, "sector": p.sector,
         "industry": p.industry, "country": p.country, "currency": p.currency, "price": r4(p.price),
         "is_fund": bool(p.is_fund), "is_financial": bool(p.is_financial), "desc": _short_desc(p.description)}
    if p.is_fund:
        d.update(net_assets=r4(p.net_assets), cap_ccy=major)
    else:
        d.update(mcap=r4(p.market_cap), cap_ccy=major)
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
    if setup.base is None:
        gaps.append(f"dcf: {setup.error or 'not computable'}")
        return None
    res = dcf.run(setup.base)
    if res.error:
        gaps.append(f"dcf: {res.error}")
        return None
    fair = dcf.per_share(res.equity, ctx.mcap, p.price)
    if fair is None:
        gaps.append("dcf: no per-share value (price or market cap missing)")
        return None
    if fair <= 0:   # negative equity: a fair value / range would only mislead
        return {"note": "negative equity value: default DCF not meaningful", "wacc": r4(setup.base.wacc)}
    rng = valuation.dcf_range(setup.base, ctx.mcap, p.price, dcf.max_terminal_growth(setup.rf))
    d = {"fair": r4(fair), "upside": r4(dcf.upside(fair, p.price)), "verdict": dcf.verdict(fair, p.price),
         "low": r4(rng[0]) if rng and rng[0] is not None and rng[0] > 0 else None,
         "high": r4(rng[2]) if rng and rng[2] is not None and rng[2] > 0 else None,
         "tv_share": r4(res.tv_share), "wacc": r4(setup.base.wacc)}
    return {k: v for k, v in d.items() if v is not None}


def _comps(p: CompanyProfile, fund: Fundamentals) -> dict[str, Any] | None:
    peers = fund.peers.peers if fund.peers else []
    if not peers:
        return None
    subject = valuation.subject_metrics(fund.ctx, fund.info or {}, p.price, p.is_financial)
    mids = {i.key: r4(i.mid) for i in comps.implied_all(subject, peers) if i.ok and i.mid and i.mid > 0}
    return {"n_peers": len(peers), "implied": mids} if mids else None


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
         "readout": ro.summary, "ret_1y": None if rep.short_history else r4(rep.ann_return.value),
         "cagr_3y": None if short3 else r4(risk.cagr(w3)), "vol_1y": r4(rep.volatility.value),
         "max_dd_1y": r4(rep.drawdown.max_dd), "beta_1y": r4(rep.beta.beta), "sessions": ro.sessions}
    return {k: v for k, v in d.items() if v is not None}


def _earnings(p: CompanyProfile) -> dict[str, Any] | None:
    er = get_earnings_raw(p.symbol)
    if er.value is None:
        raise ValueError(er.error or "no earnings data")
    ed = build_earnings(er.value, tz=p.exchange_tz, currency=p.financial_currency or quote_major(p.currency)[0])
    last = ed.history[-EPS_QUARTERS:]
    d = {"next": ed.next.date.isoformat() if ed.next and ed.next.date else None,
         "days_until": ed.next.days_until if ed.next else None,
         "beats": sum(q.result == "beat" for q in last), "misses": sum(q.result == "miss" for q in last),
         "in_line": sum(q.result == "in line" for q in last), "quarters": len(last)}
    return {k: v for k, v in d.items() if v is not None}


def _analyst(p: CompanyProfile, fund: Fundamentals | None) -> dict[str, Any] | None:
    res = get_analyst_raw(p.symbol)
    view = build_analyst(res.value, p.price, p.currency, (fund.info if fund else None) or None)
    if not view.has_coverage:
        return None
    cur = view.current
    d = {"label": view.label, "score": r4(view.score), "n": view.n_ratings,
         "buy_share": r4(cur.buy_share) if cur else None,
         "target_mean": r4(view.targets.get("mean")), "target_upside": r4(view.upside.get("mean"))}
    return {k: v for k, v in d.items() if v is not None} or None


def _news(p: CompanyProfile) -> dict[str, Any] | None:
    res = get_news_raw(p.symbol)
    if not res.ok:
        raise ValueError(res.error or "no news")
    subject = subject_terms(p.symbol, p.name) if p.quote_type == "EQUITY" else None
    items = parse_news(res.value, subject, (p.symbol,))
    about = [i for i in items if i.relevant] or items
    t = tally(about)
    return t if t["total"] else None


def _insiders(p: CompanyProfile) -> dict[str, Any] | None:
    orr = get_ownership_raw(p.symbol)
    if orr.value is None:
        raise ValueError(orr.error or "no ownership data")
    od = build_ownership(orr.value, symbol=p.symbol, currency=p.currency)
    s = od.summary_6m
    if s is None or (s.buy_count == 0 and s.sell_count == 0):
        return None
    d = {"buys": s.buy_count, "sells": s.sell_count, "net_shares": r4(s.net_shares)}
    if od.value_reliable and (s.buy_value or s.sell_value):
        d.update(net_value=r4(s.net_value), value_ccy=od.value_currency)
    return d


def _events(p: CompanyProfile, fund: Fundamentals | None, gaps: list[str]) -> dict[str, Any]:
    d = {"earnings": _part(gaps, "earnings", _earnings, p),
         "analyst": _part(gaps, "analyst", _analyst, p, fund),
         "news": _part(gaps, "news", _news, p),
         "insiders_6m": _part(gaps, "insiders", _insiders, p)}
    return {k: v for k, v in d.items() if v is not None}


# ------------------------------------------------------------------ public
def gather(profile: CompanyProfile, fund: Fundamentals | None) -> dict[str, Any]:
    """One compact JSON-serializable metrics dict for the summary (never raises)."""
    gaps: list[str] = []
    out: dict[str, Any] = {"snapshot": _part(gaps, "snapshot", _snapshot, profile)}
    try:
        if profile.is_fund:
            out["technicals"] = _part(gaps, "technicals", _technicals, profile)
            out["events"] = {"news": _part(gaps, "news", _news, profile)}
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
            out["events"] = _part(gaps, "events", _events, profile, fund, gaps)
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
