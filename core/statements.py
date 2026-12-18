"""Pure helpers for financial statements (no network, no UI).

Normalized statement frames: rows = yfinance line-item names, columns = period-end
Timestamps sorted OLDEST -> NEWEST, float values in the filer's financial currency.
Columns that are entirely NaN (yfinance pads an extra oldest year) are dropped.
"""
from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd

from core.fmt import is_missing

STUB_MIN_FILL = 0.5   # keep a period only if it has >= 50% of the fullest period's rows

# Canonical name -> yfinance row names to try, in order.
ROWS: dict[str, tuple[str, ...]] = {
    # income statement
    "revenue": ("Total Revenue", "Operating Revenue"),
    "cogs": ("Cost Of Revenue", "Reconciled Cost Of Revenue"),
    "gross_profit": ("Gross Profit",),
    "operating_income": ("Operating Income", "Total Operating Income As Reported"),
    "ebit": ("EBIT",),
    "ebitda": ("EBITDA", "Normalized EBITDA"),
    "net_income": ("Net Income Common Stockholders", "Net Income",
                   "Net Income From Continuing Operation Net Minority Interest"),
    "eps_diluted": ("Diluted EPS", "Basic EPS"),
    "shares_diluted": ("Diluted Average Shares", "Basic Average Shares"),
    "interest_expense": ("Interest Expense", "Interest Expense Non Operating"),
    "pretax_income": ("Pretax Income",),
    "tax_provision": ("Tax Provision",),
    "tax_rate": ("Tax Rate For Calcs",),
    "d_and_a": ("Reconciled Depreciation", "Depreciation And Amortization"),
    # balance sheet
    "total_assets": ("Total Assets",),
    "current_assets": ("Current Assets",),
    "current_liabilities": ("Current Liabilities",),
    "inventory": ("Inventory",),
    "receivables": ("Accounts Receivable", "Receivables"),          # trade receivables (DSO)
    "receivables_total": ("Receivables", "Accounts Receivable"),    # incl. non-trade (quick ratio, as Yahoo)
    "payables": ("Accounts Payable", "Payables"),
    "cash": ("Cash And Cash Equivalents", "Cash Financial"),
    "cash_sti": ("Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"),
    "total_debt": ("Total Debt",),
    "long_term_debt": ("Long Term Debt",),
    "current_debt": ("Current Debt",),
    "net_debt": ("Net Debt",),
    "current_debt_lease": ("Current Debt And Capital Lease Obligation", "Current Debt"),
    "minority": ("Minority Interest",),
    "preferred": ("Preferred Stock",),
    "equity_investments": ("Long Term Equity Investment",),   # equity-method stakes (income outside EBIT)
    "equity": ("Stockholders Equity", "Common Stock Equity"),
    "invested_capital": ("Invested Capital",),
    # cash flow
    "cfo": ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities"),
    "capex": ("Capital Expenditure",),
    "change_wc": ("Change In Working Capital",),          # cash-flow sign: negative = cash used
    "cf_d_and_a": ("Depreciation And Amortization", "Depreciation Amortization Depletion"),
    "fcf": ("Free Cash Flow",),
    "cfi": ("Investing Cash Flow", "Cash Flow From Continuing Investing Activities"),
    "cff": ("Financing Cash Flow", "Cash Flow From Continuing Financing Activities"),
    "dividends_paid": ("Cash Dividends Paid", "Common Stock Dividend Paid"),
    "buybacks": ("Repurchase Of Capital Stock", "Common Stock Payments"),
    "fx_effect": ("Effect Of Exchange Rate Changes",),
    "begin_cash": ("Beginning Cash Position",),
    "end_cash": ("End Cash Position",),
}

# Rows emphasized (bold) in the full statement tables.
KEY_ROWS = {"Total Revenue", "Gross Profit", "Operating Income", "EBITDA", "Net Income Common Stockholders",
            "Net Income", "Diluted EPS", "Total Assets", "Total Liabilities Net Minority Interest",
            "Stockholders Equity", "Total Debt", "Net Debt", "Operating Cash Flow", "Investing Cash Flow",
            "Financing Cash Flow", "Free Cash Flow", "Capital Expenditure"}


def clean_statement(raw: pd.DataFrame | None) -> pd.DataFrame:
    """Normalize one raw yfinance statement frame (see module docstring). Never raises."""
    if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    try:
        df.columns = pd.to_datetime(df.columns, errors="coerce")
    except (TypeError, ValueError):
        return pd.DataFrame()
    df = df.loc[:, df.columns.notna()]
    df = df.apply(pd.to_numeric, errors="coerce").astype(float)
    df = df[~df.index.duplicated(keep="first")]
    counts = df.notna().sum(axis=0)
    if counts.empty or counts.max() == 0:
        return pd.DataFrame()
    # Stub periods: yfinance pads the oldest year / newest quarters with a few stray rows.
    df = df.loc[:, counts >= STUB_MIN_FILL * counts.max()]
    return df.sort_index(axis=1)


def row(df: pd.DataFrame, key: str) -> pd.Series:
    """Series for canonical `key` (first matching yfinance row with any data), else all-NaN."""
    names = ROWS.get(key, (key,))
    if df is None or df.empty:
        return pd.Series(dtype=float)
    for name in names:
        if name in df.index:
            s = df.loc[name]
            if isinstance(s, pd.DataFrame):
                s = s.iloc[0]
            if s.notna().any():
                return s.astype(float)
    return pd.Series(np.nan, index=df.columns, dtype=float)


def revenue(income: pd.DataFrame) -> tuple[pd.Series, bool]:
    """Revenue series plus a data-quality flag.

    Yahoo sometimes reports a bad 'Total Revenue' (negative, or below Gross Profit; seen
    for KLAR). Per period, fall back to 'Operating Revenue' when it is positive and the
    total is not; the flag is True when any period was replaced.
    """
    total = row(income, "revenue")
    if income is None or income.empty or "Operating Revenue" not in income.index:
        return total, False
    op = income.loc["Operating Revenue"].astype(float)
    gp = row(income, "gross_profit")
    bad = total.isna() | (total <= 0) | (gp.notna() & (total < gp))
    use_op = bad & op.notna() & (op > 0)
    if not use_op.any():
        return total, False
    return total.where(~use_op, op), True


def latest(series: pd.Series) -> float | None:
    """Most recent non-NaN value (series ordered oldest -> newest)."""
    s = series.dropna() if series is not None else pd.Series(dtype=float)
    return float(s.iloc[-1]) if len(s) else None


def safe_div(num: float | None, den: float | None) -> float | None:
    """num / den, or None when either is missing or den == 0."""
    if is_missing(num) or is_missing(den) or float(den) == 0:
        return None
    return float(num) / float(den)


def div_series(num: pd.Series, den: pd.Series) -> pd.Series:
    """Element-wise num / den aligned on index; zero or missing denominators give NaN."""
    num, den = num.astype(float).align(den.astype(float), join="outer")
    den = den.where(den != 0)
    return num / den


def avg_series(s: pd.Series) -> pd.Series:
    """Average of each period and the prior one (first period uses its own value)."""
    s = s.astype(float)
    prev = s.shift(1)
    return ((s + prev) / 2).fillna(s)


def growth(cur: float | None, prev: float | None) -> float | None:
    """Simple growth cur/prev - 1; None if missing or prior value <= 0 (not meaningful)."""
    if is_missing(cur) or is_missing(prev) or float(prev) <= 0:
        return None
    return float(cur) / float(prev) - 1.0


def cagr(series: pd.Series, years: int) -> float | None:
    """CAGR over `years` using the last value and the value `years` periods earlier.

    Needs years+1 consecutive annual points; None if either endpoint is missing or <= 0.
    """
    s = series if series is not None else pd.Series(dtype=float)
    if years <= 0 or len(s) < years + 1:
        return None
    start, end = s.iloc[-(years + 1)], s.iloc[-1]   # positional: a missing year is not skipped
    if is_missing(start) or is_missing(end):
        return None
    start, end = float(start), float(end)
    if start <= 0 or end <= 0:
        return None
    return (end / start) ** (1.0 / years) - 1.0


def yoy_series(s: pd.Series) -> pd.Series:
    """Period-over-period growth series (NaN when prior <= 0 or missing)."""
    s = s.astype(float)
    prev = s.shift(1)
    out = s / prev - 1.0
    return out.where(prev > 0)


def period_labels(cols: Iterable[pd.Timestamp], quarterly: bool = False) -> list[str]:
    """'FY2025' for annual columns, '2025-Q3' style (calendar quarter of period end) for quarterly."""
    out = []
    for c in cols:
        ts = pd.Timestamp(c)
        out.append(f"{ts.year}-Q{(ts.month - 1) // 3 + 1}" if quarterly else f"FY{ts.year}")
    return out


def ttm_flow(quarterly: pd.DataFrame, key: str) -> float | None:
    """Trailing-twelve-month sum of the last 4 quarters for a flow item (income / cash flow)."""
    if quarterly is None or quarterly.empty:
        return None
    return ttm_sum(row(quarterly, key), quarterly.columns[-1])


def ttm_sum(series: pd.Series, latest_period: pd.Timestamp) -> float | None:
    """Sum of the last 4 quarterly values; None unless they include `latest_period` and span <= ~1 year."""
    s = series.dropna()
    if len(s) < 4 or s.index[-1] != latest_period:   # need the latest quarter itself
        return None
    last4 = s.iloc[-4:]
    span_days = (last4.index[-1] - last4.index[0]).days
    if span_days > 300:   # not 4 consecutive quarters (gap in data)
        return None
    return float(last4.sum())


def change_vs_abs(cur: float | None, prev: float | None) -> float | None:
    """(cur - prev) / |prev| for statement tables; None if missing, prev == 0 or the sign flips."""
    if is_missing(cur) or is_missing(prev) or float(prev) == 0:
        return None
    if (float(cur) < 0) != (float(prev) < 0) and float(cur) != 0:
        return None
    return (float(cur) - float(prev)) / abs(float(prev))


def year_ago_index(cols: list[pd.Timestamp], window: tuple[int, int] = (300, 430)) -> list[int | None]:
    """For each period, the position of the period `window` days earlier (default ~1 year), else None.

    Matching by date (not position) stays correct for quarterly data with gaps; pass
    window=(60, 120) for the prior quarter.
    """
    lo, hi = window
    out: list[int | None] = []
    for i, c in enumerate(cols):
        match = None
        for j in range(i - 1, -1, -1):
            gap = (pd.Timestamp(c) - pd.Timestamp(cols[j])).days
            if lo <= gap <= hi:
                match = j
                break
            if gap > hi:
                break
        out.append(match)
    return out


def with_yoy(df: pd.DataFrame, max_periods: int = 5,
             window: tuple[int, int] = (300, 430)) -> list[tuple[str, list[float | None], list[float | None]]]:
    """Rows for a statement table: (line item, values oldest->newest, change fractions vs the prior period).

    `window` picks the comparison period by date: ~1 year (YoY, default) or (60, 120) for QoQ.

    Uses the last `max_periods` columns for display but the full frame to find each
    column's year-ago period. Rows are returned top-down (yfinance lists them bottom-up)
    and entirely-empty rows are dropped. YoY uses change_vs_abs (sign-aware).
    """
    if df is None or df.empty:
        return []
    cols = list(df.columns)
    prior = year_ago_index(cols, window)
    shown = list(range(max(0, len(cols) - max_periods), len(cols)))
    out = []
    for name in reversed(list(df.index)):
        vals = df.loc[name]
        if isinstance(vals, pd.DataFrame):
            vals = vals.iloc[0]
        allv = [None if is_missing(x) else float(x) for x in vals.tolist()]
        v = [allv[i] for i in shown]
        if all(x is None for x in v):
            continue
        y = [change_vs_abs(allv[i], allv[prior[i]]) if prior[i] is not None else None for i in shown]
        out.append((str(name), v, y))
    return out
