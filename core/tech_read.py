"""Plain-English technical read-out from the latest indicator values (pure, no UI).

Each item is (text, tone) with tone in {"pos", "neg", "neutral"}. Only trend direction
(price vs averages, crosses, MACD vs signal) gets a pos/neg tone; RSI zones, Bollinger
position and volume are described but kept neutral (they are context, not direction).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core.fmt import fmt_pct, is_missing
from core.technicals import indicator_frame, volume_trend

THRESHOLDS = {
    "rsi_overbought": 70.0,      # RSI ≥ this -> overbought
    "rsi_oversold": 30.0,        # RSI ≤ this -> oversold
    "sma_cross_lookback": 20,    # golden/death cross reported if within this many sessions
    "macd_cross_lookback": 10,   # MACD/signal crossover reported if within this many sessions
    "volume_high": 1.25,         # 20-day avg ≥ 125% of 3-month avg -> "elevated"
    "volume_low": 0.80,          # ≤ 80% -> "light"
}

Item = tuple[str, str]


@dataclass
class ReadOut:
    """Read-out chips, a one-sentence summary and the raw latest values behind them."""

    items: list[Item]
    summary: str
    values: dict[str, float | None] = field(default_factory=dict)
    sessions: int = 0


def last_cross(a: pd.Series, b: pd.Series, lookback: int) -> tuple[int, int | None]:
    """Most recent crossing of `a` over `b` within the last `lookback` sessions.

    Returns (+1 a crossed above b / −1 a crossed below b / 0 none, sessions ago or None).
    Days where a == b keep the previous side, so touching is not a cross.
    """
    d = (a - b).dropna()
    if len(d) < 2:
        return 0, None
    sign = pd.Series(np.sign(d.to_numpy()), index=d.index).replace(0, np.nan).ffill().dropna()
    tail = sign.iloc[-(lookback + 1):].to_numpy()
    for i in range(len(tail) - 1, 0, -1):
        if tail[i] != tail[i - 1]:
            return int(tail[i]), len(tail) - 1 - i
    return 0, None


def _ago(n: int | None) -> str:
    return "today" if n == 0 else ("1 session ago" if n == 1 else f"{n} sessions ago")


def _last(s: pd.Series) -> float | None:
    v = s.dropna()
    return None if v.empty else float(v.iloc[-1])


def _sma_item(close: float, avg: float | None, days: int, n: int) -> tuple[Item, float | None]:
    if avg is None or avg <= 0:
        return (f"Only {n} sessions of history: no {days}-day average yet.", "neutral"), None
    gap = close / avg - 1.0
    side = "above" if gap >= 0 else "below"
    return (f"Price {fmt_pct(abs(gap), 1)} {side} its {days}-day average", "pos" if gap >= 0 else "neg"), gap


def _rsi_zone(v: float) -> str:
    if v >= THRESHOLDS["rsi_overbought"]:
        return "overbought"
    if v <= THRESHOLDS["rsi_oversold"]:
        return "oversold"
    return "neutral"


def _bollinger_text(pb: float) -> str:
    if pb > 1:
        return "Above the upper Bollinger band (stretched)"
    if pb < 0:
        return "Below the lower Bollinger band (stretched)"
    return f"In the {'upper' if pb >= 0.5 else 'lower'} half of the Bollinger band"


def build_readout(df: pd.DataFrame, ind: pd.DataFrame | None = None) -> ReadOut:
    """Read-out from a daily OHLCV frame (full history). `ind` = precomputed indicator_frame(df)."""
    if df is None or df.empty or df["close"].dropna().empty:
        return ReadOut([], "No price history available for a technical read-out.")
    ind = indicator_frame(df) if ind is None else ind
    n = int(df["close"].notna().sum())
    close = float(df["close"].dropna().iloc[-1])
    items: list[Item] = []
    vals: dict[str, float | None] = {"close": close}

    item200, vals["vs_sma200"] = _sma_item(close, _last(ind["sma200"]), 200, n)
    item50, vals["vs_sma50"] = _sma_item(close, _last(ind["sma50"]), 50, n)
    items += [item200, item50] if vals["vs_sma200"] is not None else [item50, item200]
    if n < 50:   # both averages missing: one message is enough
        items = [(f"Only {n} sessions of history: no 50- or 200-day average yet.", "neutral")]
    kind, ago = last_cross(ind["sma50"], ind["sma200"], THRESHOLDS["sma_cross_lookback"])
    if kind > 0:
        items.append((f"Golden cross {_ago(ago)} (50-day crossed above 200-day)", "pos"))
    elif kind < 0:
        items.append((f"Death cross {_ago(ago)} (50-day crossed below 200-day)", "neg"))

    r = _last(ind["rsi"])
    vals["rsi"] = r
    if r is not None:
        zone = _rsi_zone(r)
        items.append((f"RSI(14) {r:.1f}: {zone}", "neutral"))

    m, s = _last(ind["macd"]), _last(ind["signal"])
    vals["macd"], vals["macd_signal"] = m, s
    macd_word = None
    if m is not None and s is not None and n >= 35:
        macd_word = "bullish" if m >= s else "bearish"
        kind, ago = last_cross(ind["macd"], ind["signal"], THRESHOLDS["macd_cross_lookback"])
        tail = f", crossed {'above' if kind > 0 else 'below'} {_ago(ago)}" if kind else ""
        items.append((f"MACD {'above' if m >= s else 'below'} signal ({macd_word}{tail})",
                      "pos" if m >= s else "neg"))

    pb = _last(ind["pct_b"])
    vals["pct_b"] = pb
    if pb is not None:
        items.append((f"{_bollinger_text(pb)}, %B {pb:.2f}", "neutral"))

    vt = volume_trend(df["volume"]) if "volume" in df else None
    vals["volume_ratio"] = vt.ratio if vt else None
    if vt and vt.ratio is not None:
        word = ("elevated" if vt.ratio >= THRESHOLDS["volume_high"] else
                "light" if vt.ratio <= THRESHOLDS["volume_low"] else "normal")
        items.append((f"Volume {word}: 20-day average {fmt_pct(vt.ratio, 1)} of the 3-month average", "neutral"))

    return ReadOut(items, _summary(vals, n, macd_word), vals, n)


def _summary(vals: dict[str, float | None], n: int, macd_word: str | None) -> str:
    """'Trading above its 200-day average, RSI neutral (54.2), MACD bullish.'"""
    g = vals.get("vs_sma200")
    if g is not None:
        parts = [f"Trading {'above' if g >= 0 else 'below'} its 200-day average"]
    else:
        parts = [f"Only {n} sessions of history (too short for a 200-day average)"]
    r = vals.get("rsi")
    if not is_missing(r):
        parts.append(f"RSI {_rsi_zone(float(r))} ({float(r):.1f})")
    if macd_word:
        parts.append(f"MACD {macd_word}")
    return ", ".join(parts) + "."
