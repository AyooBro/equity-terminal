"""Figures for the technicals & risk section (shared 'terminal' template).

Times are exchange-local naive with weekend/holiday rangebreaks (see ui.charts). All
series are precomputed in core.technicals / core.risk; this module only draws them.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from core.fmt import currency_symbol, fmt_pct, price_decimals
from ui import theme
from ui.charts import _local_naive, _rangebreaks

BAND_FILL = "rgba(123,139,168,0.13)"     # neutral gray Bollinger fill
ZONE_FILL = "rgba(123,139,168,0.07)"     # RSI 30–70 neutral zone


def _x(index: pd.Index) -> pd.DatetimeIndex:
    return _local_naive(pd.DatetimeIndex(index))


def _breaks(fig: go.Figure, index: pd.Index) -> None:
    breaks = _rangebreaks(pd.DatetimeIndex(index), "1d")
    if breaks:
        fig.update_xaxes(rangebreaks=breaks)


def _top_legend(height: int, right: int = 10) -> dict:
    """Title pinned to the top edge and a horizontal legend in its own band below it, above the
    plot area (pixel-based), so the legend never covers the lines."""
    return dict(title=dict(yref="container", y=1.0, yanchor="top", pad=dict(t=10)),
                legend=dict(orientation="h", yref="container", y=1.0 - 34 / height, yanchor="top",
                            x=0, xanchor="left"),
                margin=dict(t=64, r=right))


def right_margin(ind: pd.DataFrame) -> int:
    """Right margin (px) wide enough for the right-side price tick labels plus the 'Price (CCY)' title.

    Plotly keeps an axis title inside the margin, so a margin narrower than the widest tick label pushes
    the title on top of the labels. Width ~7 px per character of the widest '1,234.00' label (11 px mono)
    + standoff + the rotated title (~16 px)."""
    cols = [c for c in ("close", "bb_upper", "bb_lower", "sma50", "sma200") if c in ind]
    peak = float(ind[cols].abs().max().max()) if cols and len(ind) else 0.0
    chars = len(f"{peak:,.{price_decimals(None, price=peak)}f}") if peak == peak else 6   # NaN-safe
    return max(64, 7 * chars + 30)


def indicators_figure(ind: pd.DataFrame, *, symbol: str, currency: str | None, lookback: str) -> go.Figure:
    """4 stacked panels sharing x: price + Bollinger + SMA 50/200, volume + 20-day avg, RSI, MACD."""
    x = _x(ind.index)
    sym, unit = currency_symbol(currency), (f" ({currency})" if currency else "")
    fig = make_subplots(rows=4, cols=1, shared_xaxes=True, vertical_spacing=0.025,
                        row_heights=[0.46, 0.14, 0.18, 0.22])
    dec = price_decimals(symbol, price=ind["close"].max() if len(ind) else None)
    px_hover = sym + f"%{{y:,.{dec}f}}" + "<extra>%{fullData.name}</extra>"

    # Row 1: Bollinger band (upper invisible, lower fills up to it), mid dashed, close, SMAs
    fig.add_trace(go.Scatter(x=x, y=ind["bb_upper"], name="Bollinger upper", mode="lines",
                             line=dict(color=theme.GRAY, width=0.6), hovertemplate=px_hover,
                             legendgroup="bb", showlegend=False), row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=ind["bb_lower"], name="Bollinger (20, 2σ)", mode="lines",
                             line=dict(color=theme.GRAY, width=0.6), fill="tonexty", fillcolor=BAND_FILL,
                             hovertemplate=px_hover, legendgroup="bb"), row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=ind["bb_mid"], name="Bollinger mid (SMA 20)", mode="lines",
                             line=dict(color=theme.GRAY, width=1, dash="dash"), hovertemplate=px_hover,
                             legendgroup="bb", showlegend=False), row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=ind["close"], name="Close", mode="lines",
                             line=dict(color=theme.BLUE, width=1.8), hovertemplate=px_hover), row=1, col=1)
    for col, name, color in (("sma50", "SMA 50", theme.AMBER), ("sma200", "SMA 200", theme.VIOLET)):
        if ind[col].notna().any():
            fig.add_trace(go.Scatter(x=x, y=ind[col], name=name, mode="lines", line=dict(color=color, width=1.2),
                                     hovertemplate=px_hover), row=1, col=1)

    # Row 2: volume (neutral) + 20-day average
    fig.add_trace(go.Bar(x=x, y=ind["volume"], name="Volume", marker=dict(color=theme.VOLUME, line_width=0),
                         showlegend=False, hovertemplate="%{y:.3s}<extra>Volume</extra>"), row=2, col=1)
    fig.add_trace(go.Scatter(x=x, y=ind["vol_avg"], name="Vol 20-day avg", mode="lines",
                             line=dict(color=theme.AMBER, width=1), showlegend=False,
                             hovertemplate="%{y:.3s}<extra>Vol 20-day avg</extra>"), row=2, col=1)

    # Row 3: RSI with 70/30 guides and a faint neutral zone
    fig.add_hrect(y0=30, y1=70, fillcolor=ZONE_FILL, line_width=0, row=3, col=1)
    for lvl in (70, 30):
        fig.add_hline(y=lvl, line=dict(color=theme.FAINT, width=1, dash="dash"), row=3, col=1)
    fig.add_trace(go.Scatter(x=x, y=ind["rsi"], name="RSI 14", mode="lines", line=dict(color=theme.BLUE, width=1.4),
                             showlegend=False, hovertemplate="%{y:.1f}<extra>RSI 14</extra>"), row=3, col=1)

    # Row 4: MACD histogram (signed momentum: green ▲ / red ▼), MACD and signal lines
    hist = ind["hist"]
    colors = [theme.GREEN if v >= 0 else theme.RED for v in hist.fillna(0)]
    arrows = [theme.UP_ARROW if v >= 0 else theme.DOWN_ARROW for v in hist.fillna(0)]
    fig.add_trace(go.Bar(x=x, y=hist, name="Histogram", marker=dict(color=colors, line_width=0), customdata=arrows,
                         showlegend=False, hovertemplate="%{customdata} %{y:+.3f}<extra>MACD − signal</extra>"),
                  row=4, col=1)
    fig.add_trace(go.Scatter(x=x, y=ind["macd"], name="MACD (12, 26)", mode="lines",
                             line=dict(color=theme.BLUE, width=1.3), showlegend=False,
                             hovertemplate="%{y:.3f}<extra>MACD</extra>"), row=4, col=1)
    fig.add_trace(go.Scatter(x=x, y=ind["signal"], name="Signal (9)", mode="lines",
                             line=dict(color=theme.AMBER, width=1.1), showlegend=False,
                             hovertemplate="%{y:.3f}<extra>Signal</extra>"), row=4, col=1)

    fig.update_layout(template=theme.TEMPLATE_NAME, height=780, bargap=0.1,
                      **_top_legend(780, right=right_margin(ind)))
    fig.update_layout(title_text=f"{symbol} · Technical indicators · {lookback} · daily")
    fig.update_yaxes(automargin=True, title_standoff=6)   # wide MACD ticks (e.g. -10) must not clip the titles
    fig.update_yaxes(title_text=f"Price{unit}", tickformat=f",.{dec}f", side="right", row=1, col=1)
    fig.update_yaxes(title_text="Volume", tickformat=".2s", side="right", row=2, col=1)
    fig.update_yaxes(title_text="RSI (0–100)", range=[0, 100], tickvals=[30, 50, 70], side="right", row=3, col=1)
    fig.update_yaxes(title_text=f"MACD{unit}", side="right", row=4, col=1)
    _breaks(fig, ind.index)
    return fig


def drawdown_figure(dd: pd.Series, *, trough: pd.Timestamp | None, max_dd: float | None, symbol: str,
                    window: str) -> go.Figure:
    """Red area from 0 down to the drawdown (%), with the deepest point marked."""
    x = _x(dd.index)
    pct = dd * 100
    marks = [theme.arrow(round(float(v), 1)) for v in pct]   # FLAT_MARK at running peaks, never "▼ 0.0%"
    fig = go.Figure(go.Scatter(x=x, y=pct, name="Drawdown", mode="lines", fill="tozeroy",
                               fillcolor=theme.RED_FILL, line=dict(color=theme.RED, width=1.2), customdata=marks,
                               hovertemplate="%{customdata} %{y:.1f}%<extra>from peak</extra>"))
    if trough is not None and max_dd is not None and max_dd < 0:
        tx = _x(pd.DatetimeIndex([trough]))[0]
        fig.add_trace(go.Scatter(x=[tx], y=[max_dd * 100], mode="markers+text", name="Max drawdown",
                                 marker=dict(color=theme.RED, size=8), textposition="bottom center",
                                 text=[f"{theme.DOWN_ARROW} {fmt_pct(max_dd, 1)}"],
                                 textfont=dict(family=theme.FONT_MONO, size=11, color=theme.RED),
                                 hovertemplate="%{x|%Y-%m-%d}: %{y:.1f}%<extra>max drawdown</extra>"))
    lo = min(float(dd.min()) * 100 if len(dd) else 0.0, 0.0)
    fig.add_hline(y=0, line=dict(color=theme.FAINT, width=1))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=320, showlegend=False, margin=dict(t=48),
                      title=dict(text=f"{symbol} · Drawdown from running peak · {window}"))
    fig.update_yaxes(title_text="Drawdown from peak (%)", ticksuffix="%", range=[lo * 1.15 - 1, 2])
    _breaks(fig, dd.index)
    return fig


def rolling_vol_figure(vol: pd.Series, bench_vol: pd.Series | None, *, symbol: str, window: str) -> go.Figure:
    """Rolling 1-year annualized volatility (neutral lines), optionally vs the S&P 500."""
    fig = go.Figure(go.Scatter(x=_x(vol.index), y=vol * 100, name=symbol, mode="lines",
                               line=dict(color=theme.BLUE, width=1.6),
                               hovertemplate="%{y:.1f}%<extra>" + symbol + "</extra>"))
    if bench_vol is not None and not bench_vol.dropna().empty:
        fig.add_trace(go.Scatter(x=_x(bench_vol.index), y=bench_vol * 100, name="S&P 500", mode="lines",
                                 line=dict(color=theme.AMBER, width=1.2),
                                 hovertemplate="%{y:.1f}%<extra>S&P 500</extra>"))
    fig.update_layout(template=theme.TEMPLATE_NAME, height=320, **_top_legend(320))
    fig.update_layout(title_text=f"{symbol} · Rolling 1-year volatility · {window}")
    fig.update_yaxes(title_text="Annualized volatility (%)", ticksuffix="%", rangemode="tozero")
    _breaks(fig, vol.index)
    return fig
