"""Trend data for the financials section: fiscal years plus TTM, capital structure, cash flows (pure)."""
from __future__ import annotations

import pandas as pd

from core.ratio_context import RatioContext
from core.ratios import fcf_annual, fcf_ttm
from core.statements import div_series, latest, row

TREND_COLUMNS = ["revenue", "net_income", "fcf", "gross_margin", "op_margin", "net_margin", "fcf_margin"]

# A period-over-period change above +1000% (or below -1000%) means the prior period was near zero
# (BP.L net income FY2025 ≈ 0.05B → TTM ≈ 8B prints "+16494%"): show "n/m", not a ▲.
# 10x keeps real jumps such as NVDA FY2024 net income (+581%).
GROWTH_PCT_CAP = 10.0
# |change| below this rounds to "0.0%" at one decimal: shown as flat (neutral, no ▲/▼).
FLAT_PCT = 0.0005


def period_change(prev: float | None, cur: float | None) -> tuple[float | None, str]:
    """Change cur vs prev as a fraction plus a status: 'ok', 'flat', 'nm' or 'na'.

    'nm' = prior <= 0 or |change| > GROWTH_PCT_CAP (near-zero base); 'na' = a side is missing.
    The fraction is None unless the status is 'ok' or 'flat'.
    """
    if prev is None or cur is None or prev != prev or cur != cur:
        return None, "na"
    prev, cur = float(prev), float(cur)
    if prev <= 0:
        return None, "nm"
    chg = cur / prev - 1.0
    if abs(chg) > GROWTH_PCT_CAP:
        return None, "nm"
    return chg, ("flat" if abs(chg) < FLAT_PCT else "ok")


def _ttm_end(ctx: RatioContext) -> pd.Timestamp | None:
    for df in (ctx.ttm_inc, ctx.q_inc):
        if df is not None and not df.empty:
            return pd.Timestamp(df.columns[-1])
    return None


def trend_frame(ctx: RatioContext, max_years: int = 5) -> pd.DataFrame:
    """Rows = periods ('FY2023' ... and 'TTM' when newer than the last FY); TREND_COLUMNS as columns.

    Margins are fractions; money in the financial currency. Missing values are NaN.
    """
    if ctx.inc.empty:
        return pd.DataFrame(columns=TREND_COLUMNS)
    cols = list(ctx.inc.columns)[-max_years:]
    rev = ctx.revenue_annual.reindex(cols)
    ni = row(ctx.inc, "net_income").reindex(cols)
    fcf = fcf_annual(ctx).reindex(cols)
    gp = row(ctx.inc, "gross_profit").reindex(cols)
    op = row(ctx.inc, "operating_income").reindex(cols)
    df = pd.DataFrame({
        "revenue": rev, "net_income": ni, "fcf": fcf,
        "gross_margin": div_series(gp, rev), "op_margin": div_series(op, rev),
        "net_margin": div_series(ni, rev), "fcf_margin": div_series(fcf, rev),
    }).reindex(cols)
    df.index = [f"FY{pd.Timestamp(c).year}" for c in cols]
    end = _ttm_end(ctx)
    if end is not None and end > pd.Timestamp(cols[-1]):
        r, _ = ctx.ttm("revenue")
        n, _ = ctx.ttm("net_income")
        f, _ = fcf_ttm(ctx)
        g, _ = ctx.ttm("gross_profit")
        o, _ = ctx.ttm("operating_income")

        def m(x: float | None) -> float | None:
            return None if x is None or not r or r <= 0 else x / r
        if r is not None:
            df.loc["TTM"] = [r, n, f, m(g), m(o), m(n), m(f)]
    return df.astype(float)


def capital_structure(ctx: RatioContext) -> dict[str, float | None]:
    """Latest total debt vs market value of equity (financial currency)."""
    return {"debt": ctx.bs_latest("total_debt"), "equity_mkt": ctx.mcap, "equity_book": ctx.bs_latest("equity"),
            "cash": ctx.bs_latest("cash_sti")}


def cash_flows_latest(ctx: RatioContext) -> tuple[str, dict[str, float | None]]:
    """Latest fiscal year's cash-flow bridge: begin cash, CFO, CFI, CFF, FX/other, end cash."""
    if ctx.cf.empty:
        return "N/A", {}
    col = ctx.cf.columns[-1]
    get = lambda k: latest(row(ctx.cf, k).loc[[col]])  # noqa: E731
    cfo, cfi, cff = get("cfo"), get("cfi"), get("cff")
    begin, end = get("begin_cash"), get("end_cash")
    other = None
    if None not in (begin, end, cfo, cfi, cff):
        other = end - begin - cfo - cfi - cff
    return f"FY{pd.Timestamp(col).year}", {"begin": begin, "cfo": cfo, "cfi": cfi, "cff": cff,
                                           "other": other, "end": end}
