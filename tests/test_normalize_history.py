"""Offline tests for core/normalize.py: range_position, normalize_history, last_and_change."""
import numpy as np
import pandas as pd
import pytest

from core.normalize import OHLCV, last_and_change, normalize_history, range_position


# ---------------------------------------------------------------- range_position

def test_range_position_middle():
    assert range_position(15.0, 10.0, 20.0) == pytest.approx(0.5)


def test_range_position_clamped():
    assert range_position(5.0, 10.0, 20.0) == pytest.approx(0.0)
    assert range_position(25.0, 10.0, 20.0) == pytest.approx(1.0)


def test_range_position_degenerate_range():
    assert range_position(10.0, 10.0, 10.0) is None
    assert range_position(10.0, 20.0, 10.0) is None


@pytest.mark.parametrize("args", [(None, 1.0, 2.0), (1.5, None, 2.0), (1.5, 1.0, None)])
def test_range_position_none_inputs(args):
    assert range_position(*args) is None


# ---------------------------------------------------------------- normalize_history

def yf_history(index, closes, opens=None):
    n = len(index)
    return pd.DataFrame({
        "Open": opens if opens is not None else closes,
        "High": [c + 1 if c == c else np.nan for c in closes],
        "Low": [c - 1 if c == c else np.nan for c in closes],
        "Close": closes,
        "Volume": [1000] * n,
        "Dividends": [0.0] * n,
        "Stock Splits": [0.0] * n,
    }, index=pd.DatetimeIndex(index))


def test_normalize_history_title_case_columns():
    raw = yf_history(["2026-01-02", "2026-01-05"], [10.0, 11.0])
    df = normalize_history(raw)
    assert list(df.columns) == OHLCV
    assert df.index.name == "date"
    assert df["close"].tolist() == [10.0, 11.0]
    assert "dividends" not in df.columns
    assert "stock_splits" not in df.columns


def test_normalize_history_keeps_tz():
    idx = pd.DatetimeIndex(["2026-01-02", "2026-01-05"]).tz_localize("America/New_York")
    raw = yf_history(idx, [10.0, 11.0])
    df = normalize_history(raw)
    assert str(df.index.tz) == "America/New_York"


def test_normalize_history_multiindex_columns():
    idx = pd.DatetimeIndex(["2026-01-02", "2026-01-05"])
    cols = pd.MultiIndex.from_tuples(
        [("Close", "AAPL"), ("High", "AAPL"), ("Low", "AAPL"), ("Open", "AAPL"), ("Volume", "AAPL")],
        names=["Price", "Ticker"])
    raw = pd.DataFrame([[10.0, 11.0, 9.0, 9.5, 100], [12.0, 13.0, 11.0, 11.5, 200]], index=idx, columns=cols)
    df = normalize_history(raw)
    assert list(df.columns) == OHLCV
    assert df["open"].tolist() == [9.5, 11.5]
    assert df["close"].tolist() == [10.0, 12.0]


def test_normalize_history_unsorted_and_duplicated():
    raw = yf_history(["2026-01-05", "2026-01-02", "2026-01-05"], [11.0, 10.0, 12.0])
    df = normalize_history(raw)
    assert df.index.is_monotonic_increasing
    assert not df.index.duplicated().any()
    assert len(df) == 2
    assert df["close"].tolist() == [10.0, 12.0]   # last duplicate wins


def test_normalize_history_drops_nan_close():
    raw = yf_history(["2026-01-02", "2026-01-05", "2026-01-06"], [10.0, np.nan, 12.0])
    df = normalize_history(raw)
    assert len(df) == 2
    assert df["close"].tolist() == [10.0, 12.0]


def test_normalize_history_fills_nan_open_from_close():
    raw = yf_history(["2026-01-02", "2026-01-05"], [10.0, 11.0], opens=[9.0, np.nan])
    df = normalize_history(raw)
    assert df["open"].tolist() == [9.0, 11.0]


def test_normalize_history_missing_columns_filled():
    raw = pd.DataFrame({"Close": [10.0, 11.0]}, index=pd.DatetimeIndex(["2026-01-02", "2026-01-05"]))
    df = normalize_history(raw)
    assert list(df.columns) == OHLCV
    assert df["open"].tolist() == [10.0, 11.0]
    assert df["volume"].tolist() == [0, 0]


@pytest.mark.parametrize("raw", [None, pd.DataFrame()])
def test_normalize_history_empty(raw):
    df = normalize_history(raw)
    assert df.empty
    assert list(df.columns) == OHLCV
    assert isinstance(df.index, pd.DatetimeIndex)


# ---------------------------------------------------------------- last_and_change

def series(values):
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values), freq="D"))


def test_last_and_change_normal():
    s = series([100.0, 110.0])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(110.0)
    assert chg == pytest.approx(10.0)
    assert pct == pytest.approx(0.10)
    assert ts == s.index[-1]


def test_last_and_change_single_row():
    s = series([100.0])
    assert last_and_change(s) == (100.0, None, None, s.index[0])


def test_last_and_change_empty():
    assert last_and_change(pd.Series([], dtype=float)) == (None, None, None, None)


def test_last_and_change_all_nan():
    assert last_and_change(series([np.nan, np.nan])) == (None, None, None, None)


def test_last_and_change_nan_in_middle_skipped():
    s = series([100.0, np.nan, 120.0])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(120.0)
    assert chg == pytest.approx(20.0)
    assert pct == pytest.approx(0.20)
    assert ts == s.index[-1]


def test_last_and_change_trailing_nan_uses_last_valid():
    s = series([100.0, 110.0, np.nan])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(110.0)
    assert ts == s.index[1]


def test_last_and_change_prev_zero():
    s = series([0.0, 5.0])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(5.0)
    assert chg is None
    assert pct is None
    assert ts == s.index[-1]
