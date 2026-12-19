"""Section 6: financials and trends (growth bars, margins, capital structure, cash flows, full statements)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.fmt import fmt_big, fmt_pct, is_missing
from core.fundamentals import Fundamentals
from core.models import CompanyProfile
from core.normalize import no_statements_reason
from core.statements import cagr
from core.trends import capital_structure, cash_flows_latest, period_change, trend_frame
from ui import fin_charts, theme
from ui.stmt_table import statement_html
from ui.widgets import caption, esc, html_block, section_header

_CFG = {"displayModeBar": False}


def _growth_caption(what: str, periods: list[str], vals: list[float | None], ccy: str | None) -> str:
    pts = [(p, v) for p, v in zip(periods, vals, strict=False) if not is_missing(v)]
    if len(pts) < 2:
        return f"{what}: not enough history to describe a trend."
    (p0, v0), (p1, v1) = pts[-2], pts[-1]
    pct, status = period_change(v0, v1)
    if v0 > 0 and v1 < 0:
        chg = "turned negative"
    elif v0 > 0 and status == "nm":   # near-zero base: a % (e.g. +16494%) would be noise
        chg = f"{'rose' if v1 > v0 else 'fell'} from a near-zero base ({fmt_big(v0)} {ccy or ''}; % change n/m)"
    elif v0 > 0 and status == "flat":
        chg = "was flat (0.0%)"
    elif v0 > 0:
        chg = f"{'rose' if v1 > v0 else 'fell'} {fmt_pct(abs(pct), 1)}"
    else:
        chg = "turned positive" if v1 > 0 else ("narrowed its loss" if v1 > v0 else "deepened its loss")
    fy = [(p, v) for p, v in pts if p.startswith("FY")]
    c = cagr(pd.Series([v for _, v in fy]), len(fy) - 1) if len(fy) >= 3 else None
    tail = f"; {fy[0][0]}→{fy[-1][0]} CAGR {fmt_pct(c, 1, signed=True)}" if c is not None else ""
    return f"{what} {chg} in {p1} vs {p0} ({fmt_big(v1)} {ccy or ''}){tail}."


def _debt_note(industry: str | None) -> str:
    """Why debt reads differently for a bank or an insurer (caption tail; '' for other companies)."""
    ind = (industry or "").lower()
    if ind.startswith("insurance"):
        return (" For insurers, debt and policyholder float fund the investment portfolio, so this is not an "
                "industrial-style leverage measure.")
    if ind.startswith("bank"):
        return " Banks' debt includes funding (deposits, wholesale borrowing) that is part of normal operations."
    return (" For banks and insurers, debt includes funding that is part of normal operations, so this is not an "
            "industrial-style leverage measure.")


def _trend_charts(tf, ccy: str | None, symbol: str, is_financial: bool) -> None:
    periods = list(tf.index)
    c1, c2 = st.columns(2)
    for col, key, title in ((c1, "revenue", "Revenue"), (c2, "net_income", "Net income")):
        with col:
            vals = tf[key].tolist()
            st.plotly_chart(fin_charts.growth_bars(periods, vals, title=f"{symbol} · {title} ({ccy})", currency=ccy),
                            width="stretch", config=_CFG)
            caption(_growth_caption(title, periods, vals, ccy))
    c3, c4 = st.columns(2) if not is_financial else (None, st.container())
    if c3 is None:   # a bank's operating cash flow swings with deposits/loans; FCF means nothing
        html_block('<div class="faint">Free cash flow is not shown for banks and insurers: their operating cash '
                   "flow moves with deposits, loans and trading balances, so OCF − capex does not measure "
                   "cash generation.</div>")
    else:
        with c3:
            vals = tf["fcf"].tolist()
            st.plotly_chart(fin_charts.growth_bars(periods, vals, title=f"{symbol} · Free cash flow ({ccy})",
                                                   currency=ccy, neg_word="negative"), width="stretch", config=_CFG)
            caption(_growth_caption("Free cash flow (operating cash flow − capex)", periods, vals, ccy))
    with c4:
        series = {"Gross": tf["gross_margin"].tolist(), "Operating": tf["op_margin"].tolist(),
                  "Net": tf["net_margin"].tolist()}
        if not is_financial:
            series["FCF"] = tf["fcf_margin"].tolist()
        st.plotly_chart(fin_charts.margin_lines(periods, series, title=f"{symbol} · Margins"),
                        width="stretch", config=_CFG)
        key, name = ("op_margin", "Operating") if tf["op_margin"].notna().sum() >= 2 else ("net_margin", "Net")
        pts = [(p, v) for p, v in zip(periods, tf[key].tolist(), strict=False) if not is_missing(v)]
        if len(pts) >= 2:
            d = (pts[-1][1] - pts[0][1]) * 100
            caption(f"{name} margin {fmt_pct(pts[-1][1], 1)} in {pts[-1][0]}, "
                    f"{'up' if d >= 0 else 'down'} {abs(d):,.1f} pp since {pts[0][0]}.")
        else:
            caption("Margins as a share of revenue (not enough history for a trend).")


def _structure_charts(fund: Fundamentals, ccy: str | None, industry: str | None) -> None:
    ctx = fund.ctx
    cap = capital_structure(ctx)
    label, cf = cash_flows_latest(ctx)
    c1, c2, c3 = st.columns(3)
    with c1:
        debt, eq = cap["debt"], cap["equity_mkt"]
        if debt is not None and eq:
            w = debt / (debt + eq)
            st.plotly_chart(fin_charts.donut(
                ["Total debt", "Equity (market cap)"], [debt, eq], title="Capital structure (market values)",
                colors=[theme.AMBER, theme.BLUE], center=f"D/(D+E)<br>{fmt_pct(w, 1)}",
                hover=[f"{fmt_big(debt)} {ccy}", f"{fmt_big(eq)} {ccy}"]), width="stretch", config=_CFG)
            bank = _debt_note(industry) if ctx.is_financial else ""
            caption(f"Debt is {fmt_pct(w, 1)} of total capital at market value "
                    f"(book equity {fmt_big(cap['equity_book'])} {ccy}).{bank}")
        else:
            html_block('<div class="card faint">Capital structure N/A (debt or market cap missing).</div>')
    flows = [("Operating", cf.get("cfo")), ("Investing", cf.get("cfi")), ("Financing", cf.get("cff"))]
    with c2:
        valid = [(k, v) for k, v in flows if v is not None and v != 0]
        if valid:
            names = [f"{k} ({'inflow' if v > 0 else 'outflow'})" for k, v in valid]   # neutral slices: no ▲/▼
            st.plotly_chart(fin_charts.donut(
                names, [abs(v) for _, v in valid], title=f"Cash flow composition ({label})",
                colors=[theme.BLUE, theme.AMBER, theme.VIOLET][:len(valid)],
                center=f"gross flows<br>{fmt_big(sum(abs(v) for _, v in valid))}",
                hover=[f"{fmt_big(v)} {ccy}" for _, v in valid]), width="stretch", config=_CFG)
            biggest = max(valid, key=lambda kv: abs(kv[1]))
            caption(f"{biggest[0]} flows are the largest share of {label} cash movement "
                    f"({fmt_big(biggest[1])} {ccy}); slice size = absolute amount of each inflow or outflow.")
        else:
            html_block('<div class="card faint">Cash flow statement N/A.</div>')
    with c3:
        if cf.get("begin") is not None and cf.get("end") is not None:
            # short axis labels so six categories fit a one-third-width chart; caption spells them out
            steps = [("CFO", cf["cfo"]), ("CFI", cf["cfi"]), ("CFF", cf["cff"])]
            if cf.get("other") and abs(cf["other"]) > 0:
                steps.append(("Other", cf["other"]))
            st.plotly_chart(fin_charts.cash_bridge(steps, start=("Start", cf["begin"]), end=("End", cf["end"]),
                                                   title=f"Cash bridge ({label})", currency=ccy),
                            width="stretch", config=_CFG)
            d = cf["end"] - cf["begin"]
            oth = f" ({fmt_big(cf['other'])} {ccy})" if cf.get("other") else ""
            caption(f"Cash {'rose' if d >= 0 else 'fell'} by {fmt_big(abs(d))} {ccy} in {label}: start → operating "
                    f"(CFO), investing (CFI), financing (CFF) cash flows, FX/other{oth} → end.")
        else:
            html_block('<div class="card faint">Cash bridge N/A (beginning/ending cash not reported).</div>')


def _tables(fund: Fundamentals, symbol: str) -> None:
    fin = fund.financials
    freq = st.segmented_control("Statement periods", ["Annual", "Quarterly"], default="Annual",
                                key=f"stmt_freq::{symbol}", label_visibility="collapsed") or "Annual"
    quarterly = freq == "Quarterly"
    for kind, title in (("income", "Income statement"), ("balance", "Balance sheet"), ("cashflow", "Cash flow")):
        with st.expander(f"{title} — full table"):   # constant label keeps it open across toggles
            html_block(f'<div class="faint">{esc(freq)} · {esc(fin.currency or "currency N/A")}</div>')
            html_block(statement_html(fin.get(kind, quarterly=quarterly), quarterly=quarterly,
                                      max_periods=6 if quarterly else 5))
    html_block('<div class="faint">YoY (annual) / QoQ (quarterly) = change vs the prior period, as '
               "(this − prior) ÷ |prior|; – = not meaningful (sign change or no matching prior period). "
               "Only headline items (revenue, profits, EPS, cash flows, equity, cash) get green ▲ / red ▼; "
               "other rows show a neutral +/− change.</div>")


def render(profile: CompanyProfile, fund: Fundamentals | None) -> None:
    """Draw trend charts, structure donuts, cash bridge and expandable statements."""
    section_header("financials", "Financials & trends")
    if profile.is_fund:
        html_block('<div class="card muted">Financial statements are hidden here: '
                   f"{esc(no_statements_reason(profile.quote_type))}.</div>")
        return
    if fund is None or fund.financials is None or fund.ctx is None:
        why = "; ".join(fund.errors) if fund and fund.errors else "no data"
        html_block(f'<div class="card muted">Financial statements unavailable for {esc(profile.symbol)} '
                   f"({esc(why)}).</div>")
        return
    ccy = fund.ctx.fin_ccy
    tf = trend_frame(fund.ctx)
    if tf.empty:
        html_block('<div class="card muted">No annual income statement available.</div>')
    else:
        _trend_charts(tf, ccy, profile.symbol, fund.ctx.is_financial)
        if len(tf) < 5:
            html_block(f'<div class="faint">Yahoo provides {len([p for p in tf.index if p.startswith("FY")])} '
                       "fiscal years of statements; TTM is added when newer than the last fiscal year. "
                       "Bars: ▲ green = higher than the prior period, ▼ red = lower; gray = first period, flat, or n/m "
                       "(prior period near zero).</div>")
    _structure_charts(fund, ccy, profile.industry)
    _tables(fund, profile.symbol)
