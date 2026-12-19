"""HTML statement tables with YoY columns (colors from ui.theme, ▲/▼ for color-blind readability)."""
from __future__ import annotations

import pandas as pd

from core.fmt import fmt_big, fmt_num, fmt_pct
from core.statements import KEY_ROWS, period_labels, with_yoy
from core.trends import FLAT_PCT, GROWTH_PCT_CAP
from ui import theme
from ui.widgets import esc

PER_SHARE_ROWS = {"Diluted EPS", "Basic EPS", "Dividend Per Share"}
RATE_ROWS = {"Tax Rate For Calcs"}
# Only rows where "up" unambiguously means growth/gain get green ▲ / red ▼. Everything else
# (costs, debt, share counts, capex, buybacks, accumulated depreciation...) shows a neutral +/−.
GROWTH_ROWS = {
    "Total Revenue", "Operating Revenue", "Gross Profit", "Operating Income", "EBIT", "EBITDA",
    "Normalized EBITDA", "Pretax Income", "Net Income", "Net Income Common Stockholders",
    "Net Income From Continuing Operation Net Minority Interest", "Normalized Income", "Diluted EPS",
    "Basic EPS", "Net Interest Income", "Operating Cash Flow", "Free Cash Flow", "Stockholders Equity",
    "Common Stock Equity", "Total Equity Gross Minority Interest", "Tangible Book Value",
    "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments", "Total Assets",
}


def _fmt_value(name: str, v: float | None) -> str:
    if name in PER_SHARE_ROWS:
        return fmt_num(v, 2)
    if name in RATE_ROWS:
        return fmt_pct(v, 1)
    return fmt_big(v, decimals=2)


def _yoy_cell(name: str, y: float | None) -> str:
    if y is None:
        return '<td class="yoy"><span class="faint">–</span></td>'
    if abs(y) > GROWTH_PCT_CAP:   # near-zero prior period: a huge % would mislead (same rule as the charts)
        return (f'<td class="yoy" style="color:{theme.MUTED}" title="prior period near zero">n/m</td>')
    if abs(y) < FLAT_PCT:         # prints as 0.0%: flat, never ▲/▼
        return f'<td class="yoy" style="color:{theme.MUTED}">{esc(fmt_pct(0.0, 1))}</td>'
    if name not in GROWTH_ROWS:   # neutral: no color, no arrow (arrows always pair with green/red)
        return f'<td class="yoy" style="color:{theme.MUTED}">{esc(fmt_pct(y, 1, signed=True))}</td>'
    color = theme.signed_color(y)
    return f'<td class="yoy" style="color:{color}">{theme.arrow(y)} {esc(fmt_pct(y, 1, signed=True))}</td>'


def statement_html(df: pd.DataFrame, *, quarterly: bool, max_periods: int = 5) -> str:
    """Full statement as a scrollable table: each period's value followed by its YoY change."""
    # Yahoo gives ~5 quarters, so a year-ago match exists only for the newest one: show QoQ instead.
    rows = with_yoy(df, max_periods=max_periods, window=(60, 120) if quarterly else (300, 430))
    chg = "QoQ" if quarterly else "YoY"
    if not rows:
        return '<div class="faint">No data for this statement.</div>'
    cols = list(df.columns)[-max_periods:]
    labels = period_labels(cols, quarterly=quarterly)
    head = "<th>Line item</th>" + "".join(
        f'<th title="Period ending {pd.Timestamp(c):%Y-%m-%d}">{esc(lab)}</th><th class="yoy">{chg}</th>'
        for c, lab in zip(cols, labels, strict=False))
    body = []
    for name, vals, yoys in rows:
        cells = "".join(f"<td>{esc(_fmt_value(name, v))}</td>{_yoy_cell(name, y)}"
                        for v, y in zip(vals, yoys, strict=False))
        cls = ' class="key"' if name in KEY_ROWS else ""
        body.append(f"<tr{cls}><td>{esc(name)}</td>{cells}</tr>")
    return (f'<div class="stmt-wrap" style="max-height:520px"><table class="stmt"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')
