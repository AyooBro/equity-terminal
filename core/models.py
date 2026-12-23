"""Normalized data containers returned by core/data.py. The UI only sees these."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd


@dataclass(frozen=True)
class SearchMatch:
    """One ticker-search hit."""

    symbol: str
    name: str
    exchange: str
    quote_type: str          # EQUITY / ETF / INDEX / MUTUALFUND
    sector: str | None = None

    @property
    def label(self) -> str:
        """Dropdown text: 'AAPL · Apple Inc. · NMS (EQUITY)'."""
        return f"{self.symbol} · {self.name} · {self.exchange} ({self.quote_type})"


@dataclass
class CompanyProfile:
    """Header-card facts for one security. Missing numbers are None (UI shows N/A)."""

    symbol: str
    name: str
    quote_type: str                      # EQUITY / ETF / INDEX / MUTUALFUND
    exchange: str | None = None
    sector: str | None = None
    industry: str | None = None
    country: str | None = None
    website: str | None = None
    description: str | None = None       # first sentence(s) of business summary
    currency: str | None = None          # quote currency
    financial_currency: str | None = None
    price: float | None = None
    prev_close: float | None = None
    change: float | None = None
    change_pct: float | None = None      # fraction, 0.012 = +1.2%
    day_low: float | None = None
    day_high: float | None = None
    low_52w: float | None = None
    high_52w: float | None = None
    market_cap: float | None = None
    net_assets: float | None = None      # funds: total net assets (AUM)
    volume: float | None = None
    avg_volume: float | None = None
    first_trade: datetime | None = None  # UTC
    quote_time: datetime | None = None   # UTC, last regular-market trade
    exchange_tz: str | None = None
    is_fund: bool = False                # ETF / mutual fund / index: no DCF, no statements
    is_financial: bool = False           # bank / insurer: DCF not meaningful
    is_recent_ipo: bool = False          # listed < RECENT_IPO_DAYS ago
    missing: list[str] = field(default_factory=list)   # header fields that were N/A
    fetched_at: datetime | None = None   # UTC
    basic_only: bool = False             # Yahoo's full profile was empty: basics came from the price feed
    market_cap_estimated: bool = False   # market cap = latest share count × price (not Yahoo's figure)


@dataclass
class MacroQuote:
    """One macro-bar cell."""

    key: str
    label: str
    symbol: str
    last: float | None
    change: float | None                 # absolute change vs previous close
    change_pct: float | None             # fraction
    kind: str = "index"                  # "index" | "yield" | "fx"
    as_of: pd.Timestamp | None = None
    error: str | None = None


@dataclass
class PriceData:
    """OHLCV frame (columns open/high/low/close/volume, tz-aware DatetimeIndex)."""

    symbol: str
    interval: str                        # "5m", "15m", "60m", "1d", "1wk", "1mo"
    df: pd.DataFrame
    fetched_at: datetime | None = None

    @property
    def is_intraday(self) -> bool:
        """True for minute/hour bars (interval like '5m', '1h' is not; '1mo' is monthly)."""
        return self.interval.endswith("m") and self.interval != "1mo"


STATEMENT_KINDS = ("income", "balance", "cashflow")


@dataclass
class Financials:
    """Cleaned statements (see core.statements.clean_statement), in `currency` (financialCurrency).

    `annual` / `quarterly` map 'income' | 'balance' | 'cashflow' to a frame whose rows are
    yfinance line items and columns are period ends, oldest -> newest. Empty frame = N/A.
    """

    symbol: str
    currency: str | None
    annual: dict[str, pd.DataFrame] = field(default_factory=dict)
    quarterly: dict[str, pd.DataFrame] = field(default_factory=dict)
    ttm: dict[str, pd.DataFrame] = field(default_factory=dict)   # 'income' / 'cashflow', 1 column
    fetched_at: datetime | None = None

    def get(self, kind: str, quarterly: bool = False) -> pd.DataFrame:
        """Annual (or quarterly) frame for 'income' / 'balance' / 'cashflow'; empty frame when missing."""
        frames = self.quarterly if quarterly else self.annual
        return frames.get(kind, pd.DataFrame())

    @property
    def is_empty(self) -> bool:
        """True when every annual and quarterly statement is empty."""
        return all(f.empty for f in self.annual.values()) and all(f.empty for f in self.quarterly.values())


@dataclass
class Ratio:
    """One ratio-dashboard row. `value` is a float (fractions for percents) or None."""

    key: str
    label: str
    group: str
    value: float | None
    kind: str = "x"                       # "x" multiple, "pct" fraction, "num" plain, "days"
    history: list[float | None] = field(default_factory=list)   # annual, oldest -> newest
    history_labels: list[str] = field(default_factory=list)
    higher_is_better: bool | None = None  # None = neutral (no better/worse badge)
    formula: str = ""
    basis: str = ""                       # e.g. "TTM", "FY2025", "Yahoo"
    note: str | None = None               # why N/A, or caveat
    peer_median: float | None = None
    peer_count: int = 0
    # "same": our value vs peers' Yahoo value; "yahoo": both Yahoo basis;
    # "none": show the peer median but no better/worse verdict.
    peer_basis: str = "same"
    compare_value: float | None = None    # subject value used for the verdict
    verdict: str | None = None            # better / worse / in line / above / below
