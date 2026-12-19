"""Figures for the earnings / ownership section (shared 'terminal' template).

Colors: estimate bars GRAY; actual bars GREEN (beat ▲) / RED (miss ▼) / GRAY (in line).
Ownership parts-of-a-whole and holder bars are neutral; insider buys GREEN ▲ up, sells RED ▼ down.
"""
from __future__ import annotations

from typing import Sequence

import pandas as pd
import plotly.graph_objects as go

from core.earnings import EpsQuarter
from core.fmt import fmt_big, fmt_num, fmt_pct, is_missing
from core.ownership import Holder, OwnershipSplit
from ui import fin_charts, theme

_RESULT_COLOR = {"beat": theme.GREEN, "miss": theme.RED}
_SHARE_UNITS = ((1e9, "billions"), (1e6, "millions"), (1e3, "thousands"))


def _legend_band(title: str, height: int) -> dict:
    """Title at the top edge and a left-aligned legend in its own band below it (a right-anchored legend
    on the title line ran into the chart border at 1280 px)."""
    return dict(title=dict(text=title, yref="container", y=1.0, yanchor="top", pad=dict(t=10)),
                legend=dict(orientation="h", yref="container", y=1.0 - 34 / height, yanchor="top",
                            x=0, xanchor="left"),
                margin=dict(t=74))


def _surprise_label(q: EpsQuarter) -> str:
    if q.result == "in line":
        return "in line"
    if q.result not in ("beat", "miss"):
        return ""
    mark = theme.UP_ARROW if q.result == "beat" else theme.DOWN_ARROW
    if q.surprise is None:   # zero estimate: no surprise %, but keep the arrow next to the color
        return f"{mark} {q.result}"
    return f"{mark} {fmt_pct(q.surprise, 1, signed=True).replace('-', '−')}"


def eps_chart(quarters: Sequence[EpsQuarter], *, title: str, currency: str | None, height: int = 320,
              x_title: str = "Report date") -> go.Figure:
    """Grouped bars per quarter: consensus estimate (gray) vs reported EPS (colored by beat/miss)."""
    x = [q.label for q in quarters]
    colors = [_RESULT_COLOR.get(q.result, theme.GRAY) for q in quarters]
    hover = [f"Estimate {fmt_num(q.estimate)} · Actual {fmt_num(q.actual)} · Surprise "
             f"{fmt_pct(q.surprise, 1, signed=True)} ({q.result})" for q in quarters]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=x, y=[q.estimate for q in quarters], name="Consensus estimate",
                         marker=dict(color=theme.GRAY, opacity=0.55, line_width=0),
                         customdata=hover, hovertemplate="%{x}: %{customdata}<extra></extra>"))
    fig.add_trace(go.Bar(x=x, y=[q.actual for q in quarters], name="Reported EPS",
                         marker=dict(color=colors, line_width=0), text=[_surprise_label(q) for q in quarters],
                         textposition="outside", cliponaxis=False,
                         textfont=dict(size=10, family=theme.FONT_MONO,
                                       color=[c if c != theme.GRAY else theme.MUTED for c in colors]),
                         customdata=hover, hovertemplate="%{x}: %{customdata}<extra></extra>",
                         showlegend=False))
    # Legend keys for the per-bar colors (a single "Reported EPS" key would take the first bar's color).
    for name, color in ((f"{theme.UP_ARROW} Beat", theme.GREEN), (f"{theme.DOWN_ARROW} Miss", theme.RED),
                        ("In line", theme.GRAY)):
        fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=f"Reported EPS: {name}",
                                 marker=dict(symbol="square", size=10, color=color), hoverinfo="skip"))
    vals = [float(v) for q in quarters for v in (q.estimate, q.actual) if not is_missing(v)]
    if vals:   # headroom for the outside labels
        hi, lo = max(max(vals), 0.0), min(min(vals), 0.0)
        pad = 0.2 * ((hi - lo) or 1.0)
        fig.update_yaxes(range=[lo - (pad if lo < 0 else 0), hi + pad])
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, barmode="group",
                      bargap=0.3, bargroupgap=0.08, hovermode="closest", **_legend_band(title, height))
    fig.update_yaxes(title_text=f"EPS ({currency or 'N/A'})")
    fig.update_xaxes(type="category", title_text=x_title)
    return fig


def ownership_donut(split: OwnershipSplit, *, title: str, height: int = 320) -> go.Figure:
    """Insiders (AMBER) / institutions (BLUE) / other (GRAY) with the institutional share in the center."""
    parts = [("Insiders", split.insiders, theme.AMBER), ("Institutions", split.institutions, theme.BLUE),
             ("Public / other", split.other, theme.GRAY)]
    parts = [(n, float(v), c) for n, v, c in parts if not is_missing(v)]
    return fin_charts.donut([n for n, _, _ in parts], [v for _, v, _ in parts], title=title,
                            colors=[c for _, _, c in parts],
                            center=f"Institutions<br>{fmt_pct(split.institutions, 1)}",
                            hover=[fmt_pct(v, 2) for _, v, _ in parts], height=height)


def holders_bar(rows: Sequence[Holder], *, title: str, currency: str | None, height: int = 320) -> go.Figure:
    """Top holders by % of shares outstanding (neutral BLUE), largest at the top."""
    rows = list(rows)[:10][::-1]
    names = [h.name if len(h.name) <= 34 else h.name[:32] + "…" for h in rows]
    hover = [f"{h.name}<br>{fmt_big(h.shares)} shares · value {fmt_big(h.value)} {currency or ''}"
             f"<br>change vs prior filing {fmt_pct(h.pct_change, 1, signed=True)} · "
             f"reported {h.date_reported or 'N/A'}" for h in rows]
    pct = [None if h.pct_held is None else h.pct_held * 100 for h in rows]
    fig = go.Figure(go.Bar(
        x=pct, y=names, orientation="h", marker=dict(color=theme.BLUE, line_width=0),
        text=[fmt_pct(h.pct_held, 2) for h in rows], textposition="outside", cliponaxis=False,
        textfont=dict(size=10, family=theme.FONT_MONO, color=theme.MUTED),
        customdata=hover, hovertemplate="%{customdata}<extra></extra>"))
    peak = max((p for p in pct if p is not None), default=0.0) or 1.0   # all-zero rows would give range [0, 0]
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title),
                      showlegend=False, hovermode="closest", margin=dict(t=48, r=20), bargap=0.3)
    fig.update_xaxes(title_text="% of shares outstanding", ticksuffix="%", range=[0, peak * 1.25])
    fig.update_yaxes(type="category", tickfont=dict(size=10))
    return fig


def share_unit(values: Sequence[float]) -> tuple[float, str]:
    """(divisor, word) for share counts."""
    peak = max([abs(float(v)) for v in values if not is_missing(v)] or [0.0])
    for div, word in _SHARE_UNITS:
        if peak >= div:
            return div, word
    return 1.0, "units"


def insider_monthly(monthly: pd.DataFrame, *, title: str, height: int = 300) -> go.Figure:
    """Monthly insider buys (GREEN ▲, above zero) and sells (RED ▼, below zero) in shares."""
    div, word = share_unit(list(monthly["buy_shares"]) + list(monthly["sell_shares"]))
    x = list(monthly.index)
    buys = [v / div for v in monthly["buy_shares"]]
    sells = [-v / div for v in monthly["sell_shares"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=x, y=buys, name=f"{theme.UP_ARROW} Buys", marker=dict(color=theme.GREEN, line_width=0),
                         customdata=[fmt_big(v, decimals=1) for v in monthly["buy_shares"]],
                         hovertemplate=f"%{{x}} {theme.UP_ARROW} bought %{{customdata}} shares<extra></extra>"))
    fig.add_trace(go.Bar(x=x, y=sells, name=f"{theme.DOWN_ARROW} Sells", marker=dict(color=theme.RED, line_width=0),
                         customdata=[fmt_big(v, decimals=1) for v in monthly["sell_shares"]],
                         hovertemplate=f"%{{x}} {theme.DOWN_ARROW} sold %{{customdata}} shares<extra></extra>"))
    fig.add_hline(y=0, line=dict(color=theme.FAINT, width=1))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, barmode="relative",
                      bargap=0.3, hovermode="closest", **_legend_band(title, height))
    fig.update_yaxes(title_text=f"Shares ({word})")
    # "Jul '26" x 12 crowds at 1280 px: two-line labels (month over year) keep a clear gap.
    fig.update_xaxes(type="category", tickvals=x, ticktext=[str(v).replace(" ", "<br>", 1) for v in x],
                     tickangle=0, title_text="Month")
    return fig
