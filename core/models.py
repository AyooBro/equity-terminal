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
        return self.interval.endswith("m") and self.interval != "1mo"
