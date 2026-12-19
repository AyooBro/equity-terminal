"""Offline tests for the analyst-style summary: rule-based text, Claude mode (fake client) and gather()."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
import streamlit

from core import summary_ai, summary_data, summary_events
from core.fetch import FetchResult
from core.fundamentals import Fundamentals
from core.models import CompanyProfile
from core.summary import SECTION_TITLES, THRESHOLDS, rule_based

GROWER = {
    "snapshot": {"name": "Grow Co", "symbol": "GRW", "quote_type": "EQUITY", "sector": "Technology",
                 "industry": "Software", "country": "United States", "currency": "USD", "price": 100.0,
                 "is_fund": False, "is_financial": False, "desc": "Grow Co sells software.", "mcap": 5.0e10,
                 "cap_ccy": "USD"},
    "growth": {"basis": "FY2025 YoY", "rev_fy": 0.15, "eps_fy": 0.30, "rev_cagr3": 0.12, "eps_cagr3": 0.2,
               "rev_mrq": 0.18, "eps_mrq": 0.25, "rev_mrq_peer": 0.08, "rev_mrq_vs": "better"},
    "profitability": {"gross_margin": {"v": 0.7}, "op_margin": {"v": 0.3, "peer": 0.2, "vs": "better"},
                      "net_margin": {"v": 0.22}, "roe": {"v": 0.25}, "roic": {"v": 0.2}},
    "health": {"current": {"v": 2.1}, "quick": {"v": 1.8}, "de": {"v": 0.3}, "nd_ebitda": {"v": -0.5},
               "int_cov": {"v": 40.0}},
    "valuation": {"multiples": {"pe": {"v": 30.0, "peer": 25.0, "vs": "worse"},
                                "ev_ebitda": {"v": 15.0, "peer": 18.0, "vs": "better"}},
                  "dcf": {"fair": 130.0, "upside": 0.3, "verdict": "undervalued", "low": 110.0, "high": 150.0,
                          "tv_share": 0.6},
                  "comps": {"n_peers": 6, "implied": {"pe": 90.0, "ev_ebitda": 120.0}}},
    "technicals": {"vs_sma50": 0.03, "vs_sma200": 0.12, "rsi": 70.0, "macd": "bullish",
                   "readout": "Trading above its 200-day average, RSI overbought (70.0), MACD bullish.",
                   "ret_1y": 0.35, "cagr_3y": 0.2, "vol_1y": 0.3, "max_dd_1y": -0.15, "beta_1y": 1.1},
    "events": {"earnings": {"next": "2027-01-20", "days_until": 33, "beats": 7, "misses": 1, "in_line": 0},
               "analyst": {"label": "Buy", "score": 2.0, "n": 30, "buy_share": 0.7, "target_mean": 125.0,
                           "target_upside": 0.25},
               "news": {"positive": 8, "negative": 1, "neutral": 6, "total": 15},
               "insiders_6m": {"buys": 0, "sells": 5, "net_shares": -10000.0}},
    "gaps": [],
}


def _loss_maker() -> dict:
    m = copy.deepcopy(GROWER)
    m["growth"].update(rev_fy=-0.08, eps_fy=None, rev_mrq=-0.1)
    m["profitability"] = {"gross_margin": {"v": 0.2}, "op_margin": {"v": -0.15}, "net_margin": {"v": -0.2},
                          "roe": {"v": -0.3}}
    m["health"] = {"current": {"v": 0.8}, "nd_ebitda": {"v": 4.0}, "int_cov": {"v": 1.5}}
    m["valuation"]["dcf"] = {"fair": 40.0, "upside": -0.6, "verdict": "overvalued"}
    m["events"]["earnings"].update(beats=2, misses=6)
    m["events"]["analyst"].update(label="Sell", target_upside=-0.3)
    m["technicals"].update(max_dd_1y=-0.5, vol_1y=0.6, ret_1y=-0.4)
    return m


def _bank() -> dict:
    m = copy.deepcopy(GROWER)
    m["snapshot"].update(is_financial=True, industry="Banks - Diversified")
    m["profitability"] = {"net_margin": {"v": 0.3}, "roe": {"v": 0.16}, "roic": {"v": 0.1}}
    m["health"] = {"de": {"v": 1.4}}
    m["valuation"].pop("dcf")
    return m


FUND = {"snapshot": {"name": "Index ETF", "symbol": "IDX", "quote_type": "ETF", "currency": "USD", "price": 500.0,
                     "is_fund": True, "is_financial": False, "net_assets": 6e11, "cap_ccy": "USD"},
        "technicals": {"vs_sma200": -0.02, "rsi": 50.0, "ret_1y": 0.1},
        "events": {"news": {"positive": 1, "negative": 1, "neutral": 3, "total": 5}}, "gaps": []}


def _sec(s, title):
    return dict(s.sections)[title]


def _texts(s, title):
    return " | ".join(b.text for b in _sec(s, title))


# ------------------------------------------------------------------ rule-based
def test_grower_sections_order_and_tones():
    s = rule_based(GROWER)
    assert s.mode == "rule" and [t for t, _ in s.sections] == list(SECTION_TITLES)
    assert all(b.tone in ("pos", "neg", "neutral") for _, bl in s.sections for b in bl)
    growth = _sec(s, "Growth")
    assert growth[0].tone == "pos" and "YoY, strong)" in growth[0].text and "15.0%" in growth[0].text
    assert "faster than the peer median" in growth[2].text
    assert all(b.tone == "neutral" for b in _sec(s, "Profitability"))      # levels are context, not gains
    assert all(b.tone == "neutral" for b in _sec(s, "Balance-sheet health"))
    assert "net cash" in _texts(s, "Balance-sheet health")
    val = _sec(s, "Valuation (vs peers and vs DCF)")
    dcf_b = next(b for b in val if "DCF fair value" in b.text)
    assert dcf_b.tone == "pos" and "undervalued" in dcf_b.text and "$130.00" in dcf_b.text
    assert "cheaper than peers on EV/EBITDA" in _texts(s, "Valuation (vs peers and vs DCF)")
    tech = _texts(s, "Technical posture")
    assert "overbought" in tech                                             # RSI exactly 70 = boundary
    rsi_b = next(b for b in _sec(s, "Technical posture") if b.text.startswith("RSI"))
    assert rsi_b.tone == "neutral"
    watch = _sec(s, "What to watch")
    assert next(b for b in watch if "EPS record" in b.text).tone == "pos"
    assert next(b for b in watch if "consensus" in b.text).tone == "pos"
    assert next(b for b in watch if "target" in b.text).tone == "pos"      # +25% > margin of safety
    assert next(b for b in watch if "headlines" in b.text).tone == "pos"
    assert next(b for b in watch if "Insiders" in b.text).tone == "neg"
    assert s.note is None


def test_threshold_boundaries():
    m = copy.deepcopy(GROWER)
    m["growth"]["rev_fy"] = THRESHOLDS["growth_strong"] - 0.001
    m["technicals"]["rsi"] = THRESHOLDS["rsi_overbought"] - 0.1
    m["events"]["analyst"]["target_upside"] = THRESHOLDS["margin_of_safety"]   # not beyond: neutral
    m["events"]["news"] = {"positive": 4, "negative": 2, "neutral": 4, "total": 10}  # tilt 2 < 3
    s = rule_based(m)
    assert "strong" not in _sec(s, "Growth")[0].text
    assert "overbought" not in " ".join(b.text for b in _sec(s, "Technical posture")[1:])
    watch = _sec(s, "What to watch")
    assert next(b for b in watch if "target" in b.text).tone == "neutral"
    assert next(b for b in watch if "headlines" in b.text).tone == "neutral"
    m["growth"]["rev_fy"] = 0.0
    g0 = _sec(rule_based(m), "Growth")[0]
    assert "was flat at 0.0%" in g0.text and g0.tone == "neutral"     # 0.0% is neither ▲ nor ▼


def test_loss_maker_negative_tones_and_risks():
    s = rule_based(_loss_maker())
    g0 = _sec(s, "Growth")[0]
    assert g0.tone == "neg" and "declined 8.0%" in g0.text
    prof = _sec(s, "Profitability")[0]
    assert prof.tone == "neg" and "loss-making" in prof.text
    risks = _sec(s, "Key risks")
    text = " | ".join(b.text for b in risks)
    for frag in ("shrinking", "loss-making", "net debt/EBITDA 4.0x", "interest cover", "Current ratio below 1",
                 "DCF value", "High volatility", "Deep drawdown", "Missed EPS", "Sell"):
        assert frag in text, frag
    assert next(b for b in risks if "shrinking" in b.text).tone == "neg"
    assert next(b for b in risks if "High leverage" in b.text).tone == "neutral"
    dcf_b = next(b for b in _sec(s, "Valuation (vs peers and vs DCF)") if "DCF" in b.text)
    assert dcf_b.tone == "neg" and "overvalued" in dcf_b.text
    assert "short-term liabilities exceed" in _texts(s, "Balance-sheet health")


def test_bank_skips_industrial_metrics():
    s = rule_based(_bank())
    assert [t for t, _ in s.sections] == list(SECTION_TITLES)
    assert "Bank/insurer" in _texts(s, "Business snapshot")
    assert "do not apply to banks" in _texts(s, "Balance-sheet health")
    assert "ROIC" not in _texts(s, "Profitability") and "gross" not in _texts(s, "Profitability")
    assert "DCF" not in _texts(s, "Valuation (vs peers and vs DCF)")


def test_fund_has_fewer_sections():
    s = rule_based(FUND)
    assert [t for t, _ in s.sections] == ["Business snapshot", "Technical posture", "Key risks", "What to watch"]
    snap = _texts(s, "Business snapshot")
    assert "Net assets 600.00B USD" in snap and "price trend, risk and news" in snap


@pytest.mark.parametrize("metrics", [None, {}, {"gaps": ["x: boom"]},
                                     {k: None for k in ("snapshot", "growth", "profitability", "health", "valuation",
                                                        "technicals", "events", "gaps")},
                                     {"snapshot": {"name": None}, "growth": "garbage", "valuation": {"dcf": 3},
                                      "events": {"earnings": {"beats": None}}}])
def test_missing_or_malformed_never_raises(metrics):
    s = rule_based(metrics)
    assert [t for t, _ in s.sections] == list(SECTION_TITLES)
    assert all(bl for _, bl in s.sections)                                   # every card has a line
    if metrics and metrics.get("gaps"):
        assert "x: boom" in s.note


# ------------------------------------------------------------------ Claude mode (fake client)
class _FakeClient:
    calls: list[dict] = []
    reply = None
    error: Exception | None = None

    def __init__(self, **kwargs):
        self.init = kwargs
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        _FakeClient.calls.append(kwargs)
        if _FakeClient.error is not None:
            raise _FakeClient.error
        return _FakeClient.reply


@pytest.fixture
def fake(monkeypatch):
    summary_ai._cached.clear()
    _FakeClient.calls, _FakeClient.reply, _FakeClient.error = [], None, None
    monkeypatch.setattr(anthropic, "Anthropic", _FakeClient)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    yield _FakeClient
    summary_ai._cached.clear()


def _reply(text, stop="end_turn"):
    blocks = [SimpleNamespace(type="thinking", thinking="")]
    blocks += [SimpleNamespace(type="text", text=text)] if text else []
    return SimpleNamespace(stop_reason=stop, content=blocks)


def test_claude_success_uses_configured_call(fake):
    fake.reply = _reply("### Facts\n- Revenue $10B")
    res = summary_ai.claude_summary("GRW", "2026-12-18", json.dumps(GROWER))
    assert res.ok and res.value.text.startswith("### Facts") and res.value.sent_json == json.dumps(GROWER)
    kw = fake.calls[0]
    assert kw["model"] == summary_ai.MODEL == "claude-opus-5-5"
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["output_config"] == {"effort": "medium"} and kw["system"] == summary_ai.SYSTEM_PROMPT
    assert kw["messages"][0]["content"].startswith("Metrics JSON:\n")
    summary_ai.claude_summary("GRW", "2026-12-18", json.dumps(GROWER))   # same key/day -> cached
    assert len(fake.calls) == 1
    moved = copy.deepcopy(GROWER)
    moved["snapshot"]["price"] = 101.0                                     # price tick later the same day
    again = summary_ai.claude_summary("GRW", "2026-12-18", json.dumps(moved))
    assert len(fake.calls) == 1 and again.value.sent_json == json.dumps(GROWER)   # per ticker/day, not re-billed
    summary_ai.claude_summary("GRW", "2026-12-19", json.dumps(moved))     # next day -> new call
    assert len(fake.calls) == 2
    assert "test-key" not in repr(summary_ai._cached("GRW", "2026-12-19", "{}"))   # key never cached


def test_claude_refusal_and_empty(fake):
    fake.reply = _reply("partial", stop="refusal")
    res = summary_ai.claude_summary("REF", "2026-12-18", "{}")
    assert not res.ok and "declined" in res.error
    fake.reply = _reply("")
    res = summary_ai.claude_summary("EMP", "2026-12-18", "{}")
    assert not res.ok and "empty" in res.error


def test_claude_exceptions_become_errors_and_are_not_cached(fake):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    fake.error = anthropic.AuthenticationError("bad key", response=httpx2.Response(401, request=req), body=None)
    res = summary_ai.claude_summary("AUTH", "2026-12-18", "{}")
    assert isinstance(res, FetchResult) and res.error == "invalid API key"
    fake.error = anthropic.APIConnectionError(request=req)
    assert summary_ai.claude_summary("AUTH", "2026-12-18", "{}").error == "could not reach the Anthropic API"
    fake.error = RuntimeError("boom")
    assert "RuntimeError" in summary_ai.claude_summary("AUTH", "2026-12-18", "{}").error
    fake.error, fake.reply = None, _reply("ok now")
    assert summary_ai.claude_summary("AUTH", "2026-12-18", "{}").value.text == "ok now"   # failures not cached
    assert len(fake.calls) == 4


def test_no_key(monkeypatch, fake, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(summary_ai, "ENV_FILE", tmp_path / "none.env")

    class _NoSecrets:
        def get(self, key, default=None):
            raise FileNotFoundError("no secrets.toml")

    monkeypatch.setattr(streamlit, "secrets", _NoSecrets())
    assert summary_ai.api_key() is None
    res = summary_ai.claude_summary("NOK", "2026-12-18", "{}")
    assert not res.ok and "ANTHROPIC_API_KEY" in res.error and fake.calls == []
    monkeypatch.setattr(streamlit, "secrets", {"ANTHROPIC_API_KEY": "from-secrets"})
    assert summary_ai.api_key() == "from-secrets"


# ------------------------------------------------------------------ gather
def _fail(*_a, **_k):
    return FetchResult(None, "boom")


@pytest.fixture
def offline(monkeypatch):
    for name in ("get_history", "get_risk_free"):
        monkeypatch.setattr(summary_data, name, _fail)
    for name in ("get_earnings_raw", "get_analyst_raw", "get_news_raw", "get_ownership_raw"):
        monkeypatch.setattr(summary_events, name, _fail)


def test_gather_all_fetches_fail(offline):
    p = CompanyProfile(symbol="XYZ", name="Xyz Corp", quote_type="EQUITY", currency="USD", price=10.0,
                       market_cap=1e9, description="Xyz makes things. It is old. It is big.")
    m = summary_data.gather(p, Fundamentals(None, None, errors=["statements: boom"]))
    json.dumps(m)
    assert m["snapshot"]["symbol"] == "XYZ" and m["snapshot"]["desc"].startswith("Xyz makes things.")
    gaps = " ".join(m["gaps"])
    for frag in ("fundamentals", "technicals", "earnings", "news", "insiders"):
        assert frag in gaps, frag
    assert m["growth"] is None and m["valuation"] is None
    assert rule_based(m).sections                                            # still renders


def test_gather_broken_fundamentals_and_fund(offline):
    p = CompanyProfile(symbol="XYZ", name="Xyz Corp", quote_type="EQUITY", price=10.0, market_cap=1e9)
    m = summary_data.gather(p, Fundamentals(None, ctx=object(), ratios=[]))   # ctx without any attributes
    assert any(g.startswith("growth") for g in m["gaps"])
    assert any(g.startswith("dcf") for g in m["gaps"])
    json.dumps(m)
    f = CompanyProfile(symbol="IDX", name="Index ETF", quote_type="ETF", is_fund=True, net_assets=5e11)
    mf = summary_data.gather(f, None)
    assert set(mf) == {"snapshot", "technicals", "events", "gaps"} and mf["snapshot"]["net_assets"] == 5e11
    assert len(json.dumps(mf)) < 3000


def test_r4_rounding():
    assert summary_data.r4(123456.789) == 123500.0 and summary_data.r4(0.000123456) == 0.0001235
    assert summary_data.r4(float("nan")) is None and summary_data.r4(None) is None and summary_data.r4(0) == 0.0

