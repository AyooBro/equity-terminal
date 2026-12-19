"""Offline tests for core/news.py (fixtures shaped like yfinance 1.9 get_news items)."""
from datetime import datetime, timedelta, timezone

import pytest

from core.news import age_label, classify, parse_item, parse_news, safe_url, score_text, subject_terms, tally


def _item(id_, title, pub, summary="", ctype="STORY", click=None, canon="https://finance.yahoo.com/a.html",
          provider="Reuters"):
    return {"id": id_, "content": {
        "id": id_, "contentType": ctype, "title": title, "description": "", "summary": summary,
        "pubDate": pub, "displayTime": pub, "isHosted": click is not None, "previewUrl": None, "thumbnail": None,
        "provider": {"displayName": provider, "url": "http://x.com/"},
        "canonicalUrl": {"url": canon} if canon is not None else None,
        "clickThroughUrl": {"url": click} if click is not None else None,
        "finance": {"premiumFinance": {"isPremiumNews": False}, "stockTickers": [{"symbol": "AAPL"}]}}}


RAW = [
    _item("pinned", "Apple Beats Estimates as iPhone Sales Surge", "2026-12-10T12:00:00Z",
          summary="Profit rises on strong demand."),
    _item("a", "Apple shares tumble after EU probe", "2026-12-18T18:07:52Z", click="https://finance.yahoo.com/b.html"),
    _item("b", "What to watch in tech this week", "2026-12-18T14:03:26Z", ctype="VIDEO"),
    _item("a", "Apple shares tumble after EU probe", "2026-12-18T18:07:52Z"),          # duplicate id
    _item("c", "apple shares TUMBLE after EU probe!", "2026-12-17T09:00:00Z"),         # duplicate title
    {"id": "bad", "content": {"title": ""}},
    "junk",
]


def test_parse_sorts_newest_first_and_dedupes():
    items = parse_news(RAW)
    assert [i.id for i in items] == ["a", "b", "pinned"]
    assert items[0].published == datetime(2026, 12, 18, 18, 7, 52, tzinfo=timezone.utc)
    assert items[0].url == "https://finance.yahoo.com/b.html"     # clickThroughUrl preferred
    assert items[2].url == "https://finance.yahoo.com/a.html"     # falls back to canonicalUrl
    assert items[1].is_video and not items[0].is_video
    assert items[0].publisher == "Reuters"


def test_parse_handles_empty_and_none():
    assert parse_news(None) == []
    assert parse_news([]) == []


def test_unsafe_urls_rejected():
    assert safe_url("javascript:alert(1)") is None
    assert safe_url("ftp://x.com/a") is None
    assert safe_url("https://") is None
    assert safe_url(None) is None
    item = parse_item(_item("z", "Title", "2026-12-18T10:00:00Z", click="javascript:alert(1)", canon="data:x"))
    assert item is not None and item.url is None


def test_missing_pubdate_sorted_last():
    raw = [_item("x", "Old undated", None), _item("y", "Dated", "2026-12-01T00:00:00Z")]
    items = parse_news(raw)
    assert [i.id for i in items] == ["y", "x"]
    assert items[1].published is None


@pytest.mark.parametrize("title,label", [
    ("Apple beats estimates", "positive"),
    ("Nvidia stock soars to record high", "positive"),
    ("Analyst upgraded Apple to buy", "positive"),
    ("Company raises full-year guidance", "positive"),
    ("Shares plunge after earnings miss", "negative"),
    ("Toyota cuts outlook amid weak demand", "negative"),
    ("Regulators open investigation into BP", "negative"),
    ("Apple unveils new iPhone colors", "neutral"),
    ("Micron is plummeting after earnings", "negative"),
    ("ETF hits new 52-week high", "positive"),
    ("Apple fails to beat estimates", "negative"),     # negated positive flips
    ("Company says no layoffs planned", "neutral"),    # negated negative neutralised
    ("No. 1 chipmaker beats estimates", "positive"),   # 'No. 1' is a rank, not a negator
    ("No.1 bank tops forecasts", "positive"),
    ("Shares were not changed. Revenue beats estimates", "positive"),   # negation stops at '. '
    ("Netflix stock price target raised to $1,500", "positive"),        # passive target forms
    ("Apple price target cut to $200 at Citi", "negative"),
    ("Nike guidance lowered after weak quarter", "negative"),
    ("Apple's stock rises", "positive"),
    ("Tesla shares decline as losses widen", "negative"),
    ("Stock slips; dips again", "negative"),
])
def test_classify_headlines(title, label):
    assert classify(title, None)[0] == label


def test_weights_and_keywords():
    label, score, words = classify("Apple beats estimates", "Shares fell in late trading.")
    assert score == 2 * 1 + 1 * (-1)
    assert label == "positive"
    assert words == ["beats", "falls"]


def test_negation_window_three_words():
    assert score_text("not expected to really beat")[0] == 1    # negator 4 words back: no effect
    s, words = score_text("did not beat")
    assert s == -1 and words == ["not beats"]


def test_word_boundaries_and_overlap():
    assert score_text("Downgrades pile up")[1] == ["downgrade"]   # not also 'upgrade'
    assert score_text("Mississippi plant opens")[0] == 0          # no 'miss' inside words
    s, words = score_text("BP raises price target")
    assert words == ["raises target"] and s == 1


def test_tally_counts():
    items = parse_news(RAW)
    t = tally(items)
    assert t == {"positive": 1, "negative": 1, "neutral": 1, "total": 3}


def test_age_label():
    now = datetime(2026, 12, 18, 18, 0, tzinfo=timezone.utc)
    assert age_label(now - timedelta(seconds=20), now) == "just now"
    assert age_label(now - timedelta(minutes=12), now) == "12 min ago"
    assert age_label(now - timedelta(hours=3, minutes=5), now) == "3 h ago"
    assert age_label(now - timedelta(days=2), now) == "2 d ago"
    assert age_label(now - timedelta(days=20), now) == "2026-11-28"
    assert age_label(None, now) == "N/A"


def test_negation_does_not_cross_clause_break():
    assert score_text("Not a surprise: Apple beats")[1] == ["beats"]
    assert score_text("Apple did not beat; shares fell")[1] == ["not beats", "falls"]
    assert score_text("Price target lowered")[1] == ["cuts target"]


@pytest.mark.parametrize("title,summary,label", [
    ("MoffettNathanson Flags Growing Risks for Apple Stock in 2027", "Shares rises after the note.", "negative"),
    ("Serica Energy (LSE:SER) Stock Looks Expensive On Sales After Deal Funding", None, "negative"),
    ("Apple (AAPL) Stock Could Be 36% Overvalued", None, "negative"),
    ("Underweight Position in Apple (AAPL) Detracts", "Stock gains.", "negative"),
    ("Underweight Position in Apple (AAPL) Detracts as Stock Rallies on Strong Demand", "Shares rise.", "neutral"),
    ("BP Stock May Be Undervalued Following Its North Sea Exit", None, "positive"),
    ("Apple unveils new iPhone colors", "Shares rose 2%.", "positive"),      # neutral headline: summary decides
    ("Apple beats estimates", "Shares fell, slid and dropped.", "positive"),  # headline sign wins
    ("A low risk-free rate helps", None, "neutral"),                          # risk-free is not a risk
])
def test_headline_sets_label_and_new_terms(title, summary, label):
    assert classify(title, summary)[0] == label


def test_subject_terms():
    assert subject_terms("AAPL", "Apple Inc.") == ("Apple", "AAPL")
    assert subject_terms("7203.T", "Toyota Motor Corporation") == ("Toyota",)
    assert subject_terms("BP.L", "BP p.l.c.") == ("BP",)
    assert subject_terms("BAC", "Bank of America Corporation") == ("Bank of", "BAC")
    assert subject_terms("^GSPC", None) == ("GSPC",)


def test_relevance_marks_off_topic_items():
    raw = [_item("r1", "Apple's iPhone settlement explained", "2026-12-18T10:00:00Z"),
           _item("r2", "Alphabet stock: what is behind the move?", "2026-12-18T09:00:00Z"),
           _item("r3", "Quarterly results preview", "2026-12-18T08:00:00Z"),       # tagged AAPL only
           _item("r4", "Why AAPL and peers moved", "2026-12-18T07:00:00Z")]
    raw[1]["content"]["finance"]["stockTickers"] = [{"symbol": "GOOG"}, {"symbol": "AAPL"}]
    raw[3]["content"]["finance"]["stockTickers"] = [{"symbol": "MSFT"}, {"symbol": "AAPL"}]
    items = parse_news(raw, subject_terms("AAPL", "Apple Inc."), ("AAPL",))
    assert [(i.id, i.relevant) for i in items] == [("r1", True), ("r2", False), ("r3", True), ("r4", True)]
    assert items[1].tickers == ["GOOG", "AAPL"]
    assert all(i.relevant for i in parse_news(raw))                       # no subject: everything counts
    bp = parse_news([_item("b", "Yields up 5 bp on the day", "2026-12-18T07:00:00Z")], ("BP",), ("BP.L",))
    assert bp[0].relevant is False                                      # "bp" (basis points) is not BP


# ---- review fixes (Phase 6): misfires seen live on JPM, 7203.T, MSFT, NVDA, CBRS
@pytest.mark.parametrize("title,summary,label", [
    ("JPMorgan Chase (JPM) Adds Paul Ryan To Board Risk Committee",
     "JPMorgan Chase (NYSE:JPM) appointed former U.S. House Speaker Paul Ryan to its board of directors and Risk "
     "Committee.", "neutral"),                                     # 'risk committee' is a noun phrase
    ("Toyota Stock and Other Japanese Exporters in Focus as a Weak Yen Lifts Earnings",
     "The yen stays weak, quietly reshaping the risk and reward profile of export-heavy giants.", "positive"),
    ("Prediction: Microsoft\u2019s AI Business Could Become a Major Earnings Driver by 2027",
     "The stock keeps sliding. What would it take to turn a brutal selloff into an outsized year?", "positive"),
    ("Citi Cuts Microsoft Stock Target to $650 but Remains Bullish",
     "The investment bank expects some near-term weakness but sees opportunities in cloud.", "negative"),
    ("Wells Fargo's $200 Target Says NVIDIA's Selloff Went Too Far", None, "positive"),
    ("Buy Cerebras Near $121: Susquehanna Just Called for $150 on the Nvidia Inference Deal",
     "Cerebras fell from its IPO peak, then bounced hard. A fat backlog and ugly losses now collide.", "positive"),
    ("TXN vs. CBRS: Which Semiconductor Stock Is a Better Buy Now?",
     "Which stock offers the stronger balance of opportunity and risk?", "neutral"),
    ("Nvidia Gains a New Bull as \u201cRisk/Reward Skews Positively\u201d", None, "positive"),
    ("Microsoft Stock Appears Attractively Valued as Wall Street Sees 48% Upside", None, "positive"),
    ("Microsoft Stock Named Top Large-Cap Pick For 2027", None, "positive"),
    ("Buy, Sell or Hold: Apple?", None, "neutral"),               # a question, not a buy call
    ("Fair value edges lower as analysts frame upside for the stock", None, "neutral"),   # bare 'upside'
    ("Apple faces higher capital gains tax on buyback", None, "positive"),  # 'capital gains' is not a gain
])
def test_review_misfires(title, summary, label):
    assert classify(title, summary)[0] == label


def test_target_cut_with_words_between_and_restated_stance():
    assert score_text("Citi cuts Microsoft stock target to $650")[1] == ["cuts target"]
    assert score_text("Morgan Stanley lifts its Nvidia price target")[1] == ["raises target"]
    assert score_text("Barclays kept its Overweight rating")[0] == 0           # restated stance: no tone
    assert score_text("Analyst still bullish")[1] == []
    assert score_text("Analyst turns bullish")[1] == ["bullish"]
