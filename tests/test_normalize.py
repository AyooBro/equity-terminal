"""Offline tests for core/normalize.py (hand-built yfinance-shaped fixtures)."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from core.models import SearchMatch
from core.normalize import (
    OHLCV,
    best_match_index,
    is_info_valid,
    last_and_change,
    looks_like_symbol,
    normalize_history,
    normalize_search,
    normalize_symbol,
    profile_from_info,
    range_position,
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


# ---------------------------------------------------------------- range_position

def test_range_position_middle():
    assert range_position(15.0, 10.0, 20.0) == pytest.approx(0.5)


def test_range_position_clamped():
    assert range_position(5.0, 10.0, 20.0) == pytest.approx(0.0)
    assert range_position(25.0, 10.0, 20.0) == pytest.approx(1.0)


def test_range_position_degenerate_range():
    assert range_position(10.0, 10.0, 10.0) is None
    assert range_position(10.0, 20.0, 10.0) is None


@pytest.mark.parametrize("args", [(None, 1.0, 2.0), (1.5, None, 2.0), (1.5, 1.0, None)])
def test_range_position_none_inputs(args):
    assert range_position(*args) is None


# ---------------------------------------------------------------- normalize_history

def yf_history(index, closes, opens=None):
    n = len(index)
    return pd.DataFrame({
        "Open": opens if opens is not None else closes,
        "High": [c + 1 if c == c else np.nan for c in closes],
        "Low": [c - 1 if c == c else np.nan for c in closes],
        "Close": closes,
        "Volume": [1000] * n,
        "Dividends": [0.0] * n,
        "Stock Splits": [0.0] * n,
    }, index=pd.DatetimeIndex(index))


def test_normalize_history_title_case_columns():
    raw = yf_history(["2026-01-02", "2026-01-05"], [10.0, 11.0])
    df = normalize_history(raw)
    assert list(df.columns) == OHLCV
    assert df.index.name == "date"
    assert df["close"].tolist() == [10.0, 11.0]
    assert "dividends" not in df.columns
    assert "stock_splits" not in df.columns


def test_normalize_history_keeps_tz():
    idx = pd.DatetimeIndex(["2026-01-02", "2026-01-05"]).tz_localize("America/New_York")
    raw = yf_history(idx, [10.0, 11.0])
    df = normalize_history(raw)
    assert str(df.index.tz) == "America/New_York"


def test_normalize_history_multiindex_columns():
    idx = pd.DatetimeIndex(["2026-01-02", "2026-01-05"])
    cols = pd.MultiIndex.from_tuples(
        [("Close", "AAPL"), ("High", "AAPL"), ("Low", "AAPL"), ("Open", "AAPL"), ("Volume", "AAPL")],
        names=["Price", "Ticker"])
    raw = pd.DataFrame([[10.0, 11.0, 9.0, 9.5, 100], [12.0, 13.0, 11.0, 11.5, 200]], index=idx, columns=cols)
    df = normalize_history(raw)
    assert list(df.columns) == OHLCV
    assert df["open"].tolist() == [9.5, 11.5]
    assert df["close"].tolist() == [10.0, 12.0]


def test_normalize_history_unsorted_and_duplicated():
    raw = yf_history(["2026-01-05", "2026-01-02", "2026-01-05"], [11.0, 10.0, 12.0])
    df = normalize_history(raw)
    assert df.index.is_monotonic_increasing
    assert not df.index.duplicated().any()
    assert len(df) == 2
    assert df["close"].tolist() == [10.0, 12.0]   # last duplicate wins


def test_normalize_history_drops_nan_close():
    raw = yf_history(["2026-01-02", "2026-01-05", "2026-01-06"], [10.0, np.nan, 12.0])
    df = normalize_history(raw)
    assert len(df) == 2
    assert df["close"].tolist() == [10.0, 12.0]


def test_normalize_history_fills_nan_open_from_close():
    raw = yf_history(["2026-01-02", "2026-01-05"], [10.0, 11.0], opens=[9.0, np.nan])
    df = normalize_history(raw)
    assert df["open"].tolist() == [9.0, 11.0]


def test_normalize_history_missing_columns_filled():
    raw = pd.DataFrame({"Close": [10.0, 11.0]}, index=pd.DatetimeIndex(["2026-01-02", "2026-01-05"]))
    df = normalize_history(raw)
    assert list(df.columns) == OHLCV
    assert df["open"].tolist() == [10.0, 11.0]
    assert df["volume"].tolist() == [0, 0]


@pytest.mark.parametrize("raw", [None, pd.DataFrame()])
def test_normalize_history_empty(raw):
    df = normalize_history(raw)
    assert df.empty
    assert list(df.columns) == OHLCV
    assert isinstance(df.index, pd.DatetimeIndex)


# ---------------------------------------------------------------- last_and_change

def series(values):
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values), freq="D"))


def test_last_and_change_normal():
    s = series([100.0, 110.0])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(110.0)
    assert chg == pytest.approx(10.0)
    assert pct == pytest.approx(0.10)
    assert ts == s.index[-1]


def test_last_and_change_single_row():
    s = series([100.0])
    assert last_and_change(s) == (100.0, None, None, s.index[0])


def test_last_and_change_empty():
    assert last_and_change(pd.Series([], dtype=float)) == (None, None, None, None)


def test_last_and_change_all_nan():
    assert last_and_change(series([np.nan, np.nan])) == (None, None, None, None)


def test_last_and_change_nan_in_middle_skipped():
    s = series([100.0, np.nan, 120.0])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(120.0)
    assert chg == pytest.approx(20.0)
    assert pct == pytest.approx(0.20)
    assert ts == s.index[-1]


def test_last_and_change_trailing_nan_uses_last_valid():
    s = series([100.0, 110.0, np.nan])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(110.0)
    assert ts == s.index[1]


def test_last_and_change_prev_zero():
    s = series([0.0, 5.0])
    last, chg, pct, ts = last_and_change(s)
    assert last == pytest.approx(5.0)
    assert chg is None
    assert pct is None
    assert ts == s.index[-1]


# ---------------------------------------------------------------- normalize_search

def quote(symbol, quote_type="EQUITY", **kw):
    q = {"symbol": symbol, "shortname": symbol + " short", "exchange": "NMS", "exchDisp": "NASDAQ",
         "quoteType": quote_type, "typeDisp": "Equity", "score": 1000.0, "isYahooFinance": True}
    q.update(kw)
    return q


def test_normalize_search_filters_types():
    quotes = [quote("AAPL"), quote("ES=F", "FUTURE"), quote("AAPL250117C00100000", "OPTION"),
              quote("SPY", "ETF"), quote("^GSPC", "INDEX"), quote("VFIAX", "MUTUALFUND")]
    out = normalize_search(quotes)
    assert [m.symbol for m in out] == ["AAPL", "SPY", "^GSPC", "VFIAX"]
    assert [m.quote_type for m in out] == ["EQUITY", "ETF", "INDEX", "MUTUALFUND"]


def test_normalize_search_dedupes_keeping_first():
    out = normalize_search([quote("AAPL", longname="First"), quote("AAPL", longname="Second")])
    assert len(out) == 1
    assert out[0].name == "First"


def test_normalize_search_longname_preferred_over_padded_shortname():
    out = normalize_search([quote("AAPL", shortname="Apple Inc.                     ", longname="Apple Inc.")])
    assert out[0].name == "Apple Inc."


def test_normalize_search_padded_shortname_stripped_when_no_longname():
    out = normalize_search([quote("AAPL", shortname="  Apple Inc.     ")])
    assert out[0].name == "Apple Inc."


def test_normalize_search_name_falls_back_to_symbol():
    q = quote("XYZ")
    del q["shortname"]
    assert normalize_search([q])[0].name == "XYZ"


def test_normalize_search_exchange_fallback():
    q = quote("AAPL")
    del q["exchDisp"]
    assert normalize_search([q])[0].exchange == "NMS"


def test_normalize_search_exchange_empty_string_when_absent():
    q = quote("AAPL")
    del q["exchDisp"]
    del q["exchange"]
    assert normalize_search([q])[0].exchange == ""


def test_normalize_search_skips_non_yahoo():
    out = normalize_search([quote("AAPL", isYahooFinance=False), quote("MSFT")])
    assert [m.symbol for m in out] == ["MSFT"]


def test_normalize_search_keeps_missing_is_yahoo_flag():
    q = quote("AAPL")
    del q["isYahooFinance"]
    assert [m.symbol for m in normalize_search([q])] == ["AAPL"]


def test_normalize_search_limit():
    quotes = [quote(f"T{i}") for i in range(20)]
    out = normalize_search(quotes, limit=3)
    assert [m.symbol for m in out] == ["T0", "T1", "T2"]


def test_normalize_search_non_dict_items_and_none():
    out = normalize_search([None, "AAPL", 42, quote("MSFT"), {"quoteType": "EQUITY"}])
    assert [m.symbol for m in out] == ["MSFT"]
    assert normalize_search(None) == []


def test_normalize_search_sector_passed_through():
    out = normalize_search([quote("AAPL", sector="Technology"), quote("SPY", "ETF")])
    assert out[0].sector == "Technology"
    assert out[1].sector is None


# ---------------------------------------------------------------- best_match_index

def matches():
    return [SearchMatch("AAPB", "Leveraged", "NASDAQ", "ETF"),
            SearchMatch("AAPL", "Apple Inc.", "NASDAQ", "EQUITY"),
            SearchMatch("BRK-B", "Berkshire", "NYSE", "EQUITY")]


def test_best_match_index_exact_case_insensitive():
    assert best_match_index(matches(), "aapl") == 1
    assert best_match_index(matches(), " AAPL ") == 1


def test_best_match_index_class_share_dot():
    assert best_match_index(matches(), "brk.b") == 2


def test_best_match_index_fallback_zero():
    assert best_match_index(matches(), "apple") == 0
    assert best_match_index([], "aapl") == 0
