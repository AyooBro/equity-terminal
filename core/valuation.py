"""Glue between Fundamentals and the valuation models (pure; no network, no UI)."""
from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING

from core import dcf
from core.comps import SubjectMetrics
from core.fmt import is_missing
from core.models import Ratio
from core.peers import PeerSnapshot, peer_median, yahoo_metrics
from core.ratio_context import RatioContext, quote_major
from core.ratios import ebitda_ttm

if TYPE_CHECKING:
    from core.dcf_inputs import Setup

EXIT_MULTIPLE_CLAMP = (4.0, 30.0)   # EV/EBITDA used for the terminal-value cross-check
RANGE_WACC_STEP = 0.01
RANGE_TG_STEP = 0.005

# Bounds of the DCF number inputs (fractions; terminal growth's upper bound is risk-free − 0.5pp).
INPUT_BOUNDS: dict[str, tuple[float, float]] = {
    "growth": (-0.5, 1.0), "target_margin": (-1.0, 0.8), "tax_rate": (0.0, 0.5), "capex_pct": (0.0, 0.6),
    "wacc": (0.02, 0.30), "terminal_growth": (-0.02, 0.0), "da_pct": (0.0, 0.6), "nwc_pct": (-0.5, 0.5),
}
EXIT_INPUT_MAX = 60.0


def pct_grid(default: float, lo: float, hi: float) -> tuple[float, float, float]:
    """(min, max, value) in PERCENT on the 0.1 display grid: bounds rounded inward, the rounded default
    clamped into them (Streamlit raises if value falls outside [min, max])."""
    lo_p, hi_p = math.ceil(lo * 1000 - 1e-6) / 10, math.floor(hi * 1000 + 1e-6) / 10
    return lo_p, hi_p, min(max(round(default * 100, 1), lo_p), hi_p)


def round_to_input_grid(a: dcf.Assumptions, tg_max: float) -> dcf.Assumptions:
    """The assumptions exactly as the DCF widgets would show them (0.1% grid, exit multiple to 0.1x)."""
    def g(v: float, key: str) -> float:
        lo, hi = INPUT_BOUNDS[key]
        return pct_grid(v, lo, tg_max if key == "terminal_growth" else hi)[2] / 100.0
    em = min(max(round(float(a.exit_multiple or 0.0), 1), 0.0), EXIT_INPUT_MAX)
    return replace(a, growth=tuple(g(x, "growth") for x in a.growth),
                   target_margin=g(a.target_margin, "target_margin"), tax_rate=g(a.tax_rate, "tax_rate"),
                   capex_pct=g(a.capex_pct, "capex_pct"), wacc=g(a.wacc, "wacc"),
                   terminal_growth=g(a.terminal_growth, "terminal_growth"), da_pct=g(a.da_pct, "da_pct"),
                   nwc_pct=g(a.nwc_pct, "nwc_pct"), exit_multiple=em or None)


def default_assumptions(setup: Setup, scenario: str = "Base") -> dcf.Assumptions | None:
    """Scenario preset rounded to the input grid: the exact drivers the Valuation section starts from
    (use this anywhere a default DCF value is quoted so it matches the section). None without a base."""
    if setup.base is None:
        return None
    return round_to_input_grid(dcf.scenario(setup.base, scenario, setup.rf), dcf.max_terminal_growth(setup.rf))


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
    """Per-share DCF value (None when the model cannot run; ≤ 0 when its result is not meaningful)."""
    res = dcf.run(a)
    if res.error:
        return None
    v = dcf.per_share(res.equity, mcap, price)
    return v if v is None or res.meaningful else min(v, 0.0)


def dcf_range(a: dcf.Assumptions, mcap: float | None, price: float | None,
              tg_cap: float | None = None) -> tuple[float | None, float | None, float | None] | None:
    """(low, mid, high) fair value per share over WACC ±1pp × terminal growth ±0.5pp (growth ≤ tg_cap).
    None unless all three are positive: a range that crosses zero (negative equity) is not meaningful."""
    mid = fair_value(a, mcap, price)
    if mid is None or mid <= 0:
        return None
    vals = []
    for dw in (-RANGE_WACC_STEP, 0.0, RANGE_WACC_STEP):
        for dg in (-RANGE_TG_STEP, 0.0, RANGE_TG_STEP):
            g = a.terminal_growth + dg if tg_cap is None else min(a.terminal_growth + dg, tg_cap)
            v = fair_value(replace(a, wacc=a.wacc + dw, terminal_growth=g), mcap, price)
            if v is not None:
                vals.append(v)
    if not vals or min(vals) <= 0:
        return None
    return min(vals), mid, max(vals)
