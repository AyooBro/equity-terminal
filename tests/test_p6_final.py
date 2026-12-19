"""Phase 6 final pass: non-company wording, summary edge rules, partial fundamentals, shared session (offline)."""
from __future__ import annotations

import copy

import pandas as pd

from core import fundamentals, summary_data
from core.fetch import FetchResult
from core.models import CompanyProfile
from core.normalize import no_statements_reason
from core.peers import PeerSet
from core.summary import rule_based
from tests.fin_fixtures import base_fin
from tests.test_summary import FUND, GROWER


def _texts(s, title: str) -> str:
    return " ".join(b.text for t, bs in s.sections if t == title for b in bs)


def test_no_statements_reason_by_type():
    assert no_statements_reason("CRYPTOCURRENCY") == "a cryptocurrency is not a company and files no financial statements"
    assert "futures contract is not a company" in no_statements_reason("FUTURE")
    assert "index is a basket" in no_statements_reason("INDEX")
    assert "fund owns other securities" in no_statements_reason("ETF")


def test_summary_crypto_snapshot_uses_label_and_market_cap():
    p = CompanyProfile(symbol="BTC-USD", name="Bitcoin USD", quote_type="CRYPTOCURRENCY", currency="USD",
                       price=45777.5, market_cap=9.1e11, is_fund=True)
    snap = summary_data._snapshot(p)
    assert snap["mcap"] == 9.1e11 and "net_assets" not in snap and snap["non_company"] is True
    m = copy.deepcopy(FUND)
    m["snapshot"] = snap
    text = _texts(rule_based(m), "Business snapshot")
    assert "CRYPTOCURRENCY" not in text and "Cryptocurrency" in text
    assert "Market cap 910.00B USD" in text
    assert "A cryptocurrency is not a company" in text and "Funds and indices" not in text


def test_summary_fund_keeps_net_assets():
    text = _texts(rule_based(FUND), "Business snapshot")
    assert "Net assets" in text and "Funds and indices" in text


def test_growth_on_near_zero_base_is_nm_and_neutral():
    m = copy.deepcopy(GROWER)
    m["growth"].update(rev_fy=164.9)
    bullets = [b for t, bs in rule_based(m).sections if t == "Growth" for b in bs]
    rev = next(b for b in bullets if b.text.startswith("Revenue"))
    assert "n/m" in rev.text and rev.tone == "neutral" and "16490" not in rev.text.replace(",", "")
    m["growth"].update(rev_fy=-50.0)    # -5,000%: not reported as "shrinking" in key risks either
    assert "shrinking" not in _texts(rule_based(m), "Key risks")


def test_beta_short_history_is_flagged():
    m = copy.deepcopy(GROWER)
    m["technicals"]["beta_short"] = True
    assert "short history" in _texts(rule_based(m), "Technical posture")
    assert "short history" not in _texts(rule_based(GROWER), "Technical posture")


def _profile() -> CompanyProfile:
    return CompanyProfile(symbol="XYZ", name="Xyz", quote_type="EQUITY", currency="USD", price=20.0,
                          market_cap=2000.0)


def _stub_fetches(monkeypatch, fin_res, peer_res):
    monkeypatch.setattr(fundamentals, "get_financials", lambda *_a: fin_res)
    monkeypatch.setattr(fundamentals, "get_info", lambda *_a: FetchResult({}))
    monkeypatch.setattr(fundamentals, "get_close_series", lambda *_a: FetchResult(pd.Series(dtype=float)))
    monkeypatch.setattr(fundamentals, "get_fx_series", lambda *_a: FetchResult(pd.Series(dtype=float)))
    monkeypatch.setattr(fundamentals, "get_dividends", lambda *_a: FetchResult(pd.Series(dtype=float)))
    monkeypatch.setattr(fundamentals, "get_peers", lambda *_a, **_k: peer_res)


def test_load_fundamentals_keeps_partial_statements_and_peers(monkeypatch):
    peers = PeerSet(peers=[], source="test")
    _stub_fetches(monkeypatch, FetchResult(base_fin(), "partial: balance: timeout"),
                  FetchResult(peers, "partial: MSFT: timeout"))
    f = fundamentals.load_fundamentals(_profile())
    assert f.ctx is not None and f.ratios and f.peers is peers
    assert "statements: partial: balance: timeout" in f.errors and "peers: partial: MSFT: timeout" in f.errors


def test_load_fundamentals_total_failure(monkeypatch):
    _stub_fetches(monkeypatch, FetchResult(None, "boom"), FetchResult(None, "x"))
    f = fundamentals.load_fundamentals(_profile())
    assert f.financials is None and f.ctx is None and f.errors == ["statements: boom"]


def test_watch_download_uses_shared_session(monkeypatch):
    from core import data_watch
    seen = {}
    monkeypatch.setattr(data_watch, "yf_session", lambda: "SHARED")
    monkeypatch.setattr(data_watch.yf, "download", lambda *a, **k: seen.update(k) or pd.DataFrame())
    data_watch._yf_download(["AAPL"])
    assert seen["session"] == "SHARED"
