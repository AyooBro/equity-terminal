"""Pure price-series helpers: chart ranges, resampling, rebasing, session gaps."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from core.normalize import OHLCV


@dataclass(frozen=True)
class RangeSpec:
    """How to build one price-chart range button.

    source="intraday" fetches (period, interval) directly; source="daily" slices the
    cached full daily history by `months` (None = all, -1 = year-to-date).
    """

    label: str
    source: str
    period: str | None = None
    interval: str = "1d"
    months: int | None = None


RANGES: dict[str, RangeSpec] = {
    "1D": RangeSpec("1D", "intraday", "1d", "5m"),
    "5D": RangeSpec("5D", "intraday", "5d", "15m"),
    "1M": RangeSpec("1M", "intraday", "1mo", "60m"),
    "6M": RangeSpec("6M", "daily", months=6),
    "YTD": RangeSpec("YTD", "daily", months=-1),
    "1Y": RangeSpec("1Y", "daily", months=12),
    "5Y": RangeSpec("5Y", "daily", months=60),
    "Max": RangeSpec("Max", "daily", months=None),
}
DEFAULT_RANGE = "1Y"
YEAR_MONTHS = 12        # calendar window of the "1Y return" (the price chart's 1Y range)
COVER_DAYS = 7          # history must start within a week of the window start

# Daily slices longer than these row counts are resampled so candles stay readable.
WEEKLY_ABOVE_ROWS = 600
MONTHLY_ABOVE_ROWS = 3000


def slice_daily(df: pd.DataFrame, months: int | None) -> pd.DataFrame:
    """Slice a daily frame: None = all, -1 = YTD (from Jan 1 of the last bar's year), N = last N months."""
    if df.empty or months is None:
        return df
    last = df.index[-1]
    if months == -1:
        start = last.normalize().replace(month=1, day=1)
    else:
        start = last - pd.DateOffset(months=months)
    return df[df.index >= start]


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Aggregate OHLCV to a coarser bar ('W-FRI' weekly, 'ME' monthly).

    Each bar is labeled with its first actual trading timestamp (not a calendar edge).
    """
    if df.empty:
        return df
    tmp = df[OHLCV].copy()
    tmp["_ts"] = tmp.index
    out = tmp.groupby(pd.Grouper(freq=rule)).agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"),
        close=("close", "last"), volume=("volume", "sum"), _ts=("_ts", "first"),
    )
    out = out.dropna(subset=["close"])
    out.index = pd.DatetimeIndex(out["_ts"], name="date")
    return out.drop(columns="_ts")


def auto_bar(df: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    """Pick daily / weekly / monthly bars by length; returns (frame, interval label)."""
    n = len(df)
    if n > MONTHLY_ABOVE_ROWS:
        return resample_ohlcv(df, "ME"), "1mo"
    if n > WEEKLY_ABOVE_ROWS:
        return resample_ohlcv(df, "W-FRI"), "1wk"
    return df, "1d"


def period_return(close: pd.Series) -> float | None:
    """First-to-last return as a fraction; None if fewer than 2 points."""
    s = close.dropna()
    if len(s) < 2 or float(s.iloc[0]) == 0:
        return None
    return float(s.iloc[-1] / s.iloc[0] - 1)


def calendar_return(close: pd.Series | None, months: int = YEAR_MONTHS) -> float | None:
    """Return over the last `months` calendar months, computed exactly like the price chart's range caption:
    `prices.slice_daily` (window starts at the last bar − N months) then `prices.period_return`.

    None when the history does not reach back to the window start (within COVER_DAYS), e.g. a recent IPO,
    so a since-listing return is never labeled as a 1-year return.
    """
    if close is None or len(close) < 2:
        return None
    idx = pd.DatetimeIndex(close.index)
    start = idx[-1] - pd.DateOffset(months=months)
    if idx[0] > start + pd.Timedelta(days=COVER_DAYS):
        return None
    return period_return(slice_daily(close, months))


def rebase_to_100(series: pd.Series) -> pd.Series:
    """Scale a series so its first valid value is 100."""
    s = series.dropna()
    if s.empty or float(s.iloc[0]) == 0:
        return s
    return s / float(s.iloc[0]) * 100.0


def align_for_compare(a: pd.Series, b: pd.Series, intraday: bool) -> pd.DataFrame:
    """Align two close series on common timestamps (UTC for intraday, calendar date for daily+).

    Returns columns ['a', 'b'] rebased to 100 at the first common point, indexed like `a`.
    """
    if a.empty or b.empty:
        return pd.DataFrame(columns=["a", "b"])
    a = a.dropna()
    b = b.dropna()
    if intraday:
        ka, kb = a.index.tz_convert("UTC"), b.index.tz_convert("UTC")
    else:
        ka = a.index.tz_localize(None).normalize() if a.index.tz is not None else a.index.normalize()
        kb = b.index.tz_localize(None).normalize() if b.index.tz is not None else b.index.normalize()
    sa = pd.Series(a.values, index=ka)
    sb = pd.Series(b.values, index=kb)
    sa = sa[~sa.index.duplicated(keep="last")]
    sb = sb[~sb.index.duplicated(keep="last")]
    common = sa.index.intersection(sb.index)
    if len(common) < 2:
        return pd.DataFrame(columns=["a", "b"])
    # Map common keys back to a's original timestamps for plotting.
    a_orig = pd.Series(a.index, index=ka)
    a_orig = a_orig[~a_orig.index.duplicated(keep="last")]
    out = pd.DataFrame({"a": rebase_to_100(sa.loc[common]).values,
                        "b": rebase_to_100(sb.loc[common]).values},
                       index=pd.DatetimeIndex(a_orig.loc[common]))   # keeps a's tz
    return out


def missing_weekdays(index: pd.DatetimeIndex) -> list[str]:
    """Weekdays between first and last bar with no data (exchange holidays), as YYYY-MM-DD."""
    if len(index) < 2:
        return []
    days = pd.DatetimeIndex(index.tz_localize(None) if index.tz is not None else index).normalize().unique()
    all_wd = pd.bdate_range(days.min(), days.max())
    return [d.strftime("%Y-%m-%d") for d in all_wd.difference(days)]


def session_hours(index: pd.DatetimeIndex, interval_minutes: int) -> tuple[float, float] | None:
    """(open_hour, close_hour) as decimal hours in exchange-local time, from the bars themselves."""
    if len(index) < 2:
        return None
    local = index.tz_localize(None) if index.tz is not None else index
    hours = local.hour + local.minute / 60.0
    open_h = float(hours.min())
    close_h = float(hours.max()) + interval_minutes / 60.0
    if close_h - open_h >= 23.5:   # 24h market (FX/crypto): no hour gap to hide
        return None
    return open_h, close_h
