"""Partial failures are returned (value + "partial: ..." error) but NOT cached; complete or legitimately
empty results are cached. Offline: the yfinance-facing helpers are faked."""
from __future__ import annotations

import pandas as pd
import pytest

from core import data, data_events, data_fin
from core.fetch import FetchResult


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr("core.fetch.time.sleep", lambda _s: None)      # no retry backoff in tests
    for fn in (data_fin._financials_cached, data_fin._peers_cached, data_events._earnings_cached,
               data_events._analyst_cached, data._search_cached):
        fn.clear()
    yield


def _stmt() -> pd.DataFrame:
    return pd.DataFrame({pd.Timestamp("2024-12-31"): [100.0, 40.0], pd.Timestamp("2023-12-31"): [90.0, 35.0]},
                        index=["Total Revenue", "Net Income"])


class _StmtFake:
    def __init__(self, fail: set[tuple[str, str]] = frozenset(), empty: bool = False) -> None:
        self.fail, self.empty, self.calls = set(fail), empty, 0

    def __call__(self, symbol: str, kind: str, freq: str) -> pd.DataFrame:
        self.calls += 1
        if (kind, freq) in self.fail:
            raise ConnectionError(f"{kind} {freq} timed out")
        return pd.DataFrame() if self.empty else _stmt()


# ---------------------------------------------------------------- statements
def test_financials_partial_is_returned_but_not_cached(monkeypatch):
    fake = _StmtFake(fail={("balance", "yearly")})
    monkeypatch.setattr(data_fin, "_yf_statement", fake)
    res = data_fin.get_financials("PART", "USD")
    assert res.value is not None and res.error and res.error.startswith("partial:")
    assert "balance yearly" in res.error
    assert res.value.annual["balance"].empty and not res.value.annual["income"].empty
    calls = fake.calls
    data_fin.get_financials("PART", "USD")
    assert fake.calls > calls                                         # retried on the next call, not cached


def test_financials_trailing_failure_counts_as_partial(monkeypatch):
    monkeypatch.setattr(data_fin, "_yf_statement", _StmtFake(fail={("income", "trailing")}))
    res = data_fin.get_financials("TTMX", "USD")
    assert res.error and res.error.startswith("partial:") and res.value.ttm["income"].empty


def test_financials_complete_and_empty_are_cached(monkeypatch):
    fake = _StmtFake()
    monkeypatch.setattr(data_fin, "_yf_statement", fake)
    assert data_fin.get_financials("FULL", "USD").ok
    calls = fake.calls
    assert data_fin.get_financials("FULL", "USD").ok and fake.calls == calls
    etf = _StmtFake(empty=True)                                       # ETFs: every frame empty, no error
    monkeypatch.setattr(data_fin, "_yf_statement", etf)
    res = data_fin.get_financials("ETFX", "USD")
    assert res.ok and res.value.is_empty
    calls = etf.calls
    data_fin.get_financials("ETFX", "USD")
    assert etf.calls == calls


def test_financials_total_failure_is_an_error(monkeypatch):
    every = {(k, f) for k, f in data_fin._STMT_JOBS}
    monkeypatch.setattr(data_fin, "_yf_statement", _StmtFake(fail=every))
    res = data_fin.get_financials("DOWN", "USD")
    assert res.value is None and res.error and not res.error.startswith("partial")


# ---------------------------------------------------------------- event bundles
class _Ticker:
    calls = 0

    def __init__(self, symbol: str) -> None:
        type(self).calls += 1

    @property
    def recommendations(self):
        raise ConnectionError("recommendations timed out")

    @property
    def upgrades_downgrades(self):
        return pd.DataFrame({"Action": ["up"]})

    @property
    def analyst_price_targets(self):
        return {"mean": 10.0}


def test_event_bundle_partial_not_cached(monkeypatch):
    _Ticker.calls = 0
    monkeypatch.setattr(data_events.yf, "Ticker", _Ticker)
    res = data_events.get_analyst_raw("EVT")
    assert res.value is not None and res.error.startswith("partial:")
    assert res.value.targets == {"mean": 10.0} and res.value.recommendations.empty
    assert any("recommendations" in e for e in res.value.errors)
    data_events.get_analyst_raw("EVT")
    assert _Ticker.calls == 2                                          # second call fetched again


def test_event_bundle_complete_is_cached(monkeypatch):
    class _Ok(_Ticker):
        @property
        def recommendations(self):
            return pd.DataFrame()                                      # legitimately empty

    _Ok.calls = 0
    monkeypatch.setattr(data_events.yf, "Ticker", _Ok)
    assert data_events.get_analyst_raw("EVT2").ok
    data_events.get_analyst_raw("EVT2")
    assert _Ok.calls == 1


# ---------------------------------------------------------------- peers
def _info(sym: str, cap: float) -> dict:
    return {"quoteType": "EQUITY", "regularMarketPrice": 10.0, "marketCap": cap, "longName": f"{sym} Inc",
            "currency": "USD"}


def _peer_env(monkeypatch, bad: set[str]):
    top = pd.DataFrame({"market weight": [0.5, 0.3, 0.1, 0.05, 0.05]}, index=["SUBJ", "AAA", "BBB", "CCC", "DDD"])
    monkeypatch.setattr(data_fin, "_yf_top_companies", lambda kind, key: top)
    monkeypatch.setattr(data_fin, "_yf_group_name", lambda kind, key: "Widgets")
    calls: list[str] = []

    def fake_info(sym: str) -> FetchResult:
        calls.append(sym)
        return FetchResult(value=None, error="timed out") if sym in bad else FetchResult(value=_info(sym, 5e10))

    monkeypatch.setattr(data_fin, "get_info", fake_info)
    return calls


def test_peers_keep_list_order_and_cache_when_complete(monkeypatch):
    calls = _peer_env(monkeypatch, bad=set())
    res = data_fin.get_peers("SUBJ", "Subject Inc", "widgets", None, 1e11, limit=3)
    assert res.ok and [p.symbol for p in res.value.peers] == ["AAA", "BBB", "CCC"]
    n = len(calls)
    data_fin.get_peers("SUBJ", "Subject Inc", "widgets", None, 1e11, limit=3)
    assert len(calls) == n


def test_peers_partial_not_cached(monkeypatch):
    calls = _peer_env(monkeypatch, bad={"BBB"})
    res = data_fin.get_peers("SUBJ", "Subject Inc", "widgets", None, 1e11, limit=3)
    assert res.error and res.error.startswith("partial:") and "BBB" in res.error
    assert [p.symbol for p in res.value.peers] == ["AAA", "CCC", "DDD"]
    n = len(calls)
    data_fin.get_peers("SUBJ", "Subject Inc", "widgets", None, 1e11, limit=3)
    assert len(calls) > n


def test_peer_failure_after_limit_is_not_partial(monkeypatch):
    _peer_env(monkeypatch, bad={"DDD"})                                # DDD is never needed (limit 2)
    res = data_fin.get_peers("SUBJ", "Subject Inc", "widgets", None, 1e11, limit=2)
    assert res.ok and [p.symbol for p in res.value.peers] == ["AAA", "BBB"]


# ---------------------------------------------------------------- search
class _Search:
    def __init__(self, response: dict) -> None:
        self.response, self.quotes = response, response.get("quotes", [])


def test_search_non_json_reply_is_retried_not_cached(monkeypatch):
    calls: list[str] = []

    def fake(query, **_k):
        calls.append(query)
        return _Search({})                                             # yfinance swallowed a non-JSON reply

    monkeypatch.setattr(data.yf, "Search", fake)
    res = data.search_tickers("microsoft")
    assert res.error and res.value == []
    n = len(calls)
    assert n >= 2                                                      # retried inside call_with_retry
    data.search_tickers("microsoft")
    assert len(calls) > n                                              # failure not cached as "no match"


def test_search_real_no_match_is_cached(monkeypatch):
    calls: list[str] = []

    def fake(query, **_k):
        calls.append(query)
        return _Search({"quotes": [], "count": 0})

    monkeypatch.setattr(data.yf, "Search", fake)
    assert data.search_tickers("zzqqxx").ok
    n = len(calls)
    data.search_tickers("zzqqxx")
    assert len(calls) == n
