"""Offline tests for core/technicals.py (RSI, MACD, Bollinger, volume) and core/tech_read.py."""
import math

import numpy as np
import pandas as pd
import pytest

from core import tech_read, technicals

NY = "America/New_York"


def series(values, start="2024-01-02", tz=NY):
    idx = pd.date_range(start, periods=len(values), freq="B", tz=tz, name="date")
    return pd.Series(np.asarray(values, dtype=float), index=idx)


def ohlcv(close, volume=None):
    c = series(close)
    v = pd.Series(volume if volume is not None else np.full(len(c), 1_000.0), index=c.index, dtype=float)
    return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": v})


def rsi_reference(closes, n=14):
    """Independent plain-Python Wilder RSI."""
    ch = [b - a for a, b in zip(closes[:-1], closes[1:], strict=True)]
    out = [math.nan] * len(closes)
    ag = sum(max(c, 0) for c in ch[:n]) / n
    al = sum(max(-c, 0) for c in ch[:n]) / n
    out[n] = 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(closes)):
        c = ch[i - 1]
        ag = (ag * (n - 1) + max(c, 0)) / n
        al = (al * (n - 1) + max(-c, 0)) / n
        out[i] = 100 - 100 / (1 + ag / al)
    return out


# ---------------------------------------------------------------- RSI
def test_rsi_matches_independent_wilder():
    rng = np.random.default_rng(7)
    closes = list(100 + np.cumsum(rng.normal(0, 1, 80)))
    got = technicals.rsi(series(closes)).tolist()
    ref = rsi_reference(closes)
    assert all(math.isnan(g) for g in got[:14])
    assert got[14:] == pytest.approx(ref[14:], rel=1e-12)


def test_rsi_first_value_is_simple_mean_hand_computed():
    # 14 changes: 7 × +2, 7 × −1 -> avg gain 1.0, avg loss 0.5 -> RS 2 -> RSI 66.67
    closes = [100.0]
    for i in range(14):
        closes.append(closes[-1] + (2 if i % 2 == 0 else -1))
    out = technicals.rsi(series(closes))
    assert out.iloc[14] == pytest.approx(100 - 100 / 3)
    # next change +3: avg gain (1*13+3)/14, avg loss 0.5*13/14
    closes.append(closes[-1] + 3)
    out = technicals.rsi(series(closes))
    ag, al = (13 + 3) / 14, 0.5 * 13 / 14
    assert out.iloc[15] == pytest.approx(100 - 100 / (1 + ag / al))


def test_rsi_only_gains_is_100_and_flat_is_50():
    assert technicals.rsi(series(np.arange(1, 31))).iloc[-1] == 100.0
    assert technicals.rsi(series(np.full(30, 5.0))).iloc[-1] == 50.0


def test_rsi_short_series_all_nan_and_keeps_index():
    s = series([1, 2, 3, 4, 5])
    out = technicals.rsi(s)
    assert out.isna().all() and out.index.equals(s.index)


# ---------------------------------------------------------------- MACD
def ema_reference(values, span):
    a = 2 / (span + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(a * v + (1 - a) * out[-1])
    return out


def test_macd_matches_manual_ema_recursion():
    rng = np.random.default_rng(3)
    closes = list(50 + np.cumsum(rng.normal(0, 0.5, 120)))
    got = technicals.macd(series(closes))
    line = [f - s for f, s in zip(ema_reference(closes, 12), ema_reference(closes, 26), strict=True)]
    sig = ema_reference(line, 9)
    assert got["macd"].tolist() == pytest.approx(line, rel=1e-10)
    assert got["signal"].tolist() == pytest.approx(sig, rel=1e-10)
    assert got["hist"].tolist() == pytest.approx([m - s for m, s in zip(line, sig, strict=True)], rel=1e-9, abs=1e-12)


# ---------------------------------------------------------------- Bollinger
def test_bollinger_uses_population_std():
    rng = np.random.default_rng(11)
    closes = 20 + rng.normal(0, 1, 40)
    bb = technicals.bollinger(series(closes))
    win = closes[-20:]
    mid, sd = win.mean(), win.std(ddof=0)
    assert bb["mid"].iloc[-1] == pytest.approx(mid)
    assert bb["upper"].iloc[-1] == pytest.approx(mid + 2 * sd)
    assert bb["lower"].iloc[-1] == pytest.approx(mid - 2 * sd)
    assert bb["pct_b"].iloc[-1] == pytest.approx((closes[-1] - (mid - 2 * sd)) / (4 * sd))
    assert bb["bandwidth"].iloc[-1] == pytest.approx(4 * sd / mid)
    assert bb["mid"].iloc[:19].isna().all()


def test_bollinger_flat_series_pct_b_nan():
    bb = technicals.bollinger(series(np.full(25, 10.0)))
    assert bb["upper"].iloc[-1] == 10.0 and math.isnan(bb["pct_b"].iloc[-1])


# ---------------------------------------------------------------- volume
def test_volume_trend_ratio():
    vol = [100.0] * 43 + [200.0] * 20          # 63 sessions
    vt = technicals.volume_trend(series(vol))
    assert vt.avg_short == 200.0
    assert vt.avg_long == pytest.approx((43 * 100 + 20 * 200) / 63)
    assert vt.ratio == pytest.approx(200 / vt.avg_long)


def test_volume_trend_short_history_and_zero_volume():
    assert technicals.volume_trend(series([1.0] * 30)).ratio is None
    assert technicals.volume_trend(series([0.0] * 100)).avg_long is None    # index with no volume


def test_indicator_frame_columns_and_empty():
    df = ohlcv(np.linspace(10, 30, 260))
    ind = technicals.indicator_frame(df)
    assert {"sma50", "sma200", "rsi", "macd", "signal", "hist", "bb_upper", "vol_avg"} <= set(ind.columns)
    assert ind.index.equals(df.index) and ind["sma200"].notna().sum() == 61
    assert technicals.indicator_frame(pd.DataFrame()).empty


# ---------------------------------------------------------------- read-out
def test_last_cross_detects_recent_cross_and_age():
    a = series([1, 1, 1, 3, 3, 3])
    b = series([2, 2, 2, 2, 2, 2])
    assert tech_read.last_cross(a, b, 20) == (1, 2)
    assert tech_read.last_cross(a, b, 1) == (0, None)
    assert tech_read.last_cross(b, a, 20) == (-1, 2)


def test_last_cross_touch_is_not_a_cross():
    assert tech_read.last_cross(series([1, 2, 1]), series([2, 2, 2]), 10) == (0, None)


def test_readout_uptrend():
    df = ohlcv(np.linspace(50, 150, 300) + np.sin(np.arange(300)) * 0.8)
    ro = tech_read.build_readout(df)
    assert ro.summary.startswith("Trading above its 200-day average, RSI ")
    assert "MACD bullish" in ro.summary
    assert ro.items[0][1] == "pos" and "200-day" in ro.items[0][0]
    assert ro.values["vs_sma200"] > 0
    assert all(t in ("pos", "neg", "neutral") for _, t in ro.items)


def test_readout_downtrend_is_negative():
    df = ohlcv(np.linspace(150, 50, 300) + np.sin(np.arange(300)) * 0.8)
    ro = tech_read.build_readout(df)
    assert ro.summary.startswith("Trading below its 200-day average")
    assert ("neg" in {t for _, t in ro.items}) and ro.values["vs_sma200"] < 0


def test_readout_golden_cross_reported():
    closes = np.concatenate([np.linspace(100, 60, 230), np.linspace(60, 140, 60)])[:-10]
    df = ohlcv(closes)
    ind = technicals.indicator_frame(df)
    assert tech_read.last_cross(ind["sma50"], ind["sma200"], 1000) == (1, 15)
    ro = tech_read.build_readout(df, ind)
    assert ("Golden cross 15 sessions ago (50-day crossed above 200-day)", "pos") in ro.items


def test_readout_short_history_says_so():
    ro = tech_read.build_readout(ohlcv(np.linspace(10, 12, 120)))
    assert ro.summary.startswith("Only 120 sessions of history")
    assert ro.values["vs_sma200"] is None and ro.values["vs_sma50"] is not None
    ro = tech_read.build_readout(ohlcv(np.linspace(10, 12, 30)))
    assert ro.items[0] == ("Only 30 sessions of history: no 50- or 200-day average yet.", "neutral")
    assert "MACD" not in ro.summary


def test_readout_empty():
    ro = tech_read.build_readout(pd.DataFrame(columns=["close", "volume"]))
    assert ro.items == [] and "No price history" in ro.summary


def test_readout_rsi_and_volume_text_never_contradict_their_zone():
    """RSI 69.6 is 'neutral' (rule: >= 70) and must not print as '70'; same for volume at 124.6%."""
    df = ohlcv(np.linspace(50, 150, 300) + np.sin(np.arange(300)) * 0.8)
    ind = technicals.indicator_frame(df)
    ind.loc[ind.index[-1], "rsi"] = 69.6
    ro = tech_read.build_readout(df, ind)
    assert ("RSI(14) 69.6: neutral", "neutral") in ro.items
    assert "RSI neutral (69.6)" in ro.summary
    vol = np.full(300, 1_000.0)
    vol[-20:] = 1_000.0 * 1.246 * 43 / (63 - 1.246 * 20)   # 20d / 63d average ratio = 63k / (43 + 20k) = 1.246
    ro = tech_read.build_readout(ohlcv(np.linspace(50, 150, 300), vol))
    r = ro.values["volume_ratio"]
    assert r == pytest.approx(1.246)
    assert any(t.startswith("Volume normal: 20-day average 124.6%") for t, _ in ro.items)
