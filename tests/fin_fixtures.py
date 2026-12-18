"""Shared offline fixtures shaped like real yfinance statement frames (not a test module).

Raw frames: rows = Title-Case line items, columns = tz-naive period-end Timestamps NEWEST
FIRST, float64; `stub` adds a mostly-NaN oldest column like yfinance's padded extra year.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from core.models import Financials
from core.ratio_context import build_context
from core.statements import clean_statement

FY = ["2025-12-31", "2024-12-31", "2023-12-31", "2022-12-31"]          # newest first
Q = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]


def raw(rows: dict[str, list[float | None]], dates: list[str], stub: dict[str, float] | None = None) -> pd.DataFrame:
    """yfinance-shaped frame; `rows` values follow `dates` (newest first)."""
    data = {pd.Timestamp(d): [np.nan if v is None else float(v) for v in vals]
            for d, vals in zip(dates, zip(*rows.values(), strict=True), strict=True)}
    df = pd.DataFrame(data, index=list(rows.keys()), dtype="float64")
    if stub is not None:
        stub_date = pd.Timestamp(dates[-1]) - pd.DateOffset(years=1)
        df[stub_date] = [stub.get(k, np.nan) for k in rows]
    return df


def income_rows(scale: float = 1.0) -> dict[str, list[float]]:
    s = scale
    return {
        "Total Revenue": [1000 * s, 900 * s, 800 * s, 700 * s],
        "Operating Revenue": [1000 * s, 900 * s, 800 * s, 700 * s],
        "Cost Of Revenue": [600 * s, 540 * s, 480 * s, 420 * s],
        "Gross Profit": [400 * s, 360 * s, 320 * s, 280 * s],
        "Operating Income": [200 * s, 180 * s, 160 * s, 140 * s],
        "EBIT": [210 * s, 190 * s, 170 * s, 150 * s],
        "EBITDA": [260 * s, 240 * s, 220 * s, 200 * s],
        "Interest Expense": [10 * s, 10 * s, 10 * s, 10 * s],
        "Pretax Income": [200 * s, 180 * s, 160 * s, 140 * s],
        "Tax Provision": [50 * s, 45 * s, 40 * s, 35 * s],
        "Net Income Common Stockholders": [150 * s, 135 * s, 120 * s, 105 * s],
        "Diluted EPS": [1.5, 1.35, 1.2, 1.05],
        "Diluted Average Shares": [100, 100, 100, 100],
    }


BALANCE = {
    "Total Assets": [2000, 1800, 1600, 1400],
    "Current Assets": [600, 550, 500, 450],
    "Current Liabilities": [300, 300, 300, 300],
    "Inventory": [100, 90, 80, 70],
    "Accounts Receivable": [150, 140, 130, 120],
    "Cash Cash Equivalents And Short Term Investments": [200, 180, 160, 140],
    "Total Debt": [500, 500, 500, 500],
    "Stockholders Equity": [1000, 900, 800, 700],
    "Invested Capital": [1500, 1400, 1300, 1200],
    "Ordinary Shares Number": [100, 100, 100, 100],
}

CASHFLOW = {
    "Operating Cash Flow": [220, 200, 180, 160],
    "Capital Expenditure": [-40, -40, -40, -40],
    "Free Cash Flow": [180, 160, 140, 120],
    "Cash Dividends Paid": [-50, -45, -40, -35],
}

Q_INCOME = {
    "Total Revenue": [270, 260, 250, 255, 240],
    "Gross Profit": [108, 104, 100, 102, 96],
    "Operating Income": [54, 52, 50, 51, 48],
    "Net Income Common Stockholders": [40, 38, 36, 39, 35],
}


def annual(rows: dict, stub: dict | None = None, dates: list[str] = FY) -> pd.DataFrame:
    return clean_statement(raw(rows, dates, stub))


def make_fin(*, income: dict | None = None, balance: dict | None = None, cashflow: dict | None = None,
             q_income: dict | None = None, q_balance: dict | None = None, q_cashflow: dict | None = None,
             ttm_income: dict | None = None, ttm_cashflow: dict | None = None, currency: str = "USD",
             fy_dates: list[str] = FY, q_dates: list[str] = Q, ttm_date: str = "2026-09-30") -> Financials:
    """Financials from row dicts (None = statement absent / empty frame)."""
    def a(rows: dict | None) -> pd.DataFrame:
        return clean_statement(raw(rows, fy_dates[:len(next(iter(rows.values())))])) if rows else pd.DataFrame()

    def q(rows: dict | None) -> pd.DataFrame:
        return clean_statement(raw(rows, q_dates[:len(next(iter(rows.values())))])) if rows else pd.DataFrame()

    def t(rows: dict | None) -> pd.DataFrame:
        return clean_statement(raw({k: [v] for k, v in rows.items()}, [ttm_date])) if rows else pd.DataFrame()

    return Financials(
        symbol="TEST", currency=currency,
        annual={"income": a(income), "balance": a(balance), "cashflow": a(cashflow)},
        quarterly={"income": q(q_income), "balance": q(q_balance), "cashflow": q(q_cashflow)},
        ttm={"income": t(ttm_income), "cashflow": t(ttm_cashflow)},
    )


def closes(values_by_date: dict[str, float]) -> pd.Series:
    """Daily close series (naive DatetimeIndex)."""
    s = pd.Series({pd.Timestamp(k): float(v) for k, v in values_by_date.items()})
    return s.sort_index()


def ctx_for(fin: Financials, *, price: float | None = 20.0, market_cap: float | None = 2000.0,
            quote_ccy: str | None = "USD", is_financial: bool = False, closes_s: pd.Series | None = None,
            fx: pd.Series | None = None):
    return build_context(fin, price=price, market_cap=market_cap, quote_ccy=quote_ccy,
                         is_financial=is_financial, closes=closes_s, fx=fx)


def base_fin(**over) -> Financials:
    kw = dict(income=income_rows(), balance=BALANCE, cashflow=CASHFLOW)
    kw.update(over)
    return make_fin(**kw)


def by_key(ratios) -> dict:
    return {r.key: r for r in ratios}


def snap(sym: str, cap: float | None = 10e9, name: str | None = None, **metrics: float | None):
    """PeerSnapshot with Yahoo-basis metrics given as keyword args (pe=12.0, ev_ebitda=9.5, ...)."""
    from core.peers import PeerSnapshot
    return PeerSnapshot(symbol=sym, name=name or sym, market_cap=cap, currency="USD", metrics=dict(metrics))


def peers_with(key: str, values: list[float | None]) -> list:
    """One peer per value of a single metric (P1, P2, ...), descending market cap."""
    return [snap(f"P{i + 1}", cap=(len(values) - i) * 1e9, **{key: v}) for i, v in enumerate(values)]
