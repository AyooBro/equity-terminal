"""Offline tests for core/normalize.py: normalize_search, is_relevant_match, best_match_index."""
import pytest

from core.models import SearchMatch
from core.normalize import best_match_index, is_relevant_match, normalize_search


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


def test_best_match_index_relevant_name_keeps_yahoo_ranking():
    assert best_match_index(matches(), "apple") == 0          # AAPL is relevant -> keep Yahoo's first hit
    g = [SearchMatch("GOOG", "Alphabet Inc.", "NASDAQ", "EQUITY"),
         SearchMatch("DEPW", "Google DeepMind AI ETF", "NYSE", "ETF")]
    assert best_match_index(g, "google") == 0                # Yahoo knows google -> Alphabet


def test_best_match_index_empty_is_none():
    assert best_match_index([], "aapl") is None


def test_best_match_index_fuzzy_noise_is_none():
    zzz = [SearchMatch("ZZZAX", "Test Demand Deposit Account - TEST", "NasdaqGM", "MUTUALFUND")]
    assert best_match_index(zzz, "ZZZQXJ") is None
    brkc = [SearchMatch("BRKC", "YieldMax BRK.B Option Income Strategy ETF", "NYSE", "ETF")]
    assert best_match_index(brkc, "brk.b") is None
    saudi = [SearchMatch("9608.SR", "Al Ashghal Al Moysra Co.", "Saudi", "EQUITY")]
    assert best_match_index(saudi, "asdfgh") is None


@pytest.mark.parametrize("query, hits", [
    ("BTC-USD", [("0840EB.KL", "BTC-USD warrant"), ("0P0001P53A", "Some Fund")]),
    ("GC=F", [("GCM.AX", "GCM Resources"), ("0P0000V2MI.SA", "Gold Fund")]),
    ("EURUSD=X", [("BEAR-EURUSD-X5-AVA.ST", "BEAR EURUSD X5 AVA")]),
    ("QQQQQX", [("QQQQ11.SA", "QQQ BDR")]),
])
def test_ticker_shaped_query_needs_exact_symbol(query, hits):
    ms = [SearchMatch(s, n, "X", "ETF") for s, n in hits]
    assert best_match_index(ms, query) is None


@pytest.mark.parametrize("query", ["microsoft", "microsft", "mircosoft", "Microsoft Corp"])
def test_name_and_typo_match(query):
    ms = [SearchMatch("MSFT", "Microsoft Corporation", "NASDAQ", "EQUITY")]
    assert is_relevant_match(ms[0], query)
    assert best_match_index(ms, query) == 0


@pytest.mark.parametrize("query, sym, name", [
    ("7203", "7203.T", "Toyota Motor Corporation"),           # same root + exchange suffix
    ("coca cola", "KO", "The Coca-Cola Company"),
    ("coca-cola", "KO", "The Coca-Cola Company"),
    ("cocacola", "KO", "The Coca-Cola Company"),               # substring of the joined name
    ("s&p 500", "^GSPC", "S&P 500"),
    ("jp morgan", "JPM", "JPMorgan Chase & Co."),
    ("goog", "GOOGL", "Alphabet Inc."),                        # symbol prefix
    ("netflx", "NFLX", "Netflix, Inc."),
])
def test_relevant_matches(query, sym, name):
    m = SearchMatch(sym, name, "X", "EQUITY")
    assert is_relevant_match(m, query)
    assert best_match_index([m], query) == 0


@pytest.mark.parametrize("query, sym, name", [
    ("asdfgh", "9608.SR", "Al Ashghal Al Moysra Co."),
    ("qwerty", "CTHH", "Cathay Holdings"),
    ("ZZZQXJ", "ZZZAX", "Test Demand Deposit Account - TEST"),
    ("microsoft apple", "MSFT", "Microsoft Corporation"),      # every query word must match
    ("", "AAPL", "Apple Inc."),
    ("   ", "AAPL", "Apple Inc."),
])
def test_irrelevant_matches(query, sym, name):
    assert not is_relevant_match(SearchMatch(sym, name, "X", "EQUITY"), query)


def test_exact_symbol_wins_over_earlier_relevant_hit():
    ms = [SearchMatch("BRK-A", "Berkshire Hathaway Inc.", "NYSE", "EQUITY"),
          SearchMatch("BRK-B", "Berkshire Hathaway Inc.", "NYSE", "EQUITY")]
    assert best_match_index(ms, "brk.b") == 1
    assert best_match_index([SearchMatch("GC=F", "Gold", "CMX", "FUTURE")], "gc=f") == 0
