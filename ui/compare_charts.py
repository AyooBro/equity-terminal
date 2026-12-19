"""Figures for compare mode: rebased performance lines and the factor-score radar (neutral colors only)."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from core.compare import FACTORS
from ui import theme

PERF_HEIGHT = 400
RADAR_HEIGHT = 420


def _rgba(hex_color: str, alpha: float) -> str:
    """'#4C9AFF' -> 'rgba(76,154,255,0.15)' (translucent fill of an existing theme color)."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def color_for(i: int) -> str:
    """Neutral series color for the i-th ticker (never green/red)."""
    return theme.NEUTRAL_SERIES[i % len(theme.NEUTRAL_SERIES)]


def _top_legend(height: int) -> dict:
    """Title at the top edge, legend in its own band below it and above the plot."""
    return dict(title=dict(yref="container", y=1.0, yanchor="top", pad=dict(t=10)),
                legend=dict(orientation="h", yref="container", y=1.0 - 34 / height, yanchor="top",
                            x=0, xanchor="left"),
                margin=dict(t=72, r=16))


def perf_chart(frame: pd.DataFrame, currencies: dict[str, str | None]) -> go.Figure:
    """One line per ticker rebased to 100 at the common start, with a dashed 100 baseline."""
    fig = go.Figure()
    for i, sym in enumerate(frame.columns):
        s = frame[sym].dropna()
        ccy = currencies.get(sym) or ""
        name = f"{sym} ({ccy})" if ccy else str(sym)
        fig.add_trace(go.Scatter(x=s.index, y=s.values, mode="lines", name=name,
                                 line=dict(color=color_for(i), width=1.6),
                                 hovertemplate="%{y:.1f}<extra>" + name + "</extra>"))
    fig.add_hline(y=100, line=dict(color=theme.FAINT, width=1, dash="dash"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=PERF_HEIGHT,
                      **_top_legend(PERF_HEIGHT))
    fig.update_layout(title_text="Performance rebased to 100 (local currency)")
    fig.update_yaxes(title_text="Index (start = 100)")
    fig.update_xaxes(title_text=None)
    return fig


def radar(score_map: dict[str, dict[str, float | None]]) -> go.Figure:
    """Scatterpolar per ticker over the factors (0–100). Missing factors plot at 0 and hover 'N/A'."""
    labels = [f.capitalize() for f in FACTORS]
    fig = go.Figure()
    for i, (sym, sc) in enumerate(score_map.items()):
        vals = [sc.get(f) for f in FACTORS]
        r = [0.0 if v is None else float(v) for v in vals]
        txt = ["N/A" if v is None else f"{v:.0f}" for v in vals]
        color = color_for(i)
        fig.add_trace(go.Scatterpolar(
            r=r + r[:1], theta=labels + labels[:1], text=txt + txt[:1], name=str(sym), mode="lines+markers",
            fill="toself", fillcolor=_rgba(color, 0.12), line=dict(color=color, width=1.6),
            marker=dict(size=5, color=color),
            hovertemplate="%{theta}: %{text}<extra>" + str(sym) + "</extra>"))
    axis_font = dict(family=theme.FONT_MONO, size=10, color=theme.MUTED)
    fig.update_layout(
        template=theme.TEMPLATE_NAME, height=RADAR_HEIGHT, hovermode="closest",
        **_top_legend(RADAR_HEIGHT),
        polar=dict(bgcolor=theme.PANEL,
                   radialaxis=dict(range=[0, 100], tickvals=[0, 25, 50, 75, 100], gridcolor=theme.GRID,
                                   linecolor=theme.BORDER, tickfont=axis_font, angle=90),
                   angularaxis=dict(gridcolor=theme.GRID, linecolor=theme.BORDER,
                                    tickfont=dict(size=12, color=theme.TEXT), direction="clockwise")))
    # Room around the polar area for the angular labels: the bottom one ("Profitability") sat in the
    # template's 10 px bottom margin and was clipped; left/right labels need room for their width too.
    fig.update_layout(title_text="Factor scores (0–100, higher = better)", margin=dict(t=88, b=40, l=70, r=70))
    return fig
