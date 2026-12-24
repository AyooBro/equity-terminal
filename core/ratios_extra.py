"""Growth and dividend ratios, the full ratio list, and peer-median badges (pure; no network)."""
from __future__ import annotations

import pandas as pd

from core.fmt import fmt_pct, is_missing
from core.models import Ratio
from core.peers import PeerSnapshot, peer_median, verdict
from core.ratio_context import RatioContext, quote_major
from core.ratios import NM_BANK, _pos, _ratio, efficiency, fcf_annual, fcf_ttm, health, profitability, valuation
from core.statements import cagr, row, safe_div, yoy_series

DIV_GROWTH_YEARS = 5


def _last(s: pd.Series) -> float | None:
    """Value in the most recent period only (None if that period is missing)."""
    if s is None or len(s) == 0 or is_missing(s.iloc[-1]):
        return None
    return float(s.iloc[-1])


def _cagr_text(s: pd.Series, years: int) -> str:
    if len(s.dropna()) < years + 1:
        return f"{years}y CAGR N/A"
    c = cagr(s, years) if _last(s) is not None else None
    return f"{years}y CAGR {fmt_pct(c, 1, signed=True)}" if c is not None else f"{years}y CAGR n/m"


def growth(ctx: RatioContext) -> list[Ratio]:
    """Latest fiscal-year YoY growth; 3- and 5-year CAGRs in the note (Yahoo gives ~4 FYs)."""
    g = "Growth"
    series = [
        ("rev_growth", "Revenue growth", ctx.revenue_annual, "Revenue"),
        ("eps_growth", "EPS growth", row(ctx.inc, "eps_diluted"), "Diluted EPS"),
        ("fcf_growth", "FCF growth", fcf_annual(ctx), "Free cash flow"),
    ]
    out = []
    for key, label, s, what in series:
        s = s.reindex(ctx.inc.columns) if len(s) else s
        yoy = yoy_series(s) if len(s) else pd.Series(dtype=float)
        val = _last(yoy)
        prev = s.iloc[-2] if len(s) >= 2 else None
        basis = f"FY{ctx.inc.columns[-1].year} YoY" if len(ctx.inc.columns) >= 2 else "N/A"
        why = None
        if key == "fcf_growth" and ctx.is_financial:
            out.append(_ratio(ctx, key, label, g, None, kind="pct", hib=True, basis=basis, peer_basis="none",
                              note=NM_BANK, formula=f"{what} growth"))
            continue
        if val is None and _last(s) is not None and not is_missing(prev) and float(prev) <= 0:
            why = "n/m: prior year ≤ 0"
        note = " · ".join(x for x in (why, _cagr_text(s, 3), _cagr_text(s, 5)) if x)
        out.append(_ratio(ctx, key, label, g, val, kind="pct", hist=yoy, hib=True, basis=basis, note=note,
                          formula=f"{what}: latest fiscal year ÷ prior fiscal year − 1; CAGR = (last ÷ first)^(1/years) − 1",
                          peer_basis="yahoo"))
    return out


def _calendar_dps(dividends: pd.Series) -> pd.Series:
    s = dividends.copy()
    idx = pd.DatetimeIndex(s.index)
    s.index = idx.tz_localize(None) if idx.tz is not None else idx
    return s.groupby(s.index.year).sum()


def dividends_group(ctx: RatioContext, dividends: pd.Series | None, price: float | None,
                    now: pd.Timestamp) -> list[Ratio]:
    """Yield, payout and 5-yr dividend growth. `dividends`: per-share, quote currency (None = fetch failed)."""
    g = "Dividends"
    now = pd.Timestamp(now).tz_localize(None) if pd.Timestamp(now).tz is not None else pd.Timestamp(now)
    paid, b_paid = ctx.ttm("dividends_paid")
    paid = abs(paid) if paid is not None else None
    ni, _ = ctx.ttm("net_income")
    paid_a = row(ctx.cf, "dividends_paid").abs().reindex(ctx.inc.columns)
    ni_a = row(ctx.inc, "net_income")
    divs = dividends if dividends is not None else pd.Series(dtype=float)
    if len(divs):
        idx = pd.DatetimeIndex(divs.index)
        divs = divs.copy()
        divs.index = idx.tz_localize(None) if idx.tz is not None else idx
    ttm_dps = float(divs[divs.index > now - pd.Timedelta(days=365)].sum()) if len(divs) else 0.0
    same_ccy = (quote_major(ctx.quote_ccy)[0] or "") == (ctx.fin_ccy or "").upper()
    none_paid = dividends is not None and ttm_dps == 0 and not paid
    if none_paid:
        y_val, y_formula = 0.0, "No dividends in the last 12 months"
    elif same_ccy and price and ttm_dps > 0:
        y_val, y_formula = ttm_dps / price, "Dividends per share, last 12 months ÷ price"
    else:
        y_val, y_formula = safe_div(paid, ctx.mcap), "Cash dividends paid (TTM) ÷ market cap"
    y_hist = paid_a / ctx.mcap_hist.reindex(ctx.inc.columns)
    eps, _ = ctx.ttm("eps_diluted")
    # pence dividends ÷ pound EPS, or per-ADR dividends ÷ per-ordinary-share EPS, would mix units
    per_share_ok = same_ccy and quote_major(ctx.quote_ccy)[1] == 1.0 and ctx.share_factor == 1.0
    if none_paid:
        payout, p_formula = 0.0, "No dividends"
    elif per_share_ok and ttm_dps > 0 and eps is not None and eps > 0:
        # Per-share basis: cash-flow quarters can hold 5 payments (KO), distorting a cash-based ratio.
        payout, p_formula = ttm_dps / eps, "Dividends per share (last 12 months) ÷ diluted EPS (TTM)"
    else:
        payout = safe_div(paid, _pos(ni)) if paid is not None else None
        p_formula = "Cash dividends paid (TTM) ÷ net income to common"

    cal = _calendar_dps(divs) if len(divs) else pd.Series(dtype=float)
    last_full = now.year - 1
    years = list(range(last_full - DIV_GROWTH_YEARS, last_full + 1))
    cal_hist = [float(cal.get(y)) if y in cal.index else None for y in years]
    start, end = cal.get(last_full - DIV_GROWTH_YEARS), cal.get(last_full)
    first_year = int(cal.index.min()) if len(cal) else None
    dg, dg_note = None, None
    if none_paid or not len(cal):
        dg_note = "No dividend history"
    elif first_year is None or first_year > last_full - DIV_GROWTH_YEARS or not start or not end:
        dg_note = f"Needs dividends in {last_full - DIV_GROWTH_YEARS} and {last_full}"
    else:
        dg = (float(end) / float(start)) ** (1 / DIV_GROWTH_YEARS) - 1
    growth_r = Ratio(key="div_growth", label="Dividend growth (5y)", group=g, value=dg, kind="pct",
                     history=cal_hist, history_labels=[str(y) for y in years], higher_is_better=True,
                     formula=f"CAGR of calendar-year dividends per share, {last_full - DIV_GROWTH_YEARS}→{last_full}",
                     basis="5y CY", note=dg_note)
    pb = "none" if none_paid else "same"   # no badge for non-payers: "0% vs peers" says nothing
    growth_r.peer_basis = pb
    return [
        _ratio(ctx, "div_yield", "Dividend yield", g, y_val, kind="pct", hist=y_hist, hib=True, basis="TTM", peer_basis=pb,
               formula=y_formula + " (sparkline: cash dividends ÷ FY-end market cap)",
               note="No dividends" if none_paid else (None if dividends is not None else "Dividend history unavailable")),
        _ratio(ctx, "payout", "Payout ratio", g, payout, kind="pct", hist=div_series_pos(paid_a, ni_a), hib=None,
               peer_basis=pb,
               basis=b_paid, formula=p_formula + " (sparkline: FY cash dividends ÷ FY net income)",
               note="No dividends" if none_paid else ("n/m: net loss" if ni is not None and ni <= 0 else None)),
        growth_r,
    ]


def div_series_pos(num: pd.Series, den: pd.Series) -> pd.Series:
    """num ÷ den element-wise, NaN where the denominator is not positive."""
    den = den.where(den > 0)
    return num / den


def compute_ratios(ctx: RatioContext, info: dict, dividends: pd.Series | None, price: float | None,
                   now: pd.Timestamp) -> list[Ratio]:
    """Every dashboard ratio, grouped in core.ratios.GROUPS order."""
    return (valuation(ctx, info) + profitability(ctx) + growth(ctx) + health(ctx) + efficiency(ctx)
            + dividends_group(ctx, dividends, price, now))


def attach_peers(ratios: list[Ratio], subject_yahoo: dict[str, float | None], peers: list[PeerSnapshot]) -> None:
    """Fill peer_median / peer_count / compare_value / verdict on each ratio in place."""
    for r in ratios:
        med, n = peer_median(peers, r.key)
        r.peer_median, r.peer_count = med, n
        if r.peer_basis == "none":
            r.compare_value, r.verdict = None, None
            continue
        r.compare_value = subject_yahoo.get(r.key) if r.peer_basis == "yahoo" else r.value
        r.verdict = verdict(r.compare_value, med, r.higher_is_better)


__all__ = ["compute_ratios", "attach_peers", "growth", "dividends_group", "fcf_ttm"]
