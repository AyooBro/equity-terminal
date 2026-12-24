"""Regression tests of the safety review: honest numbers when Yahoo is thin, mixed currencies, n/m DCF."""
from __future__ import annotations

import time
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from core import data, data_events, data_fin, dcf, fundamentals, prefetch, valuation
from core.data_events import EarningsRaw
from core.fetch import BriefCache, call_with_retry
from core.fmt import fmt_change, fmt_price, price_decimals
from core.info_fallback import FALLBACK_SOURCE_KEY, chart_info
from core.models import CompanyProfile
from core.peers import yahoo_metrics
from core.yf_session import parse_statement_currency
from ui.sections.valuation import _ff_caption
from ui.widgets import change_span


def _raise(*_a):
    raise AssertionError("must not be called")


# ---------------------------------------------------------------- thin Yahoo profile
def _dated(*pairs):
    return pd.Series([v for _, v in pairs], index=pd.DatetimeIndex([d for d, _ in pairs]).tz_localize("Europe/London"))


def test_pence_market_cap_and_previous_close():
    meta = {"instrumentType": "EQUITY", "currency": "GBp", "regularMarketPrice": 561.7,
            "exchangeTimezoneName": "Europe/London", "regularMarketTime": pd.Timestamp("2026-12-24 12:48Z")}
    with_today = _dated(("2026-12-22", 566.4), ("2026-12-23", 564.1), ("2026-12-24", 561.7))
    info = chart_info("BP.L", meta, with_today, 1e9)
    assert info["marketCap"] == pytest.approx(5.617e9)
    assert info["regularMarketPreviousClose"] == 564.1
    assert chart_info("BP.L", meta, with_today.iloc[:2])["regularMarketPreviousClose"] == 564.1   # no bar today yet


def test_statement_currency_is_the_newest_one():
    reply = {"timeseries": {"result": [
        {"meta": {}, "annualTotalRevenue": [{"asOfDate": "2023-12-31", "currencyCode": "USD"}, None,
                                            {"asOfDate": "2025-12-31", "currencyCode": "TWD"}]},
        {"meta": {"type": ["annualTotalAssets"]}}]}}
    assert parse_statement_currency(reply) == "TWD"
    assert parse_statement_currency({"timeseries": {"result": [{"meta": {}}]}}) is None
    assert parse_statement_currency(None) is None


def test_no_statements_when_their_currency_is_unknown(monkeypatch):
    monkeypatch.setattr(fundamentals, "get_financials", _raise)
    p = CompanyProfile(symbol="TSM", name="TSM", quote_type="EQUITY", currency="USD", basic_only=True)
    f = fundamentals.load_fundamentals(p)
    assert f.ctx is None and not f.ratios and "basic data" in f.errors[0]
    assert "load_fundamentals" not in [j[0].__name__ for j in prefetch.profile_jobs(p)]


def test_not_found_is_not_remembered_by_the_profile(monkeypatch):
    when = datetime(2026, 12, 24, 9, tzinfo=timezone.utc)
    answers = [{}, {"quoteType": "EQUITY", "regularMarketPrice": 5.0, data.FETCHED_KEY: when}]
    monkeypatch.setattr(data, "_info_cached", lambda s: answers.pop(0))
    assert data.get_profile("NEWCO").error == "not_found"
    assert data.get_profile("NEWCO").value.fetched_at == when            # and the time shown is Yahoo's


def test_outage_is_not_reported_as_unknown_ticker(monkeypatch):
    fake = SimpleNamespace(history=lambda **k: pd.DataFrame(), history_metadata={})
    monkeypatch.setattr(data.yf, "Ticker", lambda s: fake)
    monkeypatch.setattr(data, "chart_status", lambda s: 429)
    with pytest.raises(data.DataUnavailable):
        data._yf_chart_info("AAPL")
    monkeypatch.setattr(data, "chart_status", lambda s: 404)
    assert data._yf_chart_info("ZZZQXJ") == {}


def test_basics_only_peer_is_not_accepted(monkeypatch):
    info = {"quoteType": "EQUITY", "regularMarketPrice": 5.0, "marketCap": 1e12, FALLBACK_SOURCE_KEY: "chart"}
    monkeypatch.setattr(data_fin, "_info_cached", lambda s: info)
    assert data_fin.get_peer_snapshot("MSFT").value is None


# ---------------------------------------------------------------- short-lived empty answers
def test_brief_cache_expires_copies_and_stays_small():
    c = BriefCache(ttl_s=0.2, max_entries=3)
    for i in range(10):
        c.put(i, [i])
    assert len(c._data) <= 3
    c.get(9).append("x")
    assert c.get(9) == [9]
    time.sleep(0.25)
    assert c.get(9) is None


def test_empty_events_are_kept_only_briefly(monkeypatch):
    calls = []
    monkeypatch.setattr(data_events, "_BRIEF", BriefCache())

    def cached(sym):
        calls.append(sym)
        return data_events._complete(EarningsRaw(), ("calendar", "dates"))
    assert data_events._guard(cached, "NEW").ok and data_events._guard(cached, "NEW").ok
    assert len(calls) == 1
    data_events._BRIEF.clear()                                           # minutes later
    data_events._guard(cached, "NEW")
    assert len(calls) == 2


def test_timed_out_call_reports_an_error():
    assert not call_with_retry(time.sleep, 0.3, retries=1, timeout_s=0.02).ok


# ---------------------------------------------------------------- numbers
def test_small_prices_keep_their_digits():
    assert fmt_price(0.00001234, "USD") == "$0.00001234" and fmt_price(0.0042, "USD") == "$0.0042"
    assert fmt_price(0.5, "USD") == "$0.50" and fmt_price(0, "USD") == "$0.00" and fmt_price(1.5, "USD") == "$1.50"
    assert fmt_price(1.08567, "USD", price_decimals("EURUSD=X")) == "$1.0857"
    assert fmt_change(0.0000049, None) == "+0.00" and fmt_change(1.234, 0.0045) == "+1.23 (+0.45%)"
    assert price_decimals("PEPE-USD", None, 0.00000396) == 9 and price_decimals("X", None, 0.5) == 4
    assert price_decimals("AAPL", None, 150.0) == 2 and price_decimals("X", None, 0.0) == 2
    assert "+0.0012 (+0.11%)" in change_span(0.0012, 0.0011, decimals=4)


def test_multiples_across_currencies_are_dropped():
    base = {"currency": "USD", "financialCurrency": "JPY", "priceToSalesTrailing12Months": 0.5, "priceToBook": 1.1,
            "enterpriseToEbitda": 3.0, "enterpriseToRevenue": 0.4, "trailingPE": 9.0}
    m = yahoo_metrics(base)
    assert [m[k] for k in ("ps", "pb", "ev_ebitda", "ev_sales")] == [None] * 4 and m["pe"] == 9.0
    same = yahoo_metrics({**base, "currency": "GBp", "financialCurrency": "GBP"})
    assert same["ps"] == 0.5 and same["pb"] == 1.1
    assert yahoo_metrics({"currency": "USD", "financialCurrency": "USD", "priceToBook": 0.001})["pb"] is None   # BRK-B


BASE = dcf.Assumptions(revenue0=1000.0, margin0=0.20, growth=(0.10,) * 5, target_margin=0.20, tax_rate=0.25,
                       capex_pct=0.05, da_pct=0.05, nwc_pct=0.10, wacc=0.10, terminal_growth=0.02, net_debt=100.0)


def test_negative_long_run_cash_flow_gives_no_fair_value():
    bad = replace(BASE, target_margin=0.0, net_debt=-50_000.0)           # huge cash hides a cash-burning business
    r = dcf.run(bad)
    assert r.fcff_terminal < 0 < r.equity and not r.meaningful
    assert valuation.fair_value(bad, 2000.0, 20.0) == 0.0 and valuation.dcf_range(bad, 2000.0, 20.0) is None
    assert dcf.run(BASE).meaningful


def test_dropped_methods_are_named():
    bars = [SimpleNamespace(label="DCF", mid=30.0)]
    assert _ff_caption(bars, 20.0, "USD").startswith("Every method's")
    text = _ff_caption(bars, 20.0, "USD", ["EV/EBITDA"])
    assert "Every" not in text and "EV/EBITDA" in text and "no value left" in text
