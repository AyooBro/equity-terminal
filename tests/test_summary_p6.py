"""Phase-6 summary fixes: one 1-year return definition, full-precision prices, DCF on the input grid,
loss / flat / insurer / negative-equity wording, and hover titles on Key risks and What to watch."""
from __future__ import annotations

import copy
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from core import compare, dcf, summary_data, valuation
from core.fundamentals import Fundamentals
from core.models import CompanyProfile
from core.prices import period_return, slice_daily
from core.summary import rule_based
from tests.test_summary import GROWER, _loss_maker, _sec, _texts, offline  # noqa: F401 - offline is a fixture

NY = "America/New_York"


def _daily(n: int = 600, seed: int = 1) -> pd.DataFrame:
    idx = pd.bdate_range("2024-06-03", periods=n, tz=NY) + pd.Timedelta(hours=16)
    close = 100 * np.cumprod(1 + np.random.default_rng(seed).normal(0, 0.02, n))
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1.0}, index=idx)


def test_calendar_return_is_the_price_chart_number():
    df = _daily()
    chart = period_return(slice_daily(df, 12)["close"])            # ui/sections/price.py 1Y caption
    assert compare.calendar_return(df["close"]) == pytest.approx(chart)
    assert compare.price_metrics(df["close"])["ret_1y"] == pytest.approx(chart)
    assert compare.calendar_return(df["close"].iloc[-200:]) is None    # < 1 calendar year: no "1Y" figure
    assert compare.calendar_return(None) is None


@pytest.mark.usefixtures("offline")
def test_gather_ret_1y_matches_price_chart(monkeypatch):
    from core.fetch import FetchResult
    df = _daily()
    hist = FetchResult(SimpleNamespace(df=df))
    monkeypatch.setattr(summary_data, "get_history", lambda *_a, **_k: hist)
    p = CompanyProfile(symbol="SPY", name="SPY", quote_type="ETF", is_fund=True, price=726.57, currency="USD")
    m = summary_data.gather(p, None)
    chart = period_return(slice_daily(df, 12)["close"])
    assert m["technicals"]["ret_1y"] == summary_data.r4(chart)
    assert m["snapshot"]["price"] == 726.57
    assert "calendar 1Y, as on the price chart" in _texts(rule_based(m), "Technical posture")


def test_prices_keep_full_precision():
    assert summary_data.px(304.53) == 304.53 and summary_data.px(45777.5) == 45777.5
    assert summary_data.px(7301.33) == 7301.33 and summary_data.px(0.00123456) == 0.00123456
    assert summary_data.px(None) is None and summary_data.px(float("inf")) is None
    m = copy.deepcopy(GROWER)
    m["snapshot"]["price"] = 304.53
    m["events"]["analyst"]["target_mean"] = 371.83
    s = rule_based(m)
    assert "price $304.53" in _texts(s, "Business snapshot")
    assert "$371.83" in _texts(s, "What to watch")


def _assumptions(**kw) -> dcf.Assumptions:
    base = dict(revenue0=1e11, margin0=0.3, growth=(0.1234, 0.11, 0.09, 0.07, 0.05), target_margin=0.3127,
                tax_rate=0.1666, capex_pct=0.0432, da_pct=0.0377, nwc_pct=0.0512, wacc=0.14834,
                terminal_growth=0.025, net_debt=-5e10, exit_multiple=21.37)
    base.update(kw)
    return dcf.Assumptions(**base)


@pytest.mark.usefixtures("offline")
def test_dcf_uses_the_valuation_card_drivers(monkeypatch):
    a = _assumptions()
    setup = SimpleNamespace(base=a, rf=0.042, error=None)
    monkeypatch.setattr(summary_data.valuation, "exit_multiple", lambda *_a: (None, ""))
    monkeypatch.setattr(summary_data, "build_setup", lambda *_a: setup)
    p = CompanyProfile(symbol="NVDA", name="Nvidia", quote_type="EQUITY", price=140.03, market_cap=3.4e12)
    d = summary_data._dcf(p, Fundamentals(None, ctx=SimpleNamespace(mcap=3.4e12), ratios=[]), [])
    card = valuation.round_to_input_grid(a, dcf.max_terminal_growth(0.042))   # what dcf_ui shows (14.8% WACC)
    fair = dcf.per_share(dcf.run(card).equity, 3.4e12, 140.03)
    assert d["wacc"] == 0.148 and d["fair"] == summary_data.px(fair)
    unrounded = dcf.per_share(dcf.run(a).equity, 3.4e12, 140.03)
    assert summary_data.px(unrounded) != d["fair"]                             # the old mismatch


def test_wording_operating_loss_flat_growth_insurer_and_grammar():
    s = rule_based(_loss_maker())
    om = next(b for b in _sec(s, "Profitability") if b.text.startswith("Operating margin"))
    assert "is negative (an operating loss)" in om.text and "thin" not in om.text and om.tone == "neg"
    m = copy.deepcopy(GROWER)
    m["growth"]["rev_fy"] = 0.0003                                             # prints as 0.0%
    g0 = _sec(rule_based(m), "Growth")[0]
    assert g0.tone == "neutral" and "was flat at 0.0%" in g0.text
    bank = copy.deepcopy(GROWER)
    bank["snapshot"].update(is_financial=True)
    snap = _texts(rule_based(bank), "Business snapshot")
    assert "banks and insurers" in snap and "lender" not in snap
    m["events"]["insiders_6m"] = {"buys": 2, "sells": 1, "net_shares": 100.0}
    assert "2 buys, 1 sale (" in _texts(rule_based(m), "What to watch")


@pytest.mark.parametrize("flags, want, not_want", [
    ({"ev_negative": True, "net_cash": True}, "net cash does not offset", "net debt"),
    ({"ev_negative": True, "net_cash": False}, "negative present value", "net cash"),
    ({"ev_negative": False, "net_cash": False}, "net debt and other claims exceed", "present value"),
    ({}, "does not cover the claims", "net debt"),
])
def test_negative_equity_sentence_names_the_real_cause(flags, want, not_want):
    m = copy.deepcopy(GROWER)
    m["valuation"]["dcf"] = {"note": "negative equity value: default DCF not meaningful", "wacc": 0.1, **flags}
    text = _texts(rule_based(m), "Valuation (vs peers and vs DCF)")
    assert want in text and not_want not in text


def test_every_risk_and_watch_bullet_has_a_hover():
    for m in (GROWER, _loss_maker()):
        s = rule_based(m)
        for title in ("Key risks", "What to watch"):
            assert all(b.title for b in _sec(s, title)), title
    m = _loss_maker()
    m["valuation"]["dcf"]["tv_share"] = 0.9
    m["valuation"]["dcf"]["fair"] = 40.0
    val = _sec(rule_based(m), "Valuation (vs peers and vs DCF)")
    assert all(b.title for b in val if b.text.startswith(("Vs peers", "Terminal value")))


def test_dotenv_value_parsing(tmp_path):
    from core.summary_ai import _dotenv_value
    f = tmp_path / ".env"
    f.write_text('# comment\nOTHER=1\nexport ANTHROPIC_API_KEY="sk-test"\n', encoding="utf-8")
    assert _dotenv_value("ANTHROPIC_API_KEY", f) == "sk-test"
    assert _dotenv_value("MISSING", f) is None
    f.write_text("ANTHROPIC_API_KEY=\n", encoding="utf-8")
    assert _dotenv_value("ANTHROPIC_API_KEY", f) is None
    assert _dotenv_value("ANTHROPIC_API_KEY", tmp_path / "nope.env") is None
