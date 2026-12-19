"""Risk metrics from dividend-adjusted daily closes (pure functions, no UI).

Conventions: daily simple returns r_t = close_t / close_{t−1} − 1; 252 trading days a
year; the risk-free rate is today's US 10-year yield applied to the whole window; beta
uses weekly (Friday-close) simple returns vs the S&P 500, aligned by calendar week, in
each series' own quote currency (so a non-USD stock's beta includes FX moves).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

TRADING_DAYS = 252
RISK_WINDOWS: dict[str, int] = {"1Y": 252, "3Y": 756, "5Y": 1260}   # trading days
DEFAULT_WINDOW = "3Y"
MIN_BETA_WEEKS = 26
FULL_BETA_WEEKS = 48       # fewer overlapping weekly returns (< ~1 year): beta gets a short-history note
MIN_RETURNS = 20                 # fewer daily returns than this -> no volatility / Sharpe
RF_FALLBACK = 0.0425             # used (and labelled "assumed") when ^TNX is unavailable


@dataclass
class Metric:
    """One risk number (fraction or plain ratio) with an optional caveat."""

    value: float | None
    note: str | None = None


@dataclass
class DrawdownStats:
    """Maximum peak-to-trough decline (a negative fraction) and its dates."""

    max_dd: float | None
    peak_date: pd.Timestamp | None = None
    trough_date: pd.Timestamp | None = None
    recovery_date: pd.Timestamp | None = None     # None = not recovered (yet)
    series: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))   # close / running peak − 1
    note: str | None = None


@dataclass
class BetaStats:
    """Weekly-return regression vs the benchmark."""

    beta: float | None
    corr: float | None = None
    r2: float | None = None
    weeks: int = 0
    note: str | None = None


@dataclass
class RiskReport:
    """Everything the risk tiles and drawdown chart need for one window."""

    window: str
    start: pd.Timestamp | None
    end: pd.Timestamp | None
    n_returns: int
    short_history: bool
    rf: float
    rf_assumed: bool
    volatility: Metric
    ann_return: Metric
    sharpe: Metric
    drawdown: DrawdownStats
    beta: BetaStats


def daily_returns(close: pd.Series) -> pd.Series:
    """Daily simple returns of the (adjusted) close; NaN closes are dropped first."""
    s = pd.to_numeric(close, errors="coerce").dropna()
    return s.pct_change().dropna()


def window_close(close: pd.Series, days: int) -> tuple[pd.Series, bool]:
    """Last `days` + 1 closes (= `days` daily returns). If history is shorter, all of it and flag=True."""
    s = pd.to_numeric(close, errors="coerce").dropna()
    if len(s) < days + 1:
        return s, True
    return s.iloc[-(days + 1):], False


def annualized_vol(returns: pd.Series) -> float | None:
    """std(daily returns, ddof=1) × √252."""
    r = returns.dropna()
    if len(r) < MIN_RETURNS:
        return None
    return float(r.std(ddof=1) * math.sqrt(TRADING_DAYS))


def cagr(close: pd.Series) -> float | None:
    """(last / first)^(1 / years) − 1 with years = calendar days / 365.25."""
    s = close.dropna()
    if len(s) < 2 or float(s.iloc[0]) <= 0 or float(s.iloc[-1]) <= 0:
        return None
    years = (s.index[-1] - s.index[0]).days / 365.25
    if years <= 0:
        return None
    return float((s.iloc[-1] / s.iloc[0]) ** (1.0 / years) - 1.0)


def sharpe(returns: pd.Series, rf: float) -> float | None:
    """(mean daily return × 252 − rf) / annualized volatility."""
    vol = annualized_vol(returns)
    if vol is None or vol == 0:
        return None
    return float((returns.dropna().mean() * TRADING_DAYS - rf) / vol)


def drawdown(close: pd.Series) -> DrawdownStats:
    """Drawdown series (close / running peak − 1) and the deepest one with peak/trough/recovery dates.

    Recovery = first close at or above the prior peak after the trough (None if not yet).
    """
    s = pd.to_numeric(close, errors="coerce").dropna()
    if len(s) < 2:
        return DrawdownStats(None, note="not enough history")
    dd = s / s.cummax() - 1.0
    trough = dd.idxmin()
    if float(dd.loc[trough]) >= 0:
        return DrawdownStats(0.0, series=dd, note="no decline from a prior high in this window")
    peak = s.loc[:trough].idxmax()
    after = s.loc[s.index > trough]
    rec = after[after >= float(s.loc[peak])]
    return DrawdownStats(float(dd.loc[trough]), peak, trough, rec.index[0] if len(rec) else None, dd)


def rolling_volatility(close: pd.Series, window: int = TRADING_DAYS) -> pd.Series:
    """Rolling annualized volatility of daily returns (std ddof=1 × √252) over `window` sessions."""
    r = daily_returns(close)
    return r.rolling(window, min_periods=window).std(ddof=1) * math.sqrt(TRADING_DAYS)


def weekly_returns(close: pd.Series) -> pd.Series:
    """Weekly simple returns from the last close of each calendar week (W-FRI).

    The index is converted to exchange-local calendar dates first, so Tokyo, London and
    New York weeks all get the same Friday label and line up.
    """
    s = pd.to_numeric(close, errors="coerce").dropna()
    if s.empty:
        return s
    idx = pd.DatetimeIndex(s.index)
    s = pd.Series(s.to_numpy(), index=(idx.tz_localize(None) if idx.tz is not None else idx).normalize())
    wk = s.resample("W-FRI").last()
    return wk.pct_change(fill_method=None).dropna()


def beta_vs(close: pd.Series, bench: pd.Series, start: pd.Timestamp | None = None) -> BetaStats:
    """beta = cov(stock, bench) / var(bench) on overlapping weekly returns; also corr and R².

    Only weeks ending on/after `start` (calendar date) are used. Needs ≥ MIN_BETA_WEEKS.
    """
    a, b = weekly_returns(close), weekly_returns(bench)
    if a.empty or b.empty:
        return BetaStats(None, note="benchmark history unavailable" if b.empty else "no weekly returns")
    both = pd.concat([a.rename("a"), b.rename("b")], axis=1, join="inner").dropna()
    if start is not None:
        s0 = pd.Timestamp(start)
        s0 = (s0.tz_localize(None) if s0.tz is not None else s0).normalize()
        both = both[both.index >= s0]
    n = len(both)
    if n < MIN_BETA_WEEKS:
        return BetaStats(None, weeks=n, note=f"only {n} overlapping weeks (need {MIN_BETA_WEEKS})")
    var_b = float(both["b"].var(ddof=1))
    if var_b == 0:
        return BetaStats(None, weeks=n, note="benchmark returns have no variance")
    beta = float(both["a"].cov(both["b"], ddof=1) / var_b)
    corr = float(both["a"].corr(both["b"]))
    note = (f"short history: only {n} weekly returns (under a year), so treat as rough"
            if n < FULL_BETA_WEEKS else None)
    return BetaStats(beta, corr, corr * corr if not math.isnan(corr) else None, n, note)


def compute_risk(close: pd.Series, bench: pd.Series | None, window: str = DEFAULT_WINDOW,
                 rf: float | None = None) -> RiskReport:
    """All risk metrics for one window of daily adjusted closes. Never raises on short/empty data."""
    days = RISK_WINDOWS.get(window, RISK_WINDOWS[DEFAULT_WINDOW])
    rf_assumed = rf is None
    rf_v = RF_FALLBACK if rf is None else float(rf)
    w, short = window_close(close, days)
    rets = daily_returns(w)
    n = len(rets)
    start = w.index[0] if len(w) else None
    end = w.index[-1] if len(w) else None
    short_note = f"only {n} trading days of history (window wants {days})" if short else None
    vol = annualized_vol(rets)
    vol_m = Metric(vol, short_note if vol is not None else f"needs ≥ {MIN_RETURNS} daily returns")
    ret = cagr(w)
    ret_note = short_note
    if ret is not None and n < TRADING_DAYS:
        ret_note = "under one year of data: annualizing exaggerates it"
    sh = sharpe(rets, rf_v)
    sh_m = Metric(sh, None if sh is not None else "needs volatility")
    dd = drawdown(w)
    if bench is None or bench.dropna().empty:
        beta = BetaStats(None, note="S&P 500 history unavailable")
    else:
        beta = beta_vs(w, bench, start)
    return RiskReport(window, start, end, n, short, rf_v, rf_assumed, vol_m, Metric(ret, ret_note), sh_m, dd, beta)
