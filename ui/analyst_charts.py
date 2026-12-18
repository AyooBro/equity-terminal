"""Figures for the analyst-consensus section (shared 'terminal' template).

Recommendation colors follow the buy/sell rule: buys green, sells red, hold neutral gray;
the lighter shade marks the non-"strong" grade. Price-target chart is neutral throughout.
"""
from __future__ import annotations

import plotly.graph_objects as go

from core.analyst import GRADE_LABELS, GRADES, RecMonth
from core.fmt import currency_symbol, fmt_price
from ui import theme

GRADE_COLORS = {
    "strongBuy": theme.GREEN,
    "buy": "rgba(46,189,133,0.55)",      # theme.GREEN at 55% opacity
    "hold": theme.GRAY,
    "sell": "rgba(246,70,93,0.55)",      # theme.RED at 55% opacity
    "strongSell": theme.RED,
}
HEADER_PX = 34      # title band height (px) at the top of the figure
TOP_MARGIN = 92     # title band + room for a legend that wraps to two lines


def _header(title: str, height: int, **legend: object) -> dict:
    """Title pinned to the top edge and a legend in its own band below it (pixel-based, so a
    wrapped legend never runs into the title or the plot)."""
    return dict(
        title=dict(text=title, yref="container", y=1.0, yanchor="top", pad=dict(t=10)),
        legend=dict(orientation="h", yref="container", y=1.0 - HEADER_PX / height, yanchor="top",
                    x=0, xanchor="left", **legend),
        margin=dict(t=TOP_MARGIN, l=10, r=10, b=10))


def distribution_chart(months: list[RecMonth], *, title: str, height: int = 300) -> go.Figure:
    """Horizontal stacked bar per month (Now on top), counts per grade, legend buy -> sell."""
    labels = [m.label for m in months]
    fig = go.Figure()
    for g in GRADES:
        counts = [m.counts.get(g, 0) for m in months]
        shares = [f"{c / m.total:.0%}" if m.total else "N/A" for c, m in zip(counts, months, strict=False)]
        fig.add_trace(go.Bar(
            y=labels, x=counts, name=GRADE_LABELS[g], orientation="h",
            marker=dict(color=GRADE_COLORS[g], line=dict(color=theme.PANEL, width=1)),
            text=[str(c) if c else "" for c in counts], textposition="inside", insidetextanchor="middle",
            textfont=dict(family=theme.FONT_MONO, size=11, color=theme.TEXT),
            customdata=shares,
            hovertemplate="%{y} · " + GRADE_LABELS[g] + ": %{x} analysts (%{customdata})<extra></extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, barmode="stack", hovermode="closest",
                      bargap=0.3, **_header(title, height, traceorder="normal"))
    fig.update_yaxes(type="category", categoryorder="array", categoryarray=list(reversed(labels)),
                     showspikes=False)
    fig.update_xaxes(title_text="Number of analysts", showspikes=False, rangemode="tozero")
    return fig


def target_chart(targets: dict[str, float | None], price: float | None, currency: str | None, *,
                 title: str, height: int = 300) -> go.Figure:
    """Low-high range bar with mean/median markers and a dashed line at the current price."""
    low, high = targets.get("low"), targets.get("high")
    mean, median = targets.get("mean"), targets.get("median")
    sym = currency_symbol(currency)
    fig = go.Figure()
    y = ["Targets"]
    if low is not None and high is not None:
        fig.add_trace(go.Bar(
            y=y, x=[max(high - low, 0.0)], base=[low], orientation="h", name="Low–high range",
            marker=dict(color=theme.BLUE_SOFT, line=dict(color=theme.BLUE, width=1)), width=0.35,
            hovertemplate=f"Range: {fmt_price(low, currency)} – {fmt_price(high, currency)}<extra></extra>"))
    ends = [(n, v) for n, v in (("Low", low), ("High", high)) if v is not None]
    if ends:
        labels = [f"{n} {fmt_price(v, currency)}" for n, v in ends]
        fig.add_trace(go.Scatter(
            y=y * len(ends), x=[v for _, v in ends], mode="markers", name="Low / high",
            marker=dict(symbol="line-ns", size=22, line=dict(color=theme.BLUE, width=2)), customdata=labels,
            showlegend=False, hovertemplate="%{customdata}<extra></extra>"))
        for (n, v), text in zip(ends, labels, strict=True):
            # Annotations sit above shapes; the opaque box keeps the dashed price line from crossing the text.
            fig.add_annotation(x=v, y=0, yref="y", text=text, showarrow=False, yshift=-20,
                               xanchor="left" if n == "Low" else "right", bgcolor=theme.PANEL, borderpad=1,
                               font=dict(family=theme.FONT_MONO, size=10, color=theme.MUTED))
    # Median = open ring, mean = smaller filled diamond: both stay visible when the two targets coincide.
    for name, val, marker in (("Median", median, dict(symbol="circle-open", size=18, color=theme.VIOLET,
                                                        line=dict(color=theme.VIOLET, width=2))),
                              ("Mean", mean, dict(symbol="diamond", size=11, color=theme.AMBER,
                                                  line=dict(color=theme.PANEL, width=1)))):
        if val is None:
            continue
        fig.add_trace(go.Scatter(
            y=y, x=[val], mode="markers", name=f"{name} {fmt_price(val, currency)}", marker=marker,
            hovertemplate=f"{name} target: {fmt_price(val, currency)}<extra></extra>"))
    pts = [v for v in (low, high, mean, median, price) if v is not None]
    lo, hi = (min(pts), max(pts)) if pts else (None, None)
    if price is not None:
        # Label inside the plot, on the side of the line with more room, so it never meets the legend.
        right_half = lo is not None and hi is not None and hi > lo and price > (lo + hi) / 2
        fig.add_vline(x=price, line=dict(color=theme.TEXT, width=1.4, dash="dash"),
                      annotation=dict(text=f"Price {fmt_price(price, currency)}", font=dict(
                          family=theme.FONT_MONO, size=11, color=theme.TEXT), yanchor="top"),
                      annotation_position="top left" if right_half else "top right")
    if lo is not None and hi is not None:
        pad = 0.08 * ((hi - lo) or abs(hi) or 1.0)
        fig.update_xaxes(range=[lo - pad, hi + pad])
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, hovermode="closest", **_header(title, height))
    fig.update_xaxes(title_text=f"Price ({currency or 'N/A'})", tickprefix=sym if len(sym) == 1 else "",
                     showspikes=False)
    fig.update_yaxes(showticklabels=False, showspikes=False, showgrid=False)
    return fig
