"""Valuation figures: DCF bridge, projected FCF, sensitivity heatmaps, comps bars, football field.

Color rules: value added = green, deducted = red, subtotals blue (bridge); actual vs projected
cash flow = gray vs blue, negative bars red; heatmap cells green above / red below the
current price with ▲/▼ in the text; comps and football-field ranges are neutral.
"""
from __future__ import annotations

import re
from typing import Sequence

import plotly.graph_objects as go

from core.fmt import fmt_big, fmt_price, is_missing
from core.football import Bar
from ui import theme
from ui.fin_charts import money_unit

_GROUP_COLORS = {"DCF": theme.BLUE, "Comps": theme.VIOLET, "Analysts": theme.AMBER, "Market": theme.GRAY}


def bridge(items: Sequence[tuple[str, float | None, str]], *, title: str, currency: str | None,
           height: int = 320) -> go.Figure:
    """Waterfall; items = (label, value, 'relative' | 'total'). Additions green, deductions red, totals blue."""
    div, word = money_unit([v for _, v, _ in items])
    fig = go.Figure(go.Waterfall(
        x=[k if "<br>" in k else k.replace(" ", "<br>", 1) for k, _, _ in items],   # 'Net debt' → two lines
        measure=[m for _, _, m in items],
        y=[0.0 if is_missing(v) else float(v) / div for _, v, _ in items],
        text=[fmt_big(v, decimals=1) for _, v, _ in items], textposition="outside", cliponaxis=False,
        textfont=dict(family=theme.FONT_MONO, size=11, color=theme.TEXT),
        increasing=dict(marker=dict(color=theme.GREEN)), decreasing=dict(marker=dict(color=theme.RED)),
        totals=dict(marker=dict(color=theme.BLUE)), connector=dict(line=dict(color=theme.FAINT, width=1)),
        hovertemplate="%{x}: %{text}<extra></extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title), showlegend=False,
                      hovermode="closest", margin=dict(t=48), uniformtext=dict(minsize=10, mode="show"))
    fig.update_xaxes(tickangle=0, tickfont=dict(size=9))
    fig.update_yaxes(title_text=f"{currency or ''}, {word}".strip(", "))
    return fig


def short_year(label: str) -> str:
    """'FY2023' -> 'FY23', '2027E' -> '27E' so nine year labels fit a half-width chart without rotating."""
    m = re.fullmatch(r"(FY)?\d{2}(\d{2})(E?)", label)
    return f"{m.group(1) or ''}{m.group(2)}{m.group(3)}" if m else label


def fcf_bars(hist_labels: Sequence[str], hist: Sequence[float | None], proj_labels: Sequence[str],
             proj: Sequence[float], pv: Sequence[float], *, title: str, currency: str | None,
             height: int = 340) -> go.Figure:
    """Actual FCFF (hatched gray) and projected FCFF (blue) bars, negatives red; PV of each projection as a line.

    The bars are colored per value, so their legend entries come from dummy key traces; the legend sits
    in its own band between the title and the plot.
    """
    div, word = money_unit(list(hist) + list(proj))
    fig = go.Figure()
    hatch = dict(shape="/", fgcolor=theme.PANEL, size=6)
    for labels, vals, color, name in ((hist_labels, hist, theme.GRAY, "Actual FCFF"),
                                      (proj_labels, proj, theme.BLUE, "Projected FCFF")):
        ys = [None if is_missing(v) else float(v) / div for v in vals]
        actual = color == theme.GRAY   # actual bars are drawn lighter so a red (negative) bar still reads as actual
        fig.add_trace(go.Bar(x=[short_year(x) for x in labels], y=ys, name=name, showlegend=False,
                             marker=dict(color=[theme.RED if (y or 0) < 0 else color for y in ys],
                                         opacity=0.55 if actual else 1.0,
                                         pattern=hatch if actual else dict(shape="")),
                             text=[fmt_big(v, decimals=1) for v in vals], textposition="outside", cliponaxis=False,
                             textfont=dict(family=theme.FONT_MONO, size=10, color=theme.MUTED),
                             hovertemplate="%{x}: %{text}<extra>" + name + "</extra>"))
    # explicit bgcolor: without it the legend draws the hatch on a transparent swatch (invisible on the panel)
    for name, color, pattern in (("Actual", theme.GRAY, dict(shape="/", fgcolor=theme.PANEL, bgcolor=theme.GRAY,
                                                              size=5, solidity=0.25, fillmode="replace")),
                                 ("Projected", theme.BLUE, dict(shape=""))):   # legend keys only
        fig.add_trace(go.Bar(x=[None], y=[None], name=f"{name} FCFF", marker=dict(color=color, pattern=pattern),
                             hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[short_year(x) for x in proj_labels], y=[float(v) / div for v in pv],
                             name="Present value", mode="lines+markers",
                             line=dict(color=theme.AMBER, width=1.6, dash="dot"),
                             marker=dict(size=6), customdata=[fmt_big(v, decimals=1) for v in pv],
                             hovertemplate="%{x}: PV %{customdata}<extra></extra>"))
    fig.add_hline(y=0, line=dict(color=theme.FAINT, width=1))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title, y=0.97, yanchor="top"),
                      hovermode="closest", margin=dict(t=78), bargap=0.25, showlegend=True,
                      legend=dict(orientation="h", x=0, xanchor="left", y=1.02, yanchor="bottom",
                                  font=dict(size=10), itemwidth=30, traceorder="normal"))
    fig.update_xaxes(type="category", tickangle=0, tickfont=dict(size=10))
    fig.update_yaxes(title_text=f"{currency or ''}, {word}".strip(", "))
    return fig


def sens_heatmap(prices: Sequence[Sequence[float | None]], row_labels: Sequence[str], col_labels: Sequence[str], *,
                 price: float | None, currency: str | None, title: str, x_title: str, y_title: str,
                 base: tuple[int, int] | None = None, height: int = 300) -> go.Figure:
    """Fair value per share; cells green above / red below the current price (▲/▼ in the text)."""
    z, text, hover = [], [], []
    for r_lab, line in zip(row_labels, prices, strict=True):
        zr, tr, hr = [], [], []
        for c_lab, v in zip(col_labels, line, strict=True):
            if v is None or v <= 0 or not price:
                zr.append(None)
                tr.append("n/m")
                hr.append(f"{y_title} {r_lab} · {x_title} {c_lab}: not meaningful")
                continue
            up = v / price - 1
            zr.append(max(min(up, 0.5), -0.5))
            tr.append(f"{theme.arrow(up)} {fmt_price(v, currency, 0 if v >= 1000 else 2)}")
            hr.append(f"{y_title} {r_lab} · {x_title} {c_lab}: {fmt_price(v, currency)} ({up:+.1%} vs price)")
        z.append(zr)
        text.append(tr)
        hover.append(hr)
    fig = go.Figure(go.Heatmap(
        z=z, x=list(col_labels), y=list(row_labels), text=text, customdata=hover, texttemplate="%{text}",
        textfont=dict(family=theme.FONT_MONO, size=11, color=theme.TEXT), zmin=-0.5, zmax=0.5, zmid=0,
        colorscale=[[0, theme.RED], [0.5, theme.PANEL_2], [1, theme.GREEN]], showscale=False, xgap=2, ygap=2,
        hovertemplate="%{customdata}<extra></extra>"))
    if base is not None:
        r, c = base
        fig.add_shape(type="rect", x0=c - 0.5, x1=c + 0.5, y0=r - 0.5, y1=r + 0.5,
                      line=dict(color=theme.AMBER, width=2))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height, title=dict(text=title), hovermode="closest",
                      margin=dict(t=48))
    fig.update_xaxes(title_text=x_title, type="category", showspikes=False, showgrid=False)
    fig.update_yaxes(title_text=y_title, type="category", autorange="reversed", showspikes=False, showgrid=False)
    return fig


def comps_bar(names: Sequence[str], values: Sequence[float | None], *, target: str, median: float | None,
              kind: str, title: str, height: int = 260, cap: float | None = None) -> go.Figure:
    """Horizontal bars per company (target blue, peers gray) with the peer median as a dashed line.

    Value labels are annotations with a panel-colored background drawn over the median line, so the
    line breaks around a label instead of striking through it. Values above `cap` (implausible multiples,
    peers.OUTLIER_CAPS) are drawn as hatched bars clipped just past the largest plausible value, labelled with
    their real value; a peer's gets "†" (excluded from the median).
    """
    pct = kind == "pct"
    pts = sorted([(n, float(v)) for n, v in zip(names, values, strict=True) if not is_missing(v)],
                 key=lambda p: p[1])
    real = [v * 100 if pct else v for _, v in pts]
    fmt = (lambda x: f"{x:.1f}%") if pct else (lambda x: f"{x:,.1f}x")
    m = None if median is None else (median * 100 if pct else median)
    over = [cap is not None and x > cap for x in real]
    clip_at = None
    if any(over):
        base = max([x for x, o in zip(real, over, strict=True) if not o] + ([m] if m is not None else []) + [0.0])
        clip_at = min(cap, base * 1.3) if base > 0 else cap
    xs = [clip_at if o else x for x, o in zip(real, over, strict=True)]
    labels = [fmt(x) + (" †" if o and n != target else "") for (n, _), x, o in zip(pts, real, over, strict=True)]
    hovers = [fmt(x) + (" (off the scale; excluded from the peer median as an outlier)" if o and n != target
                        else " (off the scale)" if o else "") for (n, _), x, o in zip(pts, real, over, strict=True)]
    fig = go.Figure(go.Bar(
        y=[n for n, _ in pts], x=xs, orientation="h",
        marker=dict(color=[theme.BLUE if n == target else theme.GRAY for n, _ in pts],
                    line=dict(color=[theme.TEXT if n == target else theme.GRAY for n, _ in pts], width=1),
                    pattern=dict(shape=["/" if o else "" for o in over], fgcolor=theme.PANEL)),
        customdata=hovers, hovertemplate="%{y}: %{customdata}<extra></extra>"))
    for (n, _), x, text in zip(pts, xs, labels, strict=True):
        fig.add_annotation(x=x, y=n, text=text, showarrow=False, xanchor="left" if x >= 0 else "right",
                           xshift=2 if x >= 0 else -2, bgcolor=theme.PANEL, borderpad=2,
                           font=dict(family=theme.FONT_MONO, size=10, color=theme.MUTED))
    if m is not None:
        fig.add_vline(x=m, line=dict(color=theme.AMBER, width=1.5, dash="dash"),   # above bars, under labels
                      annotation=dict(text=f"median {fmt(m)}", font=dict(color=theme.AMBER, size=10),
                                      yanchor="bottom"), annotation_position="top")
    if xs:   # room for the labels: annotations do not widen the autorange
        lo, hi = min(xs + [0.0] + ([m] if m is not None else [])), max(xs + [0.0] + ([m] if m is not None else []))
        span = (hi - lo) or 1.0
        fig.update_xaxes(range=[lo - (0.3 * span if lo < 0 else 0), hi + (0.3 * span if hi > 0 else 0)])
    fig.update_layout(template=theme.TEMPLATE_NAME, height=max(height, 150 + 26 * len(names)), title=dict(text=title),
                      hovermode="closest", showlegend=False, margin=dict(t=48, r=16, l=64))
    fig.update_xaxes(title_text="% " if pct else "multiple (x)", showspikes=False)
    fig.update_yaxes(showspikes=False, tickfont=dict(family=theme.FONT_MONO, size=10,
                                                     color=theme.MUTED))
    return fig


def _label_margin(labels: Sequence[str]) -> int:
    """Left margin (px) that fits the longest row label in the 11 px mono tick font (~7 px per char).

    Plotly's automargin measures before the web font loads, which clipped 'Comps · EV/EBITDA'.
    """
    return 24 + 7 * max((len(x) for x in labels), default=0)


def football_field(bars: Sequence[Bar], *, price: float | None, currency: str | None, title: str,
                   height: int | None = None) -> go.Figure:
    """Horizontal low–high ranges per method, midpoint marker, current price as a vertical line."""
    labels = [b.label for b in bars]
    fig = go.Figure(go.Bar(
        y=labels, x=[b.high - b.low for b in bars], base=[b.low for b in bars], orientation="h",
        marker=dict(color=[_GROUP_COLORS.get(b.group, theme.GRAY) for b in bars], opacity=0.85),
        customdata=[f"{fmt_price(b.low, currency)} – {fmt_price(b.high, currency)}"
                    + (f" (mid {fmt_price(b.mid, currency)})" if b.mid else "") + (f"<br>{b.note}" if b.note else "")
                    for b in bars],
        hovertemplate="%{y}: %{customdata}<extra></extra>", width=0.55))
    mids = [(b.label, b.mid) for b in bars if b.mid is not None]
    if mids:
        fig.add_trace(go.Scatter(y=[m[0] for m in mids], x=[m[1] for m in mids], mode="markers",
                                 marker=dict(symbol="line-ns", size=18, line=dict(width=3, color=theme.TEXT)),
                                 hoverinfo="skip"))
    if price:
        ups = [None if b.mid is None else b.mid / price - 1 for b in bars]
        for b, u in zip(bars, ups, strict=True):   # backed labels: the price line breaks around them
            if u is not None:
                fig.add_annotation(x=b.high, y=b.label, text=f"{theme.arrow(u)} {u:+.0%}", showarrow=False,
                                   xanchor="left", xshift=6, bgcolor=theme.PANEL, borderpad=2,
                                   font=dict(family=theme.FONT_MONO, size=11, color=theme.signed_color(u)))
        fig.add_vline(x=price, line=dict(color=theme.TEXT, width=1.5, dash="dash"),
                      annotation=dict(text=f"Price {fmt_price(price, currency)}", font=dict(size=11, color=theme.TEXT),
                                      yshift=8, xanchor="left"), annotation_position="top right")
    hi = max([b.high for b in bars] + [price or 0])
    fig.update_layout(template=theme.TEMPLATE_NAME, height=height or 90 + 46 * len(bars), title=dict(text=title),
                      hovermode="closest", showlegend=False, margin=dict(t=64, r=20, l=_label_margin(labels)))
    fig.update_xaxes(title_text=f"{currency or ''} per share".strip(), range=[0, hi * 1.15], showspikes=False)
    fig.update_yaxes(autorange="reversed", showspikes=False, automargin=True, ticksuffix="  ")
    return fig
