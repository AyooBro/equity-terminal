"""Technical indicators (pure functions): SMA, RSI, MACD, Bollinger bands, volume trend.

All functions take a daily close (or volume) Series and return Series/DataFrames on the
same index. Compute on the FULL daily history, then slice for display, so the first
visible values are fully warmed up.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def sma(close: pd.Series, window: int) -> pd.Series:
    """Simple moving average; NaN until `window` observations exist."""
    return close.rolling(window=window, min_periods=window).mean()


def align_to(series: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Carry a daily series onto another (intraday/weekly/monthly) index by last-known value."""
    if series.empty or len(index) == 0:
        return pd.Series(index=index, dtype=float)
    s = series.dropna()
    if s.index.tz is not None and index.tz is not None:
        s = s.tz_convert(index.tz)
    return s.reindex(s.index.union(index)).ffill().reindex(index)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Relative Strength Index with Wilder's smoothing.

    change_t = close_t − close_{t−1}; gain = max(change, 0); loss = max(−change, 0).
    The first average gain/loss (at the n-th change) is the simple mean of the first n
    changes; after that avg_t = (avg_{t−1} × (n − 1) + x_t) / n.
    RSI = 100 − 100 / (1 + avg_gain / avg_loss). NaN before the n-th change; 100 when
    avg_loss is 0 (only gains); 50 when both averages are 0 (no movement at all).
    NaN closes are skipped (the result is reindexed onto the input index).
    """
    s = pd.to_numeric(close, errors="coerce").dropna()
    out = np.full(len(s), np.nan)
    if len(s) > n:
        d = np.diff(s.to_numpy(dtype=float))
        gains, losses = np.clip(d, 0, None), np.clip(-d, 0, None)
        ag, al = gains[:n].mean(), losses[:n].mean()
        for i in range(n, len(d) + 1):          # out index i <-> after change d[i-1]
            if i > n:
                ag = (ag * (n - 1) + gains[i - 1]) / n
                al = (al * (n - 1) + losses[i - 1]) / n
            if al == 0:
                out[i] = 50.0 if ag == 0 else 100.0
            else:
                out[i] = 100.0 - 100.0 / (1.0 + ag / al)
    return pd.Series(out, index=s.index, name="rsi").reindex(close.index)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """MACD from exponential moving averages (pandas ewm(span, adjust=False), α = 2 / (span + 1)).

    macd = EMA_fast(close) − EMA_slow(close); signal = EMA_signal(macd); hist = macd − signal.
    The EMAs are seeded with the first close, so early values are only meaningful after a
    few multiples of `slow` sessions; compute on long history and slice.
    """
    s = pd.to_numeric(close, errors="coerce")
    line = s.ewm(span=fast, adjust=False).mean() - s.ewm(span=slow, adjust=False).mean()
    sig = line.ewm(span=signal, adjust=False).mean()
    return pd.DataFrame({"macd": line, "signal": sig, "hist": line - sig}, index=close.index)


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    """Bollinger bands with the POPULATION standard deviation (ddof=0, Bollinger's definition).

    mid = n-day SMA; upper/lower = mid ± k × σ_n; %B = (close − lower) / (upper − lower)
    (NaN when the band has zero width); bandwidth = (upper − lower) / mid.
    """
    s = pd.to_numeric(close, errors="coerce")
    mid = s.rolling(n, min_periods=n).mean()
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    upper, lower = mid + k * sd, mid - k * sd
    width = (upper - lower).replace(0, np.nan)
    return pd.DataFrame({"mid": mid, "upper": upper, "lower": lower,
                         "pct_b": (s - lower) / width, "bandwidth": width / mid.replace(0, np.nan)},
                        index=close.index)


@dataclass
class VolumeTrend:
    """Latest short/long average daily volume and their ratio (None when not computable)."""

    avg_short: float | None
    avg_long: float | None
    ratio: float | None            # avg_short / avg_long (1.25 = 25% above the 3-month average)
    short: int = 20
    long: int = 63


def volume_trend(volume: pd.Series, short: int = 20, long: int = 63) -> VolumeTrend:
    """20-day vs 3-month (63 trading days) average volume.

    avg_short = mean of the last `short` sessions, avg_long = mean of the last `long`
    sessions, ratio = avg_short / avg_long. Needs at least `long` sessions; zero-volume
    rows (indices, holidays with no prints) are ignored.
    """
    v = pd.to_numeric(volume, errors="coerce").dropna()
    v = v[v > 0]
    if len(v) < long:
        return VolumeTrend(None, None, None, short, long)
    a_s, a_l = float(v.iloc[-short:].mean()), float(v.iloc[-long:].mean())
    return VolumeTrend(a_s, a_l, a_s / a_l if a_l > 0 else None, short, long)


def indicator_frame(df: pd.DataFrame) -> pd.DataFrame:
    """All chart series for the technicals section, computed on the full daily OHLCV frame.

    Columns: close, volume, vol_avg (20-day SMA of volume), sma50, sma200, bb_mid, bb_upper,
    bb_lower, pct_b, rsi, macd, signal, hist.
    """
    if df is None or df.empty or "close" not in df:
        return pd.DataFrame(columns=["close", "volume", "vol_avg", "sma50", "sma200", "bb_mid", "bb_upper",
                                     "bb_lower", "pct_b", "rsi", "macd", "signal", "hist"])
    close = df["close"].astype(float)
    vol = df["volume"].astype(float) if "volume" in df else pd.Series(0.0, index=df.index)
    bb, m = bollinger(close), macd(close)
    return pd.DataFrame({
        "close": close, "volume": vol, "vol_avg": sma(vol, 20), "sma50": sma(close, 50), "sma200": sma(close, 200),
        "bb_mid": bb["mid"], "bb_upper": bb["upper"], "bb_lower": bb["lower"], "pct_b": bb["pct_b"],
        "rsi": rsi(close), "macd": m["macd"], "signal": m["signal"], "hist": m["hist"],
    }, index=df.index)
