"""Technical indicators and risk metrics (pure functions). Phase 1: moving averages."""
from __future__ import annotations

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
