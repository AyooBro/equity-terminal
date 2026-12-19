"""Offline tests for core/normalize.py: symbols, descriptions, info validity, profiles (hand-built fixtures).

History/range tests: test_normalize_history.py; search: test_normalize_search.py; quote types: test_normalize_types.py.
"""
from datetime import datetime, timedelta, timezone

import pytest

from core.normalize import (
    is_info_valid,
    looks_like_symbol,
    normalize_symbol,
    profile_from_info,
    short_description,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def epoch_ms(dt):
    return int(dt.timestamp() * 1000)


# ---------------------------------------------------------------- symbols

@pytest.mark.parametrize("raw, expected", [
    ("BRK.B", "BRK-B"),
    ("bf.b", "BF-B"),
    ("BP.L", "BP.L"),
    ("7203.T", "7203.T"),
    ("  aapl \n", "AAPL"),
    ("msft", "MSFT"),
    ("^gspc", "^GSPC"),
    (None, ""),
    ("", ""),
])
def test_normalize_symbol(raw, expected):
    assert normalize_symbol(raw) == expected


@pytest.mark.parametrize("raw", ["AAPL", "aapl", "BRK-B", "BP.L", "7203.T", "^GSPC", "EURUSD=X"])
def test_looks_like_symbol_true(raw):
    assert looks_like_symbol(raw) is True


@pytest.mark.parametrize("raw", ["jp morgan", "apple inc", "", None, "   "])
def test_looks_like_symbol_false(raw):
    assert looks_like_symbol(raw) is False


# ---------------------------------------------------------------- short_description

def test_short_description_first_sentence():
    text = "Acme makes widgets. It also sells gadgets."
    assert short_description(text) == "Acme makes widgets."


def test_short_description_inc_does_not_split():
    text = ("Apple Inc. designs, manufactures, and markets smartphones worldwide. "
            "The company also sells services.")
    assert short_description(text) == "Apple Inc. designs, manufactures, and markets smartphones worldwide."


def test_short_description_collapses_whitespace():
    assert short_description("  Acme   makes\n widgets.  More.") == "Acme makes widgets."


def test_short_description_no_period_returns_whole_text():
    assert short_description("Acme makes widgets") == "Acme makes widgets"


def test_short_description_truncates_with_ellipsis():
    text = " ".join(["word"] * 100) + "."
    out = short_description(text, max_chars=50)
    assert out.endswith("…")
    assert len(out) <= 51
    assert out[:-1] == out[:-1].rstrip()
    assert out[:-1].split(" ")[-1] == "word"   # cut on a word boundary


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_short_description_empty(raw):
    assert short_description(raw) is None


# ---------------------------------------------------------------- is_info_valid

def test_is_info_valid_unknown_symbol_shape():
    assert is_info_valid({"trailingPegRatio": None}) is False


def test_is_info_valid_quote_type_none():
    assert is_info_valid({"quoteType": "NONE", "regularMarketPrice": 10.0}) is False


def test_is_info_valid_missing_price():
    assert is_info_valid({"quoteType": "EQUITY", "symbol": "XYZ"}) is False


def test_is_info_valid_none_and_empty():
    assert is_info_valid(None) is False
    assert is_info_valid({}) is False


def test_is_info_valid_ok():
    assert is_info_valid({"quoteType": "EQUITY", "regularMarketPrice": 190.0}) is True
    assert is_info_valid({"quoteType": "EQUITY", "currentPrice": 190.0}) is True


# ---------------------------------------------------------------- profile_from_info

def aapl_info(**overrides):
    info = {
        "symbol": "AAPL",
        "quoteType": "EQUITY",
        "longName": "Apple Inc.",
        "shortName": "Apple Inc.",
        "fullExchangeName": "NasdaqGS",
        "exchange": "NMS",
        "sector": "Technology",
        "industry": "Consumer Electronics",
        "country": "United States",
        "website": "https://www.apple.com",
        "longBusinessSummary": "Apple Inc. designs smartphones. It also sells services.",
        "currency": "USD",
        "financialCurrency": "USD",
        "regularMarketPrice": 110.0,
        "currentPrice": 110.0,
        "regularMarketPreviousClose": 100.0,
        "previousClose": 105.0,   # deliberately different: must NOT be used
        "regularMarketDayLow": 99.0,
        "regularMarketDayHigh": 111.0,
        "fiftyTwoWeekLow": 80.0,
        "fiftyTwoWeekHigh": 120.0,
        "marketCap": 3.0e12,
        "regularMarketVolume": 5_000_000,
        "averageVolume": 6_000_000,
        "firstTradeDateMilliseconds": 345479400000,   # 1980
        "regularMarketTime": 1766000000,
        "exchangeTimezoneName": "America/New_York",
    }
    info.update(overrides)
    return info


def test_profile_invalid_returns_none():
    assert profile_from_info("ZZZZ", {"trailingPegRatio": None}, now=NOW) is None
    assert profile_from_info("ZZZZ", None, now=NOW) is None


def test_profile_equity_change_uses_regular_market_previous_close():
    p = profile_from_info("aapl", aapl_info(), now=NOW)
    assert p.symbol == "AAPL"
    assert p.name == "Apple Inc."
    assert p.price == pytest.approx(110.0)
    assert p.prev_close == pytest.approx(100.0)
    assert p.change == pytest.approx(10.0)
    assert p.change_pct == pytest.approx(0.10)
    assert p.exchange == "NasdaqGS"
    assert p.description == "Apple Inc. designs smartphones."
    assert p.is_fund is False
    assert p.is_financial is False
    assert p.is_recent_ipo is False
    assert p.fetched_at == NOW
    assert p.first_trade.year == 1980
    assert p.quote_time.tzinfo is not None
    assert p.missing == []


def test_profile_falls_back_to_previous_close():
    info = aapl_info()
    del info["regularMarketPreviousClose"]
    p = profile_from_info("AAPL", info, now=NOW)
    assert p.prev_close == pytest.approx(105.0)
    assert p.change == pytest.approx(5.0)


def test_profile_name_fallback_to_short_name():
    p = profile_from_info("AAPL", aapl_info(longName=None, shortName="Apple"), now=NOW)
    assert p.name == "Apple"


def test_profile_name_fallback_to_symbol():
    p = profile_from_info("aapl", aapl_info(longName="", shortName=None), now=NOW)
    assert p.name == "AAPL"


def test_profile_currency_vs_financial_currency_kept():
    p = profile_from_info("TM", aapl_info(symbol="TM", currency="USD", financialCurrency="JPY"), now=NOW)
    assert p.currency == "USD"
    assert p.financial_currency == "JPY"


def test_profile_missing_list_contents():
    info = aapl_info(sector=None, marketCap=None, fiftyTwoWeekHigh=float("nan"),
                     longBusinessSummary=None)
    p = profile_from_info("AAPL", info, now=NOW)
    assert set(p.missing) == {"sector", "market_cap", "high_52w", "description"}


def test_profile_missing_change_when_no_prev_close():
    info = aapl_info()
    del info["regularMarketPreviousClose"]
    del info["previousClose"]
    p = profile_from_info("AAPL", info, now=NOW)
    assert p.change is None
    assert p.change_pct is None
    assert "change" in p.missing


def etf_info(**overrides):
    info = {
        "symbol": "SPY",
        "quoteType": "ETF",
        "longName": "SPDR S&P 500 ETF Trust",
        "fullExchangeName": "NYSEArca",
        "longBusinessSummary": "The trust seeks to track the S&P 500. More text.",
        "currency": "USD",
        "regularMarketPrice": 600.0,
        "regularMarketPreviousClose": 594.0,
        "fiftyTwoWeekLow": 500.0,
        "fiftyTwoWeekHigh": 610.0,
        "totalAssets": 6.0e11,
    }
    info.update(overrides)
    return info


def test_profile_etf_uses_net_assets_not_market_cap():
    p = profile_from_info("SPY", etf_info(), now=NOW)
    assert p.is_fund is True
    assert p.market_cap is None
    assert p.net_assets == pytest.approx(6.0e11)
    assert "market_cap" not in p.missing
    assert "sector" not in p.missing
    assert "industry" not in p.missing
    assert p.missing == []


def test_profile_etf_missing_net_assets_reported():
    info = etf_info()
    del info["totalAssets"]
    p = profile_from_info("SPY", info, now=NOW)
    assert p.missing == ["net_assets"]


def test_profile_etf_net_assets_fallback():
    info = etf_info()
    del info["totalAssets"]
    info["netAssets"] = 1.5e9
    p = profile_from_info("SPY", info, now=NOW)
    assert p.net_assets == pytest.approx(1.5e9)


@pytest.mark.parametrize("industry, expected", [
    ("Banks - Diversified", True),
    ("Banks - Regional", True),
    ("Insurance - Life", True),
    ("Consumer Electronics", False),
    (None, False),
])
def test_profile_is_financial(industry, expected):
    p = profile_from_info("JPM", aapl_info(symbol="JPM", industry=industry), now=NOW)
    assert p.is_financial is expected


def test_profile_recent_ipo():
    first = NOW - timedelta(days=100)
    p = profile_from_info("NEW", aapl_info(symbol="NEW", firstTradeDateMilliseconds=epoch_ms(first)), now=NOW)
    assert p.is_recent_ipo is True
    assert p.first_trade == first


def test_profile_not_recent_ipo_after_a_year():
    first = NOW - timedelta(days=400)
    p = profile_from_info("OLD", aapl_info(symbol="OLD", firstTradeDateMilliseconds=epoch_ms(first)), now=NOW)
    assert p.is_recent_ipo is False


def test_profile_no_first_trade_not_recent_ipo():
    info = aapl_info()
    del info["firstTradeDateMilliseconds"]
    p = profile_from_info("AAPL", info, now=NOW)
    assert p.first_trade is None
    assert p.is_recent_ipo is False
