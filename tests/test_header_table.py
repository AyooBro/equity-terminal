"""Header card: vertical table rows, estimated market cap, basics-only note."""
from datetime import datetime, timezone

import pandas as pd

from core.info_fallback import chart_info
from core.normalize import profile_from_info
from ui.sections import header

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
FULL = {"symbol": "AAPL", "quoteType": "EQUITY", "longName": "Apple Inc.", "currency": "USD",
        "fullExchangeName": "NasdaqGS", "sector": "Technology", "industry": "Consumer Electronics",
        "country": "United States", "longBusinessSummary": "Apple Inc. designs smartphones. More text.",
        "regularMarketPrice": 341.54, "regularMarketPreviousClose": 337.76, "marketCap": 4.96e12,
        "regularMarketVolume": 32.48e6, "averageVolume": 44.3e6, "regularMarketDayLow": 340.72,
        "regularMarketDayHigh": 345.6, "fiftyTwoWeekLow": 243.42, "fiftyTwoWeekHigh": 360.83,
        "firstTradeDateMilliseconds": 345479400000}


def test_table_rows_and_about():
    html = header._table(profile_from_info("AAPL", FULL, now=NOW))
    for label in ("Exchange", "Sector", "Industry", "Country", "Market cap", "Volume", "Avg volume", "Prev close",
                  "Day range", "52-week range", "Listed since", "About"):
        assert f">{label}<" in html
    assert "$4.96T" in html and "Apple Inc. designs smartphones." in html
    assert "% of range" in html and "estimated" not in html


def test_basic_only_estimated_cap_and_note():
    meta = {"symbol": "AAPL", "instrumentType": "EQUITY", "longName": "Apple Inc.", "currency": "USD",
            "regularMarketPrice": 341.54, "fiftyTwoWeekLow": 243.42, "fiftyTwoWeekHigh": 360.83}
    info = chart_info("AAPL", meta, pd.Series([337.76, 341.54]), shares=14.5e9)
    p = profile_from_info("AAPL", info, now=NOW)
    assert p.basic_only and p.market_cap_estimated
    html = header._table(p)
    assert "estimated" in html and "Yahoo sent only basic data" in html
    assert ">Sector<" in html          # row kept, value N/A


def test_fund_has_no_sector_rows():
    etf = {**FULL, "quoteType": "ETF", "totalAssets": 6e11}
    html = header._table(profile_from_info("SPY", etf, now=NOW))
    assert ">Sector<" not in html and ">Net assets<" in html
