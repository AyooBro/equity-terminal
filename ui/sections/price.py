"""Section 3: price chart (candles/line, volume, ranges, SMA 50/200, S&P 500 overlay)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.data import BENCHMARK, get_history
from core.fmt import fmt_pct, price_decimals
from core.models import CompanyProfile
from core.prices import DEFAULT_RANGE, RANGES, align_for_compare, auto_bar, period_return, slice_daily
from core.technicals import align_to, sma
from ui import charts
from ui.widgets import caption, esc, html_block, section_header, skeleton

SMA_WINDOWS = (50, 200)


def _load(symbol: str, range_key: str) -> tuple[pd.DataFrame, str, pd.DataFrame, str | None]:
    """Returns (bars for the range, interval, full daily history, error)."""
    spec = RANGES[range_key]
    daily_res = get_history(symbol, "max", "1d")
    daily = daily_res.value.df if daily_res.ok and daily_res.value else pd.DataFrame()
    if spec.source == "intraday":
        res = get_history(symbol, spec.period or "1d", spec.interval)
        if not res.ok or res.value is None:
            return pd.DataFrame(), spec.interval, daily, res.error
        return res.value.df, spec.interval, daily, None
    if daily.empty:
        return daily, "1d", daily, daily_res.error or "no price history"
    bars, interval = auto_bar(slice_daily(daily, spec.months))
    return bars, interval, daily, None


def _benchmark(range_key: str) -> pd.Series:
    """S&P 500 closes for the range (intraday bars for 1D/5D, else the full daily history)."""
    spec = RANGES[range_key]
    if spec.source == "intraday":
        res = get_history(BENCHMARK, spec.period or "1d", spec.interval)
    else:
        res = get_history(BENCHMARK, "max", "1d")
    return res.value.df["close"] if res.ok and res.value else pd.Series(dtype=float)


SHORT_HISTORY_SLACK = pd.Timedelta(days=7)   # history starting this long after the range start counts as short


def period_label(daily: pd.DataFrame, range_key: str) -> str:
    """'over 1Y', or 'since listing (YYYY-MM-DD)' when the daily history starts well after the range would."""
    spec = RANGES.get(range_key)
    if spec is None or spec.source != "daily" or spec.months is None or daily.empty:
        return f"over {range_key}"
    first, last = daily.index[0], daily.index[-1]
    start = last.normalize().replace(month=1, day=1) if spec.months == -1 else last - pd.DateOffset(months=spec.months)
    if first > start + SHORT_HISTORY_SLACK:
        return f"since listing ({first:%Y-%m-%d})"
    return f"over {range_key}"


def _takeaway(p: CompanyProfile, bars: pd.DataFrame, range_key: str, cmp: pd.DataFrame | None,
              daily: pd.DataFrame | None = None) -> str:
    """One-line performance read for the shown range (says 'since listing' when history is shorter)."""
    ret = period_return(bars["close"])
    if ret is None:
        return "Not enough data points to measure performance over this range."
    word = "up" if ret > 0 else "down" if ret < 0 else "flat"
    hi, lo = bars["high"].max(), bars["low"].min()
    span = period_label(daily, range_key) if daily is not None else f"over {range_key}"
    dec = price_decimals(p.symbol, p.quote_type, hi)
    text = (f"{p.symbol} is {word} {fmt_pct(abs(ret), 1)} {span} "
            f"(range low {lo:,.{dec}f}, high {hi:,.{dec}f} {p.currency or ''}).")
    if cmp is not None and not cmp.empty:
        diff = (cmp["a"].iloc[-1] - cmp["b"].iloc[-1])
        rel = "outperformed" if diff > 0 else "underperformed"
        text += f" It {rel} the S&P 500 by {abs(diff):.1f} points on a rebased basis."
    return text


def render(p: CompanyProfile) -> None:
    """Draw controls and the price chart for the loaded symbol."""
    section_header("price", "Price chart")
    c1, c2, c3 = st.columns([4.2, 1.6, 2.6])
    range_key = c1.segmented_control("Range", list(RANGES), default=DEFAULT_RANGE,
                                     key="px_range", label_visibility="collapsed") or DEFAULT_RANGE
    mode = c2.segmented_control("Chart type", ["Candles", "Line"], default="Candles",
                                key="px_mode", label_visibility="collapsed") or "Candles"
    overlays = c3.pills("Overlays", ["SMA 50", "SMA 200", "vs S&P 500"], selection_mode="multi",
                        default=["SMA 50", "SMA 200"], key="px_overlays", label_visibility="collapsed")

    holder = st.empty()
    holder.markdown(skeleton(520), unsafe_allow_html=True)
    bars, interval, daily, err = _load(p.symbol, range_key)
    if bars.empty:
        holder.empty()
        html_block(f'<div class="card faint">No price data for {esc(p.symbol)} over {esc(range_key)}'
                   f'{" (" + esc(err) + ")" if err else ""}. Try another range.</div>')
        return

    notes: list[str] = []
    sma_lines: dict[str, pd.Series] = {}
    is_intraday = RANGES[range_key].source == "intraday"
    if is_intraday and any(o.startswith("SMA") for o in overlays):
        notes.append("SMA 50/200 are daily averages, so they are shown on 6M and longer ranges only.")
    for w in SMA_WINDOWS:
        if f"SMA {w}" in overlays and not daily.empty and not is_intraday:
            s = sma(daily["close"], w)
            if s.notna().any():
                sma_lines[f"SMA {w}"] = align_to(s, pd.DatetimeIndex(bars.index))
            else:
                notes.append(f"SMA {w} needs {w} trading days of history; only {len(daily)} available.")

    cmp = None
    if "vs S&P 500" in overlays and p.symbol != BENCHMARK:
        bench = _benchmark(range_key)
        if not is_intraday and not bench.empty:    # an empty frame has no dates to compare
            bench = bench[bench.index >= bars.index[0] - pd.Timedelta(days=7)]
        cmp = align_for_compare(bars["close"], bench, intraday=is_intraday)
        if cmp.empty:
            notes.append("S&P 500 comparison unavailable for this range (no overlapping trading times).")
            cmp = None

    fig = charts.price_chart(bars, symbol=p.symbol, currency=p.currency, interval=interval,
                             range_label=range_key, mode="candle" if mode == "Candles" else "line",
                             sma_lines=sma_lines, compare=cmp)
    holder.plotly_chart(fig, width="stretch",config={"displaylogo": False})
    caption(_takeaway(p, bars, range_key, cmp, daily))
    if p.is_recent_ipo:
        notes.append("Recent IPO: history is short, so long ranges show all available data.")
    for n in notes:
        html_block(f'<div class="faint">{esc(n)}</div>')
