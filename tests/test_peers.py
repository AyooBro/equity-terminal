"""Offline tests for core/peers.py and ratios_extra.attach_peers (Yahoo-info-shaped dicts)."""
import math

import pandas as pd
import pytest

from core.models import Ratio
from core.peers import (
    MIN_PEER_CAP,
    PeerSnapshot,
    accept_peer,
    is_outlier,
    min_peer_cap,
    peer_candidates,
    peer_median,
    same_company,
    snapshot_from_info,
    verdict,
    yahoo_metrics,
)
from core.ratios_extra import attach_peers

TECH_INFO = {
    "quoteType": "EQUITY", "sector": "Technology", "longName": "Acme Corp", "currency": "USD",
    "marketCap": 50e9, "trailingPE": 25.0, "forwardPE": 20.0, "pegRatio": 1.8,
    "priceToSalesTrailing12Months": 6.0, "priceToBook": 10.0, "enterpriseToEbitda": 18.0,
    "enterpriseToRevenue": 6.5, "grossMargins": 0.45, "operatingMargins": 0.30, "profitMargins": 0.22,
    "returnOnEquity": 0.35, "returnOnAssets": 0.15, "revenueGrowth": 0.08, "earningsGrowth": 0.12,
    "currentRatio": 1.4, "quickRatio": 1.1, "debtToEquity": 150.0, "ebitda": 4e9, "totalDebt": 10e9,
    "totalCash": 2e9, "freeCashflow": 3e9, "netIncomeToCommon": 2.5e9,
    "dividendYield": 2.0, "trailingAnnualDividendYield": 0.02, "payoutRatio": 0.3,
}

BANK_INFO = {
    "quoteType": "EQUITY", "sector": "Financial Services", "longName": "Big Bank", "marketCap": 300e9,
    "trailingPE": 12.0, "priceToBook": 1.5, "grossMargins": 0.0, "operatingMargins": 0.4,
    "profitMargins": 0.3, "enterpriseToEbitda": 0.0, "enterpriseToRevenue": 3.0, "currentRatio": 0.0,
    "quickRatio": 0.0, "ebitda": 1e9, "totalDebt": 5e11, "totalCash": 1e11, "debtToEquity": None,
}


# ---------------------------------------------------------------- yahoo_metrics

def test_yahoo_metrics_unit_conversions():
    m = yahoo_metrics(TECH_INFO)
    assert m["de"] == pytest.approx(1.5)                 # percent -> x
    assert m["div_yield"] == pytest.approx(0.02)         # dividendYield is percent: 2.0 -> 0.02
    assert m["nd_ebitda"] == pytest.approx((10e9 - 2e9) / 4e9)
    assert m["fcf_conv"] == pytest.approx(3e9 / 2.5e9)
    assert m["pe"] == 25.0 and m["gross_margin"] == 0.45 and m["ev_ebitda"] == 18.0
    assert m["rev_growth"] == 0.08 and m["payout"] == 0.3


def test_yahoo_metrics_div_yield_prefers_percent_field():
    # London listing: Yahoo's trailing fraction divides a GBP dividend by a GBp price (100x too small)
    shel = {"dividendYield": 3.36, "trailingAnnualDividendYield": 0.00043, "currency": "GBp"}
    assert yahoo_metrics(shel)["div_yield"] == pytest.approx(0.0336)
    assert yahoo_metrics({"trailingAnnualDividendYield": 0.02})["div_yield"] == pytest.approx(0.02)   # fallback
    assert yahoo_metrics({"dividendYield": None})["div_yield"] is None


def test_yahoo_metrics_financial_services():
    m = yahoo_metrics(BANK_INFO)
    assert m["gross_margin"] is None                     # placeholder 0.0
    for k in ("ev_ebitda", "ev_sales", "current", "quick", "nd_ebitda", "de"):
        assert m[k] is None, k
    assert m["op_margin"] == 0.4 and m["pe"] == 12.0 and m["pb"] == 1.5


@pytest.mark.parametrize("field, key", [("trailingPE", "pe"), ("forwardPE", "fwd_pe"), ("pegRatio", "peg"),
                                        ("priceToSalesTrailing12Months", "ps"), ("priceToBook", "pb"),
                                        ("enterpriseToEbitda", "ev_ebitda")])
def test_yahoo_metrics_negative_multiples_none(field, key):
    assert yahoo_metrics(dict(TECH_INFO, **{field: -4.0}))[key] is None


def test_yahoo_metrics_edge_values():
    m = yahoo_metrics(dict(TECH_INFO, debtToEquity=-20.0, netIncomeToCommon=-1e9, ebitda=-1.0,
                           grossMargins=float("nan"), returnOnEquity="Infinity"))
    assert m["de"] is None and m["fcf_conv"] is None and m["nd_ebitda"] is None
    assert m["gross_margin"] is None and m["roe"] is None
    assert all(v is None for v in yahoo_metrics({}).values())


# ---------------------------------------------------------------- peer selection

def test_min_peer_cap():
    assert min_peer_cap(None) == MIN_PEER_CAP and min_peer_cap(-1) == MIN_PEER_CAP
    assert min_peer_cap(1e12) == MIN_PEER_CAP
    assert min_peer_cap(5e9) == pytest.approx(5e8)


@pytest.mark.parametrize("a, an, b, bn, exp", [
    ("SHOP.TO", None, "SHOP", None, True),
    ("shop", None, "SHOP.TO", "Shopify", True),
    ("BRK-B", None, "BRKB", None, True),
    ("RY.TO", "Royal Bank of Canada", "RY", None, True),
    ("GOOGL", "Alphabet Inc.", "GOOG", " alphabet inc. ", True),
    ("MSFT", "Microsoft", "AAPL", "Apple", False),
    ("MSFT", None, "AAPL", None, False),
])
def test_same_company(a, an, b, bn, exp):
    assert same_company(a, an, b, bn) is exp


def _snap(sym, cap, name=None, **metrics):
    return PeerSnapshot(symbol=sym, name=name or sym, market_cap=cap, currency="USD", metrics=metrics)


def test_accept_peer():
    assert accept_peer(_snap("AMD", 3e9), "NVDA", "NVIDIA", 2e9) is True
    assert accept_peer(_snap("NVDA.MX", 3e12), "NVDA", "NVIDIA", 2e9) is False     # self, other listing
    assert accept_peer(_snap("TINY", 1e9), "NVDA", "NVIDIA", 2e9) is False
    assert accept_peer(_snap("NOCAP", None), "NVDA", "NVIDIA", 2e9) is False


def _top(rows):
    df = pd.DataFrame(rows, columns=["symbol", "name", "rating", "market weight"]).set_index("symbol")
    return df


def test_peer_candidates_sorts_by_weight_and_excludes_self():
    top = _top([("msft", "Microsoft", "Buy", 0.20), ("AAPL", "Apple", "Buy", 0.30),
                ("ORCL", "Oracle", None, float("nan")), ("ADBE", "Adobe", "Buy", 0.05),
                ("AAPL", "Apple dup", "Buy", 0.01)])
    assert peer_candidates(top, "aapl") == ["MSFT", "ADBE", "ORCL"]
    assert peer_candidates(top, "XYZ", limit=2) == ["AAPL", "MSFT"]


def test_peer_candidates_bad_input():
    assert peer_candidates(None, "AAPL") == [] and peer_candidates(pd.DataFrame(), "AAPL") == []
    no_weight = pd.DataFrame({"name": ["B", "A"]}, index=pd.Index(["BBB", "AAA"], name="symbol"))
    assert peer_candidates(no_weight, "X") == ["BBB", "AAA"]                 # original order kept


def test_snapshot_from_info():
    s = snapshot_from_info("ACME", TECH_INFO)
    assert s.name == "Acme Corp" and s.market_cap == 50e9 and s.metrics["de"] == pytest.approx(1.5)
    assert snapshot_from_info("SPY", {"quoteType": "ETF"}) is None
    s2 = snapshot_from_info("X", {"quoteType": "equity", "shortName": "  X Co  "})
    assert s2.name == "X Co" and s2.market_cap is None


# ---------------------------------------------------------------- median & verdict

def test_peer_median():
    peers = [_snap("A", 1, pe=10.0), _snap("B", 1, pe=20.0), _snap("C", 1, pe=None),
             _snap("D", 1, pe=float("nan")), _snap("E", 1, pe=40.0)]
    assert peer_median(peers, "pe") == (20.0, 3)
    assert peer_median(peers[:2], "pe") == (None, 2)          # fewer than 3 values: no median
    assert peer_median([_snap("A", 1, pe=10.0)], "pe") == (None, 1)
    assert peer_median(peers, "roe") == (None, 0)


def test_peer_median_drops_outlier_multiples():
    peers = [_snap("A", 1, pe=20.0, roe=5.0), _snap("B", 1, pe=30.0, roe=6.0),
             _snap("C", 1, pe=40.0, roe=7.0), _snap("CRWD", 1, pe=2124.0, roe=900.0)]
    assert peer_median(peers, "pe") == (30.0, 3)               # P/E > 150x left out
    assert peer_median(peers, "roe") == (6.5, 4)               # uncapped metric unchanged
    assert is_outlier("pe", 150.1) and not is_outlier("pe", 150.0) and not is_outlier("pe", None)
    assert peer_median(peers[2:], "pe") == (None, 1)


@pytest.mark.parametrize("value, median, hib, exp", [
    (104.9, 100, True, "in line"),
    (95.1, 100, False, "in line"),
    (106, 100, True, "better"),
    (106, 100, False, "worse"),
    (94, 100, True, "worse"),
    (94, 100, False, "better"),
    (106, 100, None, "above"),
    (94, 100, None, "below"),
    (102, 100, None, "in line"),
    (-0.12, -0.10, True, "worse"),         # negative median: tolerance uses |median|
    (-0.104, -0.10, True, "in line"),
    (0.0, 0.0, True, "in line"),
    (None, 100, True, None),
    (100, None, True, None),
    (float("nan"), 100, True, None),
])
def test_verdict(value, median, hib, exp):
    assert verdict(value, median, hib) == exp


# ---------------------------------------------------------------- attach_peers

def test_attach_peers_bases():
    ratios = [
        Ratio(key="pe", label="P/E", group="Valuation", value=30.0, higher_is_better=False),
        Ratio(key="rev_growth", label="Rev", group="Growth", value=0.5, higher_is_better=True, peer_basis="yahoo"),
        Ratio(key="div_yield", label="Yield", group="Dividends", value=0.0, kind="pct", higher_is_better=True,
              peer_basis="none"),
        Ratio(key="peg", label="PEG", group="Valuation", value=1.0, higher_is_better=False),
    ]
    peers = [_snap("A", 1, pe=20.0, rev_growth=0.05, div_yield=0.02),
             _snap("B", 1, pe=24.0, rev_growth=0.07, div_yield=0.03),
             _snap("C", 1, pe=22.0, rev_growth=0.06, div_yield=0.025)]
    attach_peers(ratios, {"rev_growth": 0.10, "pe": 99.0}, peers)
    pe, rg, dy, peg = ratios
    assert (pe.peer_median, pe.peer_count, pe.compare_value, pe.verdict) == (22.0, 3, 30.0, "worse")
    assert rg.compare_value == 0.10 and rg.peer_median == pytest.approx(0.06) and rg.verdict == "better"
    assert dy.peer_median == pytest.approx(0.025) and dy.compare_value is None and dy.verdict is None
    assert peg.peer_median is None and peg.peer_count == 0 and peg.verdict is None


def test_attach_peers_yahoo_basis_missing_subject_value():
    r = Ratio(key="rev_growth", label="Rev", group="Growth", value=0.5, higher_is_better=True, peer_basis="yahoo")
    attach_peers([r], {}, [_snap("A", 1, rev_growth=0.1), _snap("B", 1, rev_growth=0.2), _snap("C", 1, rev_growth=0.15)])
    assert r.compare_value is None and r.verdict is None and math.isclose(r.peer_median, 0.15)
