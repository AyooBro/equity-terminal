"""Figures for the ratios and financials sections (shared 'terminal' template).

Money axes are scaled to one unit (thousands / millions / billions / trillions) chosen
from the data, so ticks read "120" with the axis title "USD, billions" instead of
Plotly's SI "120G". Hover text is pre-formatted with core.fmt (1.2B, 12.4%).
"""
from __future__ import annotations

from typing import Sequence

import plotly.graph_objects as go

from core.fmt import fmt_big, fmt_pct, is_missing
from ui import theme

_UNITS = ((1e12, "trillions"), (1e9, "billions"), (1e6, "millions"), (1e3, "thousands"))


def money_unit(values: Sequence[float | None]) -> tuple[float, str]:
    """(divisor, unit word) for a money series, based on its largest absolute value."""
    vals = [abs(float(v)) for v in values if not is_missing(v)]
    peak = max(vals) if vals else 0.0
    for div, word in _UNITS:
        if peak >= div:
            return div, word
    return 1.0, "units"


def yoy_changes(values: Sequence[float | None]) -> list[float | None]:
    """Period-over-period change as a fraction; None when either side is missing or prior <= 0."""
    out: list[float | None] = [None]
    for prev, cur in zip(values[:-1], values[1:], strict=False):
        if is_missing(prev) or is_missing(cur) or float(prev) <= 0:
            out.append(None)
        else:
            out.append(float(cur) / float(prev) - 1.0)
    return out


def _bar_color(prev: float | None, cur: float | None) -> str:
    """Red for a loss (negative value); else green when it rose vs the prior period, red when it fell."""
    if not is_missing(cur) and float(cur) < 0:
        return theme.RED
    if is_missing(prev) or is_missing(cur) or float(cur) == float(prev):
        return theme.GRAY
    return theme.GREEN if float(cur) > float(prev) else theme.RED


def growth_bars(periods: Sequence[str], values: Sequence[float | None], *, title: str,
                currency: str | None, height: int = 300, neg_word: str = "loss") -> go.Figure:
    """Bars per period colored by direction of change vs the prior period (▲/▼ labels).

    Negative values are red and labelled `neg_word` ("loss" for profits, "negative" for cash flow).
    """
    div, word = money_unit(values)
    ys = [None if is_missing(v) else float(v) / div for v in values]
    first = theme.RED if values and not is_missing(values[0]) and float(values[0]) < 0 else theme.GRAY
    colors = [first] + [_bar_color(p, c) for p, c in zip(values[:-1], values[1:], strict=False)]
    yoy = yoy_changes(values)
    labels, hovers = [], []
    for i, v in enumerate(values):
        if is_missing(v):
            labels.append("N/A")
            hovers.append("N/A")
            continue
        diff = None if i == 0 or is_missing(values[i - 1]) else float(v) - float(values[i - 1])
        mark = theme.arrow(diff) if diff is not None else ""
        chg = fmt_pct(yoy[i], 1, signed=True) if yoy[i] is not None else ("n/m" if diff is not None else "")
        prev = None if i == 0 or is_missing(values[i - 1]) else float(values[i - 1])
        if float(v) < 0 and prev is not None and prev >= 0:
            chg, mark = "turned negative", ""
        elif float(v) < 0:   # loss bar is red; say whether it narrowed instead of a misleading ▲
            chg = neg_word + ("" if diff is None else (" · narrower" if diff > 0 else " · wider"))
            mark = ""
        elif prev is not None and prev < 0:
            chg = "turned positive"
        labels.append(f"{mark} {chg}".strip())
        hovers.append(f"{fmt_big(v)} {currency or ''}" + (f" · YoY {chg}" if chg else ""))
    fig = go.Figure(go.Bar(
        x=list(periods), y=ys, marker=dict(color=colors, line_width=0), text=labels,
        textposition="outside", cliponaxis=False,
        # label text takes the bar's color so ▲/▼ always sit next to green/red (grey for the first bar)
        textfont=dict(size=10, color=[c if c != theme.GRAY else theme.MUTED for c in colors]),
        customdata=hovers, hovertemplate="%{x}: %{customdata}<extra></extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title),
                      showlegend=False, hovermode="closest", bargap=0.35, margin=dict(t=48))
    finite = [y for y in ys if y is not None]
    if finite:   # 18% headroom so the outside labels of the tallest/deepest bars stay visible
        hi, lo = max(max(finite), 0.0), min(min(finite), 0.0)
        pad = 0.18 * ((hi - lo) or 1.0)
        fig.update_yaxes(range=[lo - (pad if lo < 0 else 0), hi + (pad if hi > 0 else 0)])
    fig.update_yaxes(title_text=f"{currency or ''}, {word}".strip(", "))   # auto ticks: no 0,-1,-1,-2
    fig.update_xaxes(type="category")
    return fig


def margin_lines(periods: Sequence[str], series: dict[str, Sequence[float | None]], *,
                 title: str, height: int = 300) -> go.Figure:
    """Percent-of-revenue trend lines (neutral colors; values are fractions)."""
    fig = go.Figure()
    for (name, vals), color in zip(series.items(), theme.NEUTRAL_SERIES, strict=False):
        ys = [None if is_missing(v) else float(v) * 100 for v in vals]
        if all(y is None for y in ys):
            continue
        fig.add_trace(go.Scatter(x=list(periods), y=ys, name=name, mode="lines+markers",
                                 line=dict(color=color, width=1.8), marker=dict(size=5),
                                 connectgaps=False,
                                 hovertemplate="%{y:.1f}%<extra>" + name + "</extra>"))
    fig.add_hline(y=0, line=dict(color=theme.FAINT, width=1, dash="dot"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title),
                      margin=dict(t=48, r=28), showlegend=True)   # keep the legend even for one line
    fig.update_yaxes(title_text="% of revenue", ticksuffix="%")
    fig.update_xaxes(type="category")
    return fig


def donut(labels: Sequence[str], values: Sequence[float], *, title: str, colors: Sequence[str],
          center: str, hover: Sequence[str], height: int = 300) -> go.Figure:
    """Parts-of-a-whole donut; `hover` carries pre-formatted amounts per slice."""
    fig = go.Figure(go.Pie(
        labels=list(labels), values=[max(float(v), 0.0) for v in values], hole=0.62, sort=False,
        marker=dict(colors=list(colors), line=dict(color=theme.PANEL, width=2)),
        texttemplate="%{percent:.1%}", textposition="inside", insidetextorientation="horizontal",
        textfont=dict(family=theme.FONT_MONO, size=11, color=theme.TEXT),
        customdata=list(hover), hovertemplate="%{label}: %{customdata} (%{percent:.1%})<extra></extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title),
                      hovermode="closest", margin=dict(t=48, b=10), uniformtext=dict(minsize=9, mode="hide"),
                      legend=dict(orientation="h", y=-0.05, x=0.5, xanchor="center", yanchor="top"),
                      annotations=[dict(text=center, showarrow=False, x=0.5, y=0.5,
                                        font=dict(family=theme.FONT_MONO, size=13, color=theme.TEXT))])
    return fig


def cash_bridge(steps: Sequence[tuple[str, float | None]], *, start: tuple[str, float | None],
                end: tuple[str, float | None], title: str, currency: str | None,
                height: int = 300) -> go.Figure:
    """Waterfall from starting cash through each flow to ending cash (green in, red out)."""
    items = [start, *steps, end]
    div, word = money_unit([v for _, v in items])
    measures = ["absolute"] + ["relative"] * len(steps) + ["total"]
    ys = [0.0 if is_missing(v) else float(v) / div for _, v in items]
    texts = [fmt_big(v, decimals=1) for _, v in items]
    fig = go.Figure(go.Waterfall(
        x=[k for k, _ in items], y=ys, measure=measures, text=texts, textposition="outside",
        textfont=dict(family=theme.FONT_MONO, size=11, color=theme.TEXT), cliponaxis=False,
        increasing=dict(marker=dict(color=theme.GREEN)), decreasing=dict(marker=dict(color=theme.RED)),
        totals=dict(marker=dict(color=theme.BLUE)), connector=dict(line=dict(color=theme.FAINT, width=1)),
        hovertemplate="%{x}: %{text}<extra></extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title),
                      showlegend=False, hovermode="closest", margin=dict(t=48),
                      uniformtext=dict(minsize=10, mode="show"))
    fig.update_xaxes(tickangle=0)
    fig.update_yaxes(title_text=f"{currency or ''}, {word}".strip(", "))
    return fig
