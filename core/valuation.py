"""Glue between Fundamentals and the valuation models (pure; no network, no UI)."""
from __future__ import annotations

from dataclasses import replace

from core import dcf
from core.comps import SubjectMetrics
from core.fmt import is_missing
from core.models import Ratio
from core.peers import PeerSnapshot, peer_median, yahoo_metrics
from core.ratio_context import RatioContext, quote_major
from core.ratios import ebitda_ttm

EXIT_MULTIPLE_CLAMP = (4.0, 30.0)   # EV/EBITDA used for the terminal-value cross-check
RANGE_WACC_STEP = 0.01
RANGE_TG_STEP = 0.005


def subject_metrics(ctx: RatioContext, info: dict, price: float | None, is_financial: bool) -> SubjectMetrics:
    """Statement totals the comps methods multiply (TTM flows, latest balance sheet)."""
    ni, _ = ctx.ttm("net_income")
    rev, _ = ctx.ttm("revenue")
    ebitda, _ = ebitda_ttm(ctx)
    debt = ctx.bs_latest("total_debt")
    cash = ctx.bs_latest("cash_sti") or ctx.bs_latest("cash") or 0.0
    other = (ctx.bs_latest("minority") or 0.0) + (ctx.bs_latest("preferred") or 0.0)
    other -= max(ctx.bs_latest("equity_investments") or 0.0, 0.0)
    claims = None if debt is None else debt - cash + other
    fwd = info.get("forwardPE")
    return SubjectMetrics(price=price, mcap=ctx.mcap, net_income=ni, revenue=rev, ebitda=ebitda,
                          book=ctx.bs_latest("equity"), net_claims=claims,
                          fwd_pe=None if is_missing(fwd) else float(fwd), is_financial=is_financial,
                          cross_currency=(quote_major(ctx.quote_ccy)[0] or "") != (ctx.fin_ccy or "").upper())


def subject_values(ratios: list[Ratio], info: dict) -> dict[str, float | None]:
    """The target's comps-table values: statement-based multiples/margins, Yahoo MRQ revenue growth."""
    by_key = {r.key: r.value for r in ratios}
    vals = {k: by_key.get(k) for k in ("pe", "fwd_pe", "ev_ebitda", "ev_sales", "ps", "pb", "op_margin", "net_margin")}
    vals["rev_growth"] = yahoo_metrics(info).get("rev_growth")
    return vals


def exit_multiple(peers: list[PeerSnapshot], ratios: list[Ratio]) -> tuple[float | None, str]:
    """Peer-median EV/EBITDA, else the company's own current EV/EBITDA (clamped 4–30x)."""
    med, n = peer_median(peers, "ev_ebitda")
    lo, hi = EXIT_MULTIPLE_CLAMP
    if med is not None:
        m = min(max(med, lo), hi)
        return m, f"Peer median EV/EBITDA {med:.1f}x (n={n})" + (f", clamped to {m:.0f}x" if m != med else "")
    own = next((r.value for r in ratios if r.key == "ev_ebitda"), None)
    if own is not None and own > 0:
        m = min(max(own, lo), hi)
        return m, f"Company's current EV/EBITDA {own:.1f}x (too few peers)" + (f", clamped to {m:.0f}x" if m != own else "")
    return None, "No EV/EBITDA available for an exit-multiple cross-check"


def fair_value(a: dcf.Assumptions, mcap: float | None, price: float | None) -> float | None:
    res = dcf.run(a)
    return None if res.error else dcf.per_share(res.equity, mcap, price)


def dcf_range(a: dcf.Assumptions, mcap: float | None, price: float | None,
              tg_cap: float | None = None) -> tuple[float | None, float | None, float | None] | None:
    """(low, mid, high) fair value per share over WACC ±1pp × terminal growth ±0.5pp (growth ≤ tg_cap)."""
    mid = fair_value(a, mcap, price)
    if mid is None:
        return None
    vals = []
    for dw in (-RANGE_WACC_STEP, 0.0, RANGE_WACC_STEP):
        for dg in (-RANGE_TG_STEP, 0.0, RANGE_TG_STEP):
            g = a.terminal_growth + dg if tg_cap is None else min(a.terminal_growth + dg, tg_cap)
            v = fair_value(replace(a, wacc=a.wacc + dw, terminal_growth=g), mcap, price)
            if v is not None:
                vals.append(v)
    return (min(vals), mid, max(vals)) if vals else None
