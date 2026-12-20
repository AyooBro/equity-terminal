"""Chart-metadata fallback for an empty Ticker.info (cloud hosts)."""
import pandas as pd

from core.info_fallback import FALLBACK_SOURCE_KEY, chart_info, merge_info
from core.normalize import is_info_valid, profile_from_info

META = {
    "symbol": "AAPL", "instrumentType": "EQUITY", "longName": "Apple Inc.", "shortName": "Apple Inc.",
    "currency": "USD", "exchangeName": "NMS", "fullExchangeName": "NasdaqGS",
    "exchangeTimezoneName": "America/New_York", "regularMarketPrice": 337.76,
    "regularMarketDayHigh": 338.6, "regularMarketDayLow": 326.33, "regularMarketVolume": 145365100,
    "fiftyTwoWeekHigh": 360.83, "fiftyTwoWeekLow": 243.42,
    "regularMarketTime": pd.Timestamp("2026-12-18 16:00:00-0500", tz="America/New_York"),
    "firstTradeDate": pd.Timestamp("1980-12-12 09:30:00-0500", tz="America/New_York"),
}
CLOSES = pd.Series([320.0, 325.0, 328.7, 337.76])


def test_chart_info_builds_valid_profile():
    info = chart_info("AAPL", META, CLOSES)
    assert is_info_valid(info)
    assert info[FALLBACK_SOURCE_KEY] == "chart"
    assert info["regularMarketPreviousClose"] == 328.7
    assert info["firstTradeDateMilliseconds"] == int(META["firstTradeDate"].timestamp() * 1000)
    p = profile_from_info("AAPL", info)
    assert p is not None
    assert p.name == "Apple Inc." and p.exchange == "NasdaqGS" and p.currency == "USD"
    assert abs(p.change - (337.76 - 328.7)) < 1e-9
    assert p.market_cap is None and p.sector is None      # quoteSummary-only fields stay missing
    assert p.first_trade is not None and p.first_trade.year == 1980


def test_chart_info_empty_or_unknown():
    assert chart_info("ZZZZ", {}) == {}
    assert chart_info("ZZZZ", None) == {}
    assert chart_info("ZZZZ", {"symbol": "ZZZZ"}) == {}


def test_chart_info_one_close_no_prev():
    info = chart_info("AAPL", META, pd.Series([337.76]))
    assert "regularMarketPreviousClose" not in info


def test_merge_prefers_real_values():
    fb = chart_info("AAPL", META, CLOSES)
    merged = merge_info({"trailingPegRatio": None, "sector": "Technology", "longName": ""}, fb)
    assert merged["sector"] == "Technology"
    assert merged["longName"] == "Apple Inc."          # empty real value does not erase the fallback
    assert "trailingPegRatio" not in merged
