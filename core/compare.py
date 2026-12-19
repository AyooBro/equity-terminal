"""Compare mode (pure): metric spec, side-by-side table with best/worst, factor scores, rebased performance.

All ratio metrics come from Yahoo `info` via `peers.yahoo_metrics` for every ticker, so the
comparison is on one basis ("Yahoo basis"). Price metrics use dividend-adjusted daily closes; the 1Y return
is the calendar-window return of the price chart (`calendar_return`), so the tear sheet's price caption, the
summary and this table quote one number.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from core import risk
from core.fmt import is_missing
from core.peers import yahoo_metrics
from core.prices import YEAR_MONTHS, calendar_return, rebase_to_100, slice_daily

MAX_TICKERS = 4
ONE_YEAR_DAYS = risk.RISK_WINDOWS["1Y"]      # 252 sessions
MIN_YEAR_FRACTION = 0.9                      # need >= 90% of a year of closes for 1Y metrics
STALE_DAYS = 10                              # carry a close forward at most 10 calendar days (holidays, not delistings)
GROUPS = ("Market", "Valuation", "Growth", "Profitability", "Health", "Dividends")


@dataclass(frozen=True)
class MetricSpec:
    """One comparable metric. kind: 'x' multiple, 'pct' fraction, 'num' plain, 'big' money."""

    key: str
    label: str
    kind: str
    higher_is_better: bool | None     # None = neutral (no best/worst)
    group: str
    source: str                       # formula / source text for the hover title


METRICS: list[MetricSpec] = [
    MetricSpec("mcap", "Market cap", "big", None, "Market",
               "Yahoo marketCap in the quote's major unit (funds: total net assets)"),
    MetricSpec("ret_1y", "1Y return", "pct", True, "Market",
               "Calendar 1Y: last close ÷ first close on/after the same date a year earlier − 1 (dividend-adjusted); "
               "same window as the price chart's 1Y range. N/A with less than a year of history"),
    MetricSpec("vol_1y", "1Y volatility", "pct", None, "Market",
               "std of daily returns over the last 252 sessions × √252"),
    MetricSpec("mdd_1y", "Max drawdown 1Y", "pct", True, "Market",
               "Deepest close / running peak − 1 over 252 sessions (less negative = better)"),
    MetricSpec("beta", "Beta", "num", None, "Market",
               "Yahoo beta (5-year monthly vs S&P 500), as published by Yahoo; N/A where Yahoo has none "
               "(funds and indices; SPY is the S&P 500 proxy itself, beta 1 by definition)"),
    MetricSpec("pe", "P/E", "x", False, "Valuation", "Yahoo trailingPE (price ÷ TTM EPS); non-positive dropped"),
    MetricSpec("fwd_pe", "Forward P/E", "x", False, "Valuation",
               "Yahoo forwardPE (price ÷ next-FY consensus EPS); non-positive dropped"),
    MetricSpec("ev_ebitda", "EV/EBITDA", "x", False, "Valuation",
               "Yahoo enterpriseToEbitda; non-positive dropped; n/m for banks/insurers"),
    MetricSpec("ps", "P/S", "x", False, "Valuation", "Yahoo priceToSalesTrailing12Months"),
    MetricSpec("pb", "P/B", "x", False, "Valuation", "Yahoo priceToBook"),
    MetricSpec("rev_growth", "Revenue growth", "pct", True, "Growth",
               "Yahoo revenueGrowth: most recent quarter vs the same quarter a year ago"),
    MetricSpec("eps_growth", "EPS growth", "pct", True, "Growth",
               "Yahoo earningsGrowth: most recent quarter vs the same quarter a year ago"),
    MetricSpec("gross_margin", "Gross margin", "pct", True, "Profitability", "Yahoo grossMargins (TTM)"),
    MetricSpec("op_margin", "Operating margin", "pct", True, "Profitability", "Yahoo operatingMargins (MRQ)"),
    MetricSpec("net_margin", "Net margin", "pct", True, "Profitability", "Yahoo profitMargins (TTM)"),
    MetricSpec("roe", "ROE", "pct", True, "Profitability", "Yahoo returnOnEquity (TTM)"),
    MetricSpec("roa", "ROA", "pct", True, "Profitability", "Yahoo returnOnAssets (TTM)"),
    MetricSpec("current", "Current ratio", "x", True, "Health",
               "Yahoo currentRatio (current assets ÷ current liabilities); n/m for banks"),
    MetricSpec("de", "Debt / equity", "x", False, "Health", "Yahoo debtToEquity ÷ 100"),
    MetricSpec("nd_ebitda", "Net debt / EBITDA", "x", False, "Health",
               "(Yahoo totalDebt − totalCash) ÷ ebitda; n/m for banks or non-positive EBITDA"),
    MetricSpec("div_yield", "Dividend yield", "pct", None, "Dividends",
               "Yahoo dividendYield (annual dividend ÷ price; trailingAnnualDividendYield if missing)"),
]
SPEC_BY_KEY = {m.key: m for m in METRICS}

# Factor -> metric -> (value scoring 0, value scoring 100); linear in between, clipped to 0–100.
SCORE_ANCHORS: dict[str, dict[str, tuple[float, float]]] = {
    "valuation": {"pe": (40.0, 10.0), "ev_ebitda": (25.0, 6.0), "ps": (10.0, 1.0)},
    "growth": {"rev_growth": (-0.10, 0.25), "eps_growth": (-0.20, 0.30)},
    "profitability": {"op_margin": (0.0, 0.35), "net_margin": (0.0, 0.25), "roe": (0.0, 0.30)},
    "health": {"current": (0.8, 2.0), "de": (2.5, 0.0), "nd_ebitda": (4.0, 0.0)},
}
FACTORS = tuple(SCORE_ANCHORS)


@dataclass
class Row:
    """One table row: values per ticker plus the unique best / worst ticker (or None)."""

    key: str
    label: str
    kind: str
    group: str
    values: dict[str, float | None] = field(default_factory=dict)
    best: str | None = None
    worst: str | None = None
    title: str = ""


def _num(v: Any) -> float | None:
    """Float, or None for None/NaN/inf/non-numeric."""
    return None if is_missing(v) else float(v)


def range_returns(closes: dict[str, pd.Series], months: int) -> dict[str, float | None]:
    """`calendar_return` per ticker over `months` (each on its own last close, as on its price chart)."""
    return {sym: calendar_return(s, months) for sym, s in closes.items()}


def price_metrics(close: pd.Series | None) -> dict[str, float | None]:
    """Calendar 1Y return, plus volatility and max drawdown over the last 252 sessions (None when short)."""
    out: dict[str, float | None] = {"ret_1y": None, "vol_1y": None, "mdd_1y": None}
    if close is None:
        return out
    out["ret_1y"] = calendar_return(close, YEAR_MONTHS)
    win, short = risk.window_close(close, ONE_YEAR_DAYS)
    if short and len(win) < MIN_YEAR_FRACTION * ONE_YEAR_DAYS:
        return out
    out["vol_1y"] = risk.annualized_vol(risk.daily_returns(win))
    out["mdd_1y"] = risk.drawdown(win).max_dd
    return out


def metrics_for(info: dict[str, Any] | None, close: pd.Series | None,
                market_cap: float | None) -> dict[str, float | None]:
    """All METRICS keys for one ticker from Yahoo info + daily closes (missing → None).

    Non-positive multiples (P/E, EV/EBITDA, P/S, P/B …) are already None from `yahoo_metrics`.
    """
    info = info or {}
    ym = yahoo_metrics(info)
    out: dict[str, float | None] = {m.key: _num(ym.get(m.key)) for m in METRICS if m.key in ym}
    out.update(price_metrics(close))
    out["mcap"] = _num(market_cap)
    out["beta"] = _num(info.get("beta"))
    # Yahoo's trailingAnnualDividendYield divides a GBP/USD dividend by a GBp price for London listings
    # (SHEL.L 0.04% instead of ~3.4%); dividendYield (in percent) is right across markets.
    dy = _num(info.get("dividendYield"))
    if dy is not None:
        out["div_yield"] = dy / 100.0
    return {m.key: out.get(m.key) for m in METRICS}


def _unique(values: dict[str, float], target: float) -> str | None:
    """The only ticker holding `target`, or None when several share it."""
    hits = [s for s, v in values.items() if v == target]
    return hits[0] if len(hits) == 1 else None


def build_table(data: dict[str, dict[str, float | None]]) -> list[Row]:
    """Rows in METRICS order. best/worst set only for directional metrics with ≥2 distinct values;
    a value shared by several tickers at the top (or bottom) gets no highlight."""
    rows: list[Row] = []
    for m in METRICS:
        vals = {sym: _num(d.get(m.key)) for sym, d in data.items()}
        row = Row(m.key, m.label, m.kind, m.group, vals, title=m.source)
        present = {s: v for s, v in vals.items() if v is not None}
        if m.higher_is_better is not None and len(present) >= 2:
            hi, lo = max(present.values()), min(present.values())
            if hi != lo:
                top, bottom = (hi, lo) if m.higher_is_better else (lo, hi)
                row.best, row.worst = _unique(present, top), _unique(present, bottom)
        rows.append(row)
    return rows


def anchor_score(value: float | None, worst: float, best: float) -> float | None:
    """Linear 0–100 score between the worst and best anchors (either direction), clipped."""
    if value is None or worst == best:
        return None
    s = (value - worst) / (best - worst) * 100.0
    return max(0.0, min(100.0, s))


def scores(data: dict[str, dict[str, float | None]]) -> dict[str, dict[str, float | None]]:
    """Per ticker, per factor: mean of the available metric scores (None if none available)."""
    out: dict[str, dict[str, float | None]] = {}
    for sym, d in data.items():
        out[sym] = {}
        for factor, anchors in SCORE_ANCHORS.items():
            got = [anchor_score(_num(d.get(k)), w, b) for k, (w, b) in anchors.items()]
            got = [g for g in got if g is not None]
            out[sym][factor] = sum(got) / len(got) if got else None
    return out


def strongest(factor_scores: dict[str, float | None]) -> tuple[str, float] | None:
    """(factor, score) with the highest score, or None when every factor is missing."""
    present = [(f, s) for f, s in factor_scores.items() if s is not None]
    return max(present, key=lambda t: t[1]) if present else None


def _date_index(s: pd.Series) -> pd.Series:
    """Re-key a close series by exchange-local calendar date (tz dropped), one value per date.
    Non-positive closes are bad data (a price cannot be ≤ 0) and would break the rebase, so they are dropped."""
    s = pd.to_numeric(s, errors="coerce").dropna()
    s = s[s > 0]
    idx = pd.DatetimeIndex(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)            # wall-clock time in the exchange's own zone
    out = pd.Series(s.to_numpy(), index=idx.normalize())
    return out[~out.index.duplicated(keep="last")].sort_index()


def perf_frame(closes: dict[str, pd.Series], months: int | None) -> pd.DataFrame:
    """Daily closes rebased to 100 at the first date (within the last `months`) where every ticker
    has data. Series are aligned on exchange-local dates and forward-filled across other exchanges'
    holidays. Columns keep the dict's order; empty frame when there is no common start."""
    series = {sym: _date_index(s) for sym, s in closes.items() if s is not None}
    series = {sym: s for sym, s in series.items() if not s.empty}
    if not series:
        return pd.DataFrame()
    df = pd.DataFrame(series).sort_index().ffill()
    for sym, s in series.items():                 # do not extend a series that stopped trading
        df.loc[df.index > s.index[-1] + pd.Timedelta(days=STALE_DAYS), sym] = float("nan")
    df.index.name = "date"
    df = slice_daily(df, months)
    complete = df.notna().all(axis=1)
    if not complete.any():
        return pd.DataFrame(columns=list(series))
    df = df.loc[complete.idxmax():]
    return pd.DataFrame({c: rebase_to_100(df[c]) for c in df.columns}, index=df.index)


def perf_returns(frame: pd.DataFrame) -> dict[str, float | None]:
    """Total return over the rebased frame per ticker (last / 100 − 1)."""
    out: dict[str, float | None] = {}
    for c in frame.columns:
        s = frame[c].dropna()
        out[c] = float(s.iloc[-1] / 100.0 - 1.0) if len(s) >= 2 else None
    return out
