"""Offline tests for core/prices.py, core/technicals.py, core/fmt.py and core/fetch.py."""
import math
import time

import numpy as np
import pandas as pd
import pytest

from core import fetch, fmt, prices, technicals

NY = "America/New_York"


def make_daily(start, periods, tz=NY, freq="B"):
    idx = pd.date_range(start, periods=periods, freq=freq, tz=tz, name="date")
    base = np.arange(1, periods + 1, dtype=float)
    return pd.DataFrame(
        {"open": base, "high": base + 1, "low": base - 0.5, "close": base + 0.5, "volume": base * 100},
        index=idx,
    )


# ---------------------------------------------------------------- prices.slice_daily

def test_slice_daily_none_returns_all():
    df = make_daily("2023-01-02", 300)
    out = prices.slice_daily(df, None)
    assert len(out) == len(df)


def test_slice_daily_ytd_starts_jan_1_of_last_year():
    df = make_daily("2023-11-01", 80)  # runs into 2024
    last = df.index[-1]
    assert last.year == 2024
    out = prices.slice_daily(df, -1)
    assert out.index[0].year == 2024
    assert out.index[0] == df[df.index.year == 2024].index[0]
    assert out.index[-1] == last
    assert (out.index.year == 2024).all()
    assert str(out.index.tz) == NY


def test_slice_daily_six_months():
    df = make_daily("2023-01-02", 300)
    last = df.index[-1]
    out = prices.slice_daily(df, 6)
    start = last - pd.DateOffset(months=6)
    assert out.index[0] >= start
    assert out.index[-1] == last
    # the bar just before the slice is older than the cutoff
    before = df[df.index < out.index[0]]
    assert before.index[-1] < start


# ---------------------------------------------------------------- prices.resample_ohlcv

def test_resample_weekly_aggregation_and_labels():
    # Wed 2024-01-03 .. Fri 2024-01-12 (8 business days, two W-FRI bins)
    df = make_daily("2024-01-03", 8)
    out = prices.resample_ohlcv(df, "W-FRI")
    assert len(out) == 2
    first_week = df.iloc[:3]   # Wed, Thu, Fri
    second_week = df.iloc[3:]  # Mon..Fri
    row = out.iloc[0]
    assert row["open"] == first_week["open"].iloc[0]
    assert row["high"] == first_week["high"].max()
    assert row["low"] == first_week["low"].min()
    assert row["close"] == first_week["close"].iloc[-1]
    assert row["volume"] == first_week["volume"].sum()
    assert out.index[0] == df.index[0]          # first actual trading timestamp, not calendar edge
    assert out.index[1] == second_week.index[0]
    assert out.iloc[1]["close"] == second_week["close"].iloc[-1]
    assert str(out.index.tz) == NY
    assert list(out.columns) == ["open", "high", "low", "close", "volume"]


def test_resample_monthly_aggregation_and_labels():
    df = make_daily("2024-01-02", 45)  # January into March
    out = prices.resample_ohlcv(df, "ME")
    jan = df[df.index.month == 1]
    feb = df[df.index.month == 2]
    assert out.index[0] == jan.index[0]
    assert out.index[1] == feb.index[0]
    assert out.iloc[0]["open"] == jan["open"].iloc[0]
    assert out.iloc[0]["high"] == jan["high"].max()
    assert out.iloc[0]["low"] == jan["low"].min()
    assert out.iloc[0]["close"] == jan["close"].iloc[-1]
    assert out.iloc[1]["volume"] == feb["volume"].sum()
    assert str(out.index.tz) == NY


# ---------------------------------------------------------------- prices.auto_bar

@pytest.mark.parametrize("n, label", [(600, "1d"), (601, "1wk"), (3000, "1wk"), (3001, "1mo")])
def test_auto_bar_thresholds(n, label):
    df = make_daily("2000-01-03", n)
    out, interval = prices.auto_bar(df)
    assert interval == label
    if label == "1d":
        assert len(out) == n
    else:
        assert len(out) < n


# ---------------------------------------------------------------- returns / rebasing

def test_period_return():
    s = pd.Series([100.0, np.nan, 110.0, 125.0])
    assert prices.period_return(s) == pytest.approx(0.25)
    assert prices.period_return(pd.Series([5.0])) is None
    assert prices.period_return(pd.Series([0.0, 5.0])) is None


def test_rebase_to_100():
    s = pd.Series([np.nan, 50.0, 75.0, 25.0])
    out = prices.rebase_to_100(s)
    assert list(out.values) == pytest.approx([100.0, 150.0, 50.0])


# ---------------------------------------------------------------- align_for_compare

def test_align_for_compare_daily_different_timezones():
    dates = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    a = pd.Series([10.0, 11.0, 12.0, 13.0], index=pd.DatetimeIndex(dates).tz_localize(NY))
    # Tokyo series: same calendar dates, plus one date a does not have
    b_dates = ["2024-01-03", "2024-01-04", "2024-01-05", "2024-01-09"]
    b = pd.Series([200.0, 220.0, 180.0, 300.0], index=pd.DatetimeIndex(b_dates).tz_localize("Asia/Tokyo"))
    out = prices.align_for_compare(a, b, intraday=False)
    assert len(out) == 3
    assert out.iloc[0]["a"] == pytest.approx(100.0)
    assert out.iloc[0]["b"] == pytest.approx(100.0)
    assert list(out["a"]) == pytest.approx([100.0, 12 / 11 * 100, 13 / 11 * 100])
    assert list(out["b"]) == pytest.approx([100.0, 110.0, 90.0])


def test_align_for_compare_index_keeps_a_timestamps():
    """Regression: the index must keep a's tz (was naive UTC via Series.values)."""
    dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
    a = pd.Series([10.0, 11.0, 12.0], index=pd.DatetimeIndex(dates).tz_localize(NY))
    b = pd.Series([1.0, 2.0, 3.0], index=pd.DatetimeIndex(dates).tz_localize("Asia/Tokyo"))
    out = prices.align_for_compare(a, b, intraday=False)
    assert out.index.equals(a.index)


def test_align_for_compare_intraday_no_overlap_is_empty():
    a_idx = pd.date_range("2024-01-02 09:30", periods=5, freq="5min", tz=NY)
    b_idx = pd.date_range("2024-01-02 09:00", periods=5, freq="5min", tz="Asia/Tokyo")
    a = pd.Series(np.arange(5, dtype=float) + 1, index=a_idx)
    b = pd.Series(np.arange(5, dtype=float) + 1, index=b_idx)
    out = prices.align_for_compare(a, b, intraday=True)
    assert out.empty
    assert list(out.columns) == ["a", "b"]


def test_align_for_compare_intraday_overlap_rebased():
    a_idx = pd.date_range("2024-01-02 14:30", periods=4, freq="5min", tz="UTC")
    b_idx = a_idx.tz_convert(NY)
    a = pd.Series([2.0, 3.0, 4.0, 5.0], index=a_idx)
    b = pd.Series([4.0, 4.0, 8.0, 2.0], index=b_idx)
    out = prices.align_for_compare(a, b, intraday=True)
    assert len(out) == 4
    assert out.iloc[0]["a"] == pytest.approx(100.0)
    assert out.iloc[0]["b"] == pytest.approx(100.0)
    assert out.iloc[-1]["b"] == pytest.approx(50.0)


# ---------------------------------------------------------------- session gaps

def test_missing_weekdays_detects_holiday_ignores_weekends():
    # Mon 2024-01-15 (MLK day) missing; weekend 13/14 is not reported
    dates = ["2024-01-11", "2024-01-12", "2024-01-16", "2024-01-17"]
    idx = pd.DatetimeIndex(dates).tz_localize(NY)
    assert prices.missing_weekdays(idx) == ["2024-01-15"]


def test_missing_weekdays_none_missing():
    idx = pd.bdate_range("2024-01-08", "2024-01-19").tz_localize(NY)
    assert prices.missing_weekdays(idx) == []


def test_session_hours_us_5m():
    day1 = pd.date_range("2024-01-02 09:30", "2024-01-02 15:55", freq="5min", tz=NY)
    day2 = pd.date_range("2024-01-03 09:30", "2024-01-03 15:55", freq="5min", tz=NY)
    idx = day1.append(day2)
    out = prices.session_hours(idx, 5)
    assert out is not None
    assert out[0] == pytest.approx(9.5)
    assert out[1] == pytest.approx(16.0)


def test_session_hours_24h_returns_none():
    idx = pd.date_range("2024-01-02 00:00", periods=96, freq="15min", tz="UTC")
    assert prices.session_hours(idx, 15) is None


# ---------------------------------------------------------------- technicals

def test_sma_hand_computed():
    s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    out = technicals.sma(s, 3)
    assert math.isnan(out.iloc[0])
    assert math.isnan(out.iloc[1])
    assert list(out.iloc[2:]) == pytest.approx([2.0, 3.0, 4.0])


def test_align_to_carries_daily_onto_intraday():
    daily_idx = pd.DatetimeIndex(["2024-01-02", "2024-01-03"]).tz_localize(NY)
    daily = pd.Series([10.0, 20.0], index=daily_idx)
    intraday = pd.date_range("2024-01-02 09:30", periods=3, freq="60min", tz=NY).append(
        pd.date_range("2024-01-03 09:30", periods=3, freq="60min", tz=NY)
    )
    out = technicals.align_to(daily, intraday)
    assert out.index.equals(intraday)
    assert list(out.values) == pytest.approx([10.0, 10.0, 10.0, 20.0, 20.0, 20.0])


def test_align_to_empty_series():
    idx = pd.date_range("2024-01-02 09:30", periods=3, freq="60min", tz=NY)
    out = technicals.align_to(pd.Series(dtype=float), idx)
    assert len(out) == 3
    assert out.isna().all()


# ---------------------------------------------------------------- fmt

def test_fmt_big():
    assert fmt.fmt_big(1.234e12) == "1.23T"
    assert fmt.fmt_big(340.5e9) == "340.50B"
    assert fmt.fmt_big(-12e6) == "-12.00M"
    assert fmt.fmt_big(9100, prefix="$") == "$9.10K"
    assert fmt.fmt_big(-2.5e9, prefix="$") == "-$2.50B"
    assert fmt.fmt_big(None) == "N/A"
    assert fmt.fmt_big(float("nan")) == "N/A"


def test_fmt_pct():
    assert fmt.fmt_pct(0.124) == "12.40%"
    assert fmt.fmt_pct(0.124, signed=True) == "+12.40%"
    assert fmt.fmt_pct(-0.05, signed=True) == "-5.00%"
    assert fmt.fmt_pct(None) == "N/A"


def test_fmt_price_currencies():
    assert fmt.fmt_price(1234.5, "USD") == "$1,234.50"
    assert fmt.fmt_price(1500, "jpy") == "¥1,500.00"
    assert fmt.fmt_price(10, "XYZ") == "XYZ 10.00"
    assert fmt.fmt_price(10) == "10.00"
    assert fmt.fmt_price(float("nan"), "USD") == "N/A"


def test_fmt_change():
    assert fmt.fmt_change(1.23, 0.0045) == "+1.23 (+0.45%)"
    assert fmt.fmt_change(-1234.5, -0.1) == "-1,234.50 (-10.00%)"
    assert fmt.fmt_change(None, 0.01) == "+1.00%"
    assert fmt.fmt_change(2.0, None) == "+2.00"
    assert fmt.fmt_change(None, None) == "N/A"


def test_is_missing():
    assert fmt.is_missing(None)
    assert fmt.is_missing(float("nan"))
    assert fmt.is_missing(float("inf"))
    assert fmt.is_missing("abc")
    assert not fmt.is_missing(0)
    assert not fmt.is_missing("1.5")


# ---------------------------------------------------------------- fetch.call_with_retry

def test_call_with_retry_success_first_try():
    calls = []

    def fn(x, y=0):
        calls.append(1)
        return x + y

    res = fetch.call_with_retry(fn, 2, y=3, backoff_s=0)
    assert res.ok
    assert res.value == 5
    assert res.error is None
    assert len(calls) == 1


def test_call_with_retry_fails_twice_then_succeeds():
    calls = []

    def fn():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("boom")
        return "ok"

    res = fetch.call_with_retry(fn, retries=3, backoff_s=0)
    assert res.ok
    assert res.value == "ok"
    assert len(calls) == 3


def test_call_with_retry_always_raising():
    calls = []

    def fn():
        calls.append(1)
        raise ValueError("bad ticker")

    res = fetch.call_with_retry(fn, retries=3, backoff_s=0)
    assert not res.ok
    assert res.value is None
    assert "ValueError" in res.error
    assert "bad ticker" in res.error
    assert len(calls) == 3


def test_call_with_retry_is_empty_triggers_retry():
    calls = []

    def fn():
        calls.append(1)
        return pd.DataFrame() if len(calls) == 1 else pd.DataFrame({"x": [1]})

    res = fetch.call_with_retry(fn, retries=3, backoff_s=0, is_empty=lambda df: df.empty)
    assert res.ok
    assert len(res.value) == 1
    assert len(calls) == 2


def test_call_with_retry_is_empty_exhausted():
    res = fetch.call_with_retry(lambda: pd.DataFrame(), retries=2, backoff_s=0, is_empty=lambda df: df.empty)
    assert res.value is None
    assert res.error == "empty response"


def test_call_with_retry_timeout():
    def slow():
        time.sleep(1)
        return "late"

    t0 = time.monotonic()
    res = fetch.call_with_retry(slow, retries=1, backoff_s=0, timeout_s=0.1)
    elapsed = time.monotonic() - t0
    assert res.value is None
    assert "timed out" in res.error
    assert elapsed < 0.9
