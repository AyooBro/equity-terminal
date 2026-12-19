"""Figures for the ratios and financials sections (shared 'terminal' template).

Money axes are scaled to one unit (thousands / millions / billions / trillions) chosen
from the data, so ticks read "120" with the axis title "USD, billions" instead of
Plotly's SI "120G". Hover text is pre-formatted with core.fmt (1.2B, 12.4%).
"""
from __future__ import annotations

from typing import Sequence

import plotly.graph_objects as go

from core.fmt import fmt_big, fmt_pct, is_missing
from core.trends import period_change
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
    """Period-over-period change as a fraction; None when a side is missing, prior <= 0 or the change is n/m."""
    out: list[float | None] = [None]
    for prev, cur in zip(values[:-1], values[1:], strict=False):
        chg, status = period_change(None if is_missing(prev) else float(prev), None if is_missing(cur) else float(cur))
        out.append(chg if status in ("ok", "flat") else None)
    return out


def _bar_label(prev: float | None, cur: float, neg_word: str) -> tuple[str, str, str]:
    """(label, bar color, hover note) for one bar vs the prior period.

    Loss bars are red with no ▲; a near-zero prior base gives a neutral "n/m"; a change that
    rounds to 0.0% is neutral (no arrow); otherwise green ▲ / red ▼ with the signed %.
    """
    if prev is None:
        return "", (theme.RED if cur < 0 else theme.GRAY), ""
    if cur < 0:
        if prev >= 0:
            return "turned negative", theme.RED, "turned negative"
        word = f"{neg_word} · {'narrower' if cur > prev else 'wider'}"   # loss bar: no misleading ▲
        return word, theme.RED, word
    if prev < 0:
        return f"{theme.UP_ARROW} turned positive", theme.GREEN, "turned positive"
    chg, status = period_change(prev, cur)
    if status == "nm":
        return "n/m", theme.GRAY, "n/m (prior period near zero)"
    if status == "flat":
        return fmt_pct(0.0, 1), theme.GRAY, "flat (" + fmt_pct(0.0, 1) + ")"
    txt = fmt_pct(chg, 1, signed=True)
    return f"{theme.arrow(chg)} {txt}", (theme.GREEN if chg > 0 else theme.RED), txt


def growth_bars(periods: Sequence[str], values: Sequence[float | None], *, title: str,
                currency: str | None, height: int = 300, neg_word: str = "loss") -> go.Figure:
    """Bars per period colored by direction of change vs the prior period (▲/▼ labels).

    Negative values are red and labelled `neg_word` ("loss" for profits, "negative" for cash flow).
    Changes on a near-zero base (> core.trends.GROWTH_PCT_CAP) read "n/m" and a 0.0% change is
    neutral; both get a gray bar with no arrow.
    """
    div, word = money_unit(values)
    ys = [None if is_missing(v) else float(v) / div for v in values]
    labels, hovers, colors = [], [], []
    for i, v in enumerate(values):
        if is_missing(v):
            labels.append("N/A")
            hovers.append("N/A")
            colors.append(theme.GRAY)
            continue
        prev = None if i == 0 or is_missing(values[i - 1]) else float(values[i - 1])
        label, color, note = _bar_label(prev, float(v), neg_word)
        labels.append(label)
        colors.append(color)
        hovers.append(f"{fmt_big(v)} {currency or ''}" + (f" · YoY {note}" if note else ""))
    fig = go.Figure(go.Bar(
        x=list(periods), y=ys, marker=dict(color=colors, line_width=0), text=labels,
        textposition="outside", cliponaxis=False,
        # label text takes the bar's color so ▲/▼ always sit next to green/red (muted for neutral bars)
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


# Donut ring: a thicker ring (smaller hole) so horizontal % labels fit inside the slice instead of
# running over the ring edge (MSFT '37.2%' / '48.8%' were clipped at hole 0.62).
DONUT_HOLE = 0.52


def donut(labels: Sequence[str], values: Sequence[float], *, title: str, colors: Sequence[str],
          center: str, hover: Sequence[str], height: int = 300) -> go.Figure:
    """Parts-of-a-whole donut; `hover` carries pre-formatted amounts per slice."""
    fig = go.Figure(go.Pie(
        labels=list(labels), values=[max(float(v), 0.0) for v in values], hole=DONUT_HOLE, sort=False,
        marker=dict(colors=list(colors), line=dict(color=theme.PANEL, width=2)),
        texttemplate="%{percent:.1%}", textposition="inside", insidetextorientation="horizontal",
        textfont=dict(family=theme.FONT_MONO, size=10, color=theme.TEXT),
        customdata=list(hover), hovertemplate="%{label}: %{customdata} (%{percent:.1%})<extra></extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title),
                      hovermode="closest", margin=dict(t=48, b=10, l=16, r=16),
                      uniformtext=dict(minsize=9, mode="hide"),
                      legend=dict(orientation="h", y=-0.05, x=0.5, xanchor="center", yanchor="top"),
                      annotations=[dict(text=center, showarrow=False, x=0.5, y=0.5,
                                        font=dict(family=theme.FONT_MONO, size=12, color=theme.TEXT))])
    return fig


def bar_label(value: float | None) -> str:
    """Short money label for narrow bars: no decimals from 100 up ('183B', '-52.5B', '9.3B', '-196M')."""
    if is_missing(value):
        return "N/A"
    v = float(value)
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K"), (1.0, "")):
        if abs(v) >= div or div == 1.0:
            x = v / div
            dec = 0 if abs(x) >= 100 else 1
            return f"{x:.{dec}f}{suffix}"
    return str(v)


# A quiet flow (FX/other) smaller than this share of the peak running cash level has no bar label (hover only).
BRIDGE_TINY_STEP = 0.03


def cash_bridge(steps: Sequence[tuple[str, float | None]], *, start: tuple[str, float | None],
                end: tuple[str, float | None], title: str, currency: str | None,
                height: int = 300, quiet_steps: Sequence[str] = ("Other",)) -> go.Figure:
    """Waterfall from starting cash through each flow to ending cash (green in, red out).

    Six bars share a one-third-width chart, so bar labels are short (`bar_label`)
    and full values go in the hover; a `quiet_steps` flow (the FX/other plug) under BRIDGE_TINY_STEP of
    the peak cash level gets no bar label (it would sit on its neighbour's); the right margin leaves
    room for the 'End' label.
    """
    items = [start, *steps, end]
    div, word = money_unit([v for _, v in items])
    measures = ["absolute"] + ["relative"] * len(steps) + ["total"]
    ys = [0.0 if is_missing(v) else float(v) / div for _, v in items]
    level, peak = 0.0, 0.0   # largest running cash level: tiny steps next to it would only collide
    for (_, v), mz in zip(items, measures, strict=True):
        x = 0.0 if is_missing(v) else float(v)
        level = x if mz == "absolute" else (level + x if mz == "relative" else level)
        peak = max(peak, abs(level))
    texts = ["" if k in quiet_steps and mz == "relative" and not is_missing(v)
             and abs(float(v)) < BRIDGE_TINY_STEP * peak else bar_label(v)
             for (k, v), mz in zip(items, measures, strict=True)]
    fig = go.Figure(go.Waterfall(
        x=[k for k, _ in items], y=ys, measure=measures, text=texts,
        textposition="outside", textfont=dict(family=theme.FONT_MONO, size=9, color=theme.TEXT), cliponaxis=False,
        increasing=dict(marker=dict(color=theme.GREEN)), decreasing=dict(marker=dict(color=theme.RED)),
        totals=dict(marker=dict(color=theme.BLUE)), connector=dict(line=dict(color=theme.FAINT, width=1)),
        customdata=[f"{fmt_big(v)} {currency or ''}".strip() for _, v in items],
        hovertemplate="%{x}: %{customdata}<extra></extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title),
                      showlegend=False, hovermode="closest", margin=dict(t=48, r=24), bargap=0.12,
                      uniformtext=dict(minsize=8, mode="show"))
    fig.update_xaxes(tickangle=0, tickfont=dict(size=10))
    fig.update_yaxes(title_text=f"{currency or ''}, {word}".strip(", "))
    return fig
