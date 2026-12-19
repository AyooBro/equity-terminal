"""Offline tests for non-company quote types (crypto, currency, futures, index) and the header helpers."""
from datetime import datetime, timezone

import pytest

from core.normalize import NON_COMPANY_TYPES, profile_from_info, quote_type_label
from ui.sections import header

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def info(quote_type, **kw):
    d = {"symbol": "X", "quoteType": quote_type, "shortName": "Thing", "currency": "USD",
         "regularMarketPrice": 100.0, "regularMarketPreviousClose": 98.0,
         "regularMarketDayLow": 97.5, "regularMarketDayHigh": 101.25,
         "fiftyTwoWeekLow": 50.0, "fiftyTwoWeekHigh": 120.0, "fullExchangeName": "CCC"}
    d.update(kw)
    return d


@pytest.mark.parametrize("qt", ["CRYPTOCURRENCY", "CURRENCY", "FUTURE"])
def test_non_company_types_are_fund_like(qt):
    p = profile_from_info("X", info(qt), now=NOW)
    assert qt in NON_COMPANY_TYPES
    assert p.is_fund is True                     # sections explain instead of 'unavailable'
    assert "net_assets" not in p.missing and "description" not in p.missing
    assert "market_cap" not in p.missing


@pytest.mark.parametrize("qt, fund", [("EQUITY", False), ("ETF", True), ("MUTUALFUND", True), ("INDEX", True)])
def test_existing_types_unchanged(qt, fund):
    assert profile_from_info("X", info(qt), now=NOW).is_fund is fund


@pytest.mark.parametrize("qt, label", [
    ("CRYPTOCURRENCY", "Cryptocurrency"), ("CURRENCY", "Currency"), ("FUTURE", "Futures contract"),
    ("INDEX", "Index"), ("MUTUALFUND", "Mutual fund"), ("ETF", "ETF"), ("EQUITY", "Equity"),
    ("equity", "Equity"), ("WARRANT", "Warrant"), (None, "Security"), ("", "Security"),
])
def test_quote_type_label(qt, label):
    assert quote_type_label(qt) == label


# ---------------------------------------------------------------- header helpers

def test_chip_names_the_real_type():
    assert "Cryptocurrency: no statements, DCF or analysts" in header._chips(
        profile_from_info("BTC-USD", info("CRYPTOCURRENCY"), now=NOW))
    assert "Index: DCF &amp; statements hidden" in header._chips(profile_from_info("^GSPC", info("INDEX"), now=NOW))
    assert "ETF: DCF &amp; statements hidden" in header._chips(profile_from_info("SPY", info("ETF"), now=NOW))
    chips = header._chips(profile_from_info("AAPL", info("EQUITY"), now=NOW))
    assert ">Equity<" in chips and "hidden" not in chips


@pytest.mark.parametrize("qt", ["INDEX", "CURRENCY", "FUTURE"])
def test_size_tile_hidden_without_a_size_measure(qt):
    assert header._size_tile(profile_from_info("X", info(qt), now=NOW)) == ""


def test_size_tile_variants():
    etf = header._size_tile(profile_from_info("SPY", info("ETF", totalAssets=6e11), now=NOW))
    assert "Net assets" in etf and "$600.00B" in etf
    eq = header._size_tile(profile_from_info("AAPL", info("EQUITY", marketCap=3e12), now=NOW))
    assert "Market cap" in eq and "$3.00T" in eq
    btc = header._size_tile(profile_from_info("BTC-USD", info("CRYPTOCURRENCY", marketCap=9e11), now=NOW))
    assert "Market cap" in btc and "Circulating supply" in btc
    assert "N/A" in header._size_tile(profile_from_info("ETF", info("ETF"), now=NOW))   # fund without AUM


def test_day_range_carries_currency():
    assert header._day_range(profile_from_info("X", info("EQUITY"), now=NOW)) == "$97.50–101.25"
    jp = profile_from_info("7203.T", info("EQUITY", currency="JPY"), now=NOW)
    assert header._day_range(jp).startswith("¥97.50")
    p = profile_from_info("X", info("EQUITY", regularMarketDayLow=None), now=NOW)
    assert header._day_range(p) == "N/A"
