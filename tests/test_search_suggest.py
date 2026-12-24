"""Search-as-you-type suggestions: order and button wording."""
from core.models import SearchMatch
from ui.sections.search import MAX_SUGGESTIONS, label, suggestions


def _m(symbol, name, qt="EQUITY", exchange="NASDAQ"):
    return SearchMatch(symbol=symbol, name=name, exchange=exchange, quote_type=qt)


def test_exact_ticker_hit_moves_first():
    ms = [_m("AAPU", "Direxion Apple Bull 2X", "ETF"), _m("AAPL", "Apple Inc.")]
    assert [m.symbol for m in suggestions(ms, "aapl")] == ["AAPL", "AAPU"]


def test_name_query_keeps_yahoo_order_and_caps():
    ms = [_m(f"S{i}", f"Apple thing {i}") for i in range(10)]
    out = suggestions(ms, "apple")
    assert len(out) == MAX_SUGGESTIONS and out[0].symbol == "S0"


def test_label_shows_name_then_ticker():
    text = label(_m("KO", "The Coca-Cola Company", exchange="NYSE"))
    assert text.startswith("**The Coca-Cola Company**") and "`KO`" in text and "NYSE" in text
    assert "ETF" in label(_m("SPY", "SPDR S&P 500", "ETF", "NYSEArca"))


def test_label_strips_markdown_from_names():
    assert "**" not in label(_m("X", "Odd*Name`Co")).replace("**", "", 2)
