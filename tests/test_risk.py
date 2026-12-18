"""Offline tests for core/risk.py (volatility, CAGR, Sharpe, drawdown, weekly beta)."""
import math

import numpy as np
import pandas as pd
import pytest

from core import risk

NY = "America/New_York"


def daily(values, start="2020-01-02", tz=NY):
    idx = pd.date_range(start, periods=len(values), freq="B", tz=tz, name="date") + pd.Timedelta(hours=16)
    return pd.Series(np.asarray(values, dtype=float), index=idx)


def weekly(values, start="2020-01-03", tz=NY, hour=16):
    """One close per Friday (exchange-local time)."""
    idx = pd.date_range(start, periods=len(values), freq="W-FRI", tz=tz) + pd.Timedelta(hours=hour)
    return pd.Series(np.asarray(values, dtype=float), index=idx)


def from_returns(rets, start=100.0):
    return np.concatenate([[start], start * np.cumprod(1 + np.asarray(rets))])


def test_daily_returns_and_volatility():
    r = np.random.default_rng(1).normal(0.0005, 0.01, 300)
    close = daily(from_returns(r))
    got = risk.daily_returns(close)
    assert got.to_numpy() == pytest.approx(r, rel=1e-9)
    assert risk.annualized_vol(got) == pytest.approx(np.std(r, ddof=1) * math.sqrt(252))
    assert risk.annualized_vol(got.iloc[:10]) is None


def test_cagr_calendar_years():
    idx = pd.DatetimeIndex(["2020-01-01", "2022-01-01"], tz=NY)
    s = pd.Series([100.0, 121.0], index=idx)
    years = 731 / 365.25
    assert risk.cagr(s) == pytest.approx(1.21 ** (1 / years) - 1)
    assert risk.cagr(s.iloc[:1]) is None


def test_sharpe_formula():
    r = pd.Series(np.random.default_rng(2).normal(0.0006, 0.012, 500))
    expect = (r.mean() * 252 - 0.04) / (r.std(ddof=1) * math.sqrt(252))
    assert risk.sharpe(r, 0.04) == pytest.approx(expect)
    assert risk.sharpe(pd.Series([0.0] * 50), 0.04) is None     # zero volatility


def test_drawdown_dates_and_recovery():
    close = daily([100, 110, 120, 90, 60, 80, 121, 130])
    dd = risk.drawdown(close)
    assert dd.max_dd == pytest.approx(60 / 120 - 1)
    assert dd.peak_date == close.index[2] and dd.trough_date == close.index[4]
    assert dd.recovery_date == close.index[6]
    assert dd.series.iloc[3] == pytest.approx(90 / 120 - 1) and dd.series.iloc[-1] == 0


def test_drawdown_not_recovered_and_monotonic():
    close = daily([100, 120, 80, 100, 110])
    dd = risk.drawdown(close)
    assert dd.recovery_date is None and dd.max_dd == pytest.approx(80 / 120 - 1)
    up = risk.drawdown(daily([1, 2, 3, 4]))
    assert up.max_dd == 0.0 and up.trough_date is None and up.note


def test_window_close_short_flag():
    s = daily(np.arange(1, 101))
    w, short = risk.window_close(s, 252)
    assert short and len(w) == 100
    w, short = risk.window_close(daily(np.arange(1, 400)), 252)
    assert not short and len(w) == 253


def test_beta_exact_on_weekly_returns():
    rb = np.random.default_rng(5).normal(0.002, 0.02, 60)
    bench = weekly(from_returns(rb))
    stock = weekly(from_returns(1.5 * rb + 0.001))
    b = risk.beta_vs(stock, bench)
    assert b.beta == pytest.approx(1.5) and b.r2 == pytest.approx(1.0) and b.weeks == 60


def test_beta_aligns_across_time_zones():
    rb = np.random.default_rng(9).normal(0, 0.02, 40)
    bench = weekly(from_returns(rb), tz=NY, hour=16)
    tokyo = weekly(from_returns(-0.5 * rb), tz="Asia/Tokyo", hour=15)
    b = risk.beta_vs(tokyo, bench)
    assert b.weeks == 40 and b.beta == pytest.approx(-0.5) and b.corr == pytest.approx(-1.0)


def test_beta_needs_26_weeks():
    rb = np.random.default_rng(4).normal(0, 0.02, 20)
    b = risk.beta_vs(weekly(from_returns(rb)), weekly(from_returns(rb)))
    assert b.beta is None and b.weeks == 20 and "26" in b.note


def test_beta_daily_input_resampled_to_fridays():
    r = np.random.default_rng(6).normal(0, 0.01, 400)
    bench = daily(from_returns(r))
    b = risk.beta_vs(bench, bench)
    assert b.beta == pytest.approx(1.0) and b.weeks >= 75


def test_compute_risk_window_and_assumed_rf():
    r = np.random.default_rng(8).normal(0.0004, 0.01, 1000)
    close = daily(from_returns(r))
    rep = risk.compute_risk(close, close, "1Y", None)
    assert rep.rf == risk.RF_FALLBACK and rep.rf_assumed and not rep.short_history
    assert rep.n_returns == 252
    tail = r[-252:]
    assert rep.volatility.value == pytest.approx(np.std(tail, ddof=1) * math.sqrt(252))
    assert rep.sharpe.value == pytest.approx((tail.mean() * 252 - risk.RF_FALLBACK) / rep.volatility.value)
    assert rep.beta.beta == pytest.approx(1.0)
    rep5 = risk.compute_risk(close, None, "5Y", 0.04)
    assert rep5.short_history and rep5.n_returns == 1000 and not rep5.rf_assumed
    assert rep5.beta.beta is None and rep5.beta.note


def test_compute_risk_tiny_history_never_raises():
    rep = risk.compute_risk(daily([10.0, 11.0]), None, "3Y", 0.04)
    assert rep.volatility.value is None and rep.sharpe.value is None
    assert rep.drawdown.max_dd == 0.0
    rep = risk.compute_risk(pd.Series(dtype=float), None)
    assert rep.n_returns == 0 and rep.drawdown.max_dd is None


def test_rolling_volatility():
    r = np.random.default_rng(10).normal(0, 0.01, 300)
    rv = risk.rolling_volatility(daily(from_returns(r)), 252)
    assert rv.dropna().iloc[-1] == pytest.approx(np.std(r[-252:], ddof=1) * math.sqrt(252))


def test_compute_risk_beta_uses_only_window_weeks():
    """Stock = 2x bench before the last 252 sessions, 0.5x inside them: 1Y beta must be ~0.5."""
    rb = np.random.default_rng(11).normal(0.0003, 0.01, 1000)
    rs = np.where(np.arange(1000) < 1000 - 252, 2.0 * rb, 0.5 * rb)
    bench, stock = daily(from_returns(rb)), daily(from_returns(rs))
    rep = risk.compute_risk(stock, bench, "1Y", 0.04)
    assert rep.beta.beta == pytest.approx(0.5, abs=0.05)
    assert 48 <= rep.beta.weeks <= 52
    full = risk.compute_risk(stock, bench, "5Y", 0.04)
    assert full.beta.beta > 1.0


def test_beta_daily_input_other_timezone_benchmark():
    """Tokyo-session benchmark vs a New York stock: weeks align by calendar Friday, beta ~1.5."""
    rb = np.random.default_rng(12).normal(0, 0.01, 400)
    bench = daily(from_returns(rb), tz="Asia/Tokyo")
    bench.index = bench.index - pd.Timedelta(hours=1)   # 15:00 Tokyo close
    stock = daily(from_returns(1.5 * rb))
    b = risk.beta_vs(stock, bench)
    assert b.beta == pytest.approx(1.5, abs=0.05) and b.weeks >= 75
