"""Every Plotly figure in the app. Figures use the shared 'terminal' template."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from core.fmt import currency_symbol, price_decimals
from core.prices import missing_weekdays, session_hours
from ui import theme

_INTERVAL_MINUTES = {"5m": 5, "15m": 15, "30m": 30, "60m": 60, "1h": 60}


def _local_naive(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Plotly ignores tz offsets; plot exchange-local wall-clock time instead."""
    return index.tz_localize(None) if index.tz is not None else index


def _rangebreaks(index: pd.DatetimeIndex, interval: str) -> list[dict]:
    """Hide weekends, exchange holidays and (intraday) overnight hours."""
    if interval in ("1wk", "1mo") or len(index) < 2:
        return []
    breaks: list[dict] = [dict(bounds=["sat", "mon"])]
    holidays = missing_weekdays(index)
    if holidays:
        breaks.append(dict(values=holidays))
    minutes = _INTERVAL_MINUTES.get(interval)
    if minutes:
        hours = session_hours(index, minutes)
        if hours:
            breaks.append(dict(bounds=[hours[1], hours[0]], pattern="hour"))
    return breaks


def price_chart(
    df: pd.DataFrame,
    *,
    symbol: str,
    currency: str | None,
    interval: str,
    range_label: str,
    mode: str = "candle",
    sma_lines: dict[str, pd.Series] | None = None,
    compare: pd.DataFrame | None = None,
    compare_label: str = "S&P 500",
) -> go.Figure:
    """Price (candles or line) with volume underneath.

    If `compare` (columns a, b rebased to 100) is given, the top panel shows both
    rebased lines instead of raw prices.
    """
    x = _local_naive(df.index)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.76, 0.24],
                        vertical_spacing=0.03)
    cur = currency or ""
    sym = currency_symbol(currency)
    dec = price_decimals(symbol, price=df["close"].max() if len(df) else None)

    if compare is not None and not compare.empty:
        cx = _local_naive(pd.DatetimeIndex(compare.index))
        fig.add_trace(go.Scatter(x=cx, y=compare["a"], name=symbol, mode="lines",
                                 line=dict(color=theme.BLUE, width=1.8),
                                 hovertemplate="%{y:.1f}<extra>" + symbol + "</extra>"), row=1, col=1)
        fig.add_trace(go.Scatter(x=cx, y=compare["b"], name=compare_label, mode="lines",
                                 line=dict(color=theme.AMBER, width=1.4),
                                 hovertemplate="%{y:.1f}<extra>" + compare_label + "</extra>"), row=1, col=1)
        fig.add_hline(y=100, line=dict(color=theme.FAINT, width=1, dash="dot"), row=1, col=1)
        y_title = "Rebased (start = 100)"
    elif mode == "candle":
        fig.add_trace(go.Candlestick(
            x=x, open=df["open"], high=df["high"], low=df["low"], close=df["close"], name=symbol,
            increasing=dict(line=dict(color=theme.GREEN, width=1), fillcolor=theme.GREEN),
            decreasing=dict(line=dict(color=theme.RED, width=1), fillcolor=theme.RED),
            showlegend=False), row=1, col=1)
        y_title = f"Price ({cur})"
    else:
        fig.add_trace(go.Scatter(x=x, y=df["close"], name=symbol, mode="lines",
                                 line=dict(color=theme.BLUE, width=1.8),
                                 hovertemplate=sym + "%{y:,." + str(dec) + "f}<extra>Close</extra>"), row=1, col=1)
        y_title = f"Price ({cur})"

    if compare is None or compare.empty:
        sma_colors = [theme.AMBER, theme.VIOLET]
        for (name, series), color in zip((sma_lines or {}).items(), sma_colors, strict=False):
            if series.notna().any():
                fig.add_trace(go.Scatter(x=x, y=series.values, name=name, mode="lines",
                                         line=dict(color=color, width=1.2),
                                         hovertemplate=sym + "%{y:,." + str(dec) + "f}<extra>" + name + "</extra>"),
                              row=1, col=1)

    fig.add_trace(go.Bar(x=x, y=df["volume"], name="Volume", marker=dict(color=theme.VOLUME, line_width=0),
                         showlegend=False, hovertemplate="%{y:.3s}<extra>Volume</extra>"), row=2, col=1)

    bar_name = {"5m": "5-min", "15m": "15-min", "60m": "hourly", "1d": "daily",
                "1wk": "weekly", "1mo": "monthly"}.get(interval, interval)
    fig.update_layout(
        template=theme.TEMPLATE_NAME, height=540,
        title=dict(text=f"{symbol} · {range_label} · {bar_name} bars"),
        xaxis_rangeslider_visible=False, bargap=0.15,
        # Inside the plot, top-left, so the hover toolbar (top-right) never covers it.
        legend=dict(x=0.01, y=0.99, xanchor="left", yanchor="top", orientation="h",
                    bgcolor="rgba(19,24,35,0.7)"),
    )
    fig.update_yaxes(title_text=y_title, tickformat=f",.{dec}f" if compare is None else ",.0f",
                     side="right", row=1, col=1)
    fig.update_yaxes(title_text="Volume", tickformat=".2s", side="right", row=2, col=1)
    breaks = _rangebreaks(df.index, interval)
    if breaks:
        fig.update_xaxes(rangebreaks=breaks)
    return fig
