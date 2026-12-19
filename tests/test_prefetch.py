"""core.prefetch: de-dup window, job lists, never raises (offline: every data function is faked)."""
from __future__ import annotations

import pytest

from core import prefetch
from core.models import CompanyProfile


class _SyncPool:
    """Runs submitted jobs immediately and records them."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def submit(self, fn, *args):
        self.calls.append(getattr(args[0], "__name__", str(args[0])) if fn is prefetch._run else fn.__name__)
        return fn(*args)


def _boom(*_a, **_k):
    raise RuntimeError("network down")


@pytest.fixture
def pool(monkeypatch):
    p = _SyncPool()
    monkeypatch.setattr(prefetch, "_POOL", p)
    monkeypatch.setattr(prefetch, "_started", {})
    monkeypatch.setattr(prefetch, "ensure_shared_session", lambda: None)
    for name in ("get_history", "get_news_raw", "get_macro", "get_profile", "get_financials", "get_close_series",
                 "get_dividends", "get_fx_series", "get_earnings_raw", "get_ownership_raw", "get_analyst_raw",
                 "get_info", "get_peers", "load_fundamentals"):
        monkeypatch.setattr(prefetch, name, _boom)
    return p


def _prof(sym="XYZ", ccy="USD", fin_ccy="USD", fund=False) -> CompanyProfile:
    return CompanyProfile(symbol=sym, name=f"{sym} Corp", quote_type="ETF" if fund else "EQUITY", currency=ccy,
                          financial_currency=fin_ccy, market_cap=5e10, is_fund=fund)


def test_once_dedups_within_window():
    prefetch._started.clear()
    assert prefetch._once(("ABC", "symbol"), now=100.0)
    assert not prefetch._once(("ABC", "symbol"), now=100.0 + prefetch.RECENT_S - 1)
    assert prefetch._once(("ABC", "profile"), now=101.0)              # other phase: separate key
    assert prefetch._once(("ABC", "symbol"), now=100.0 + prefetch.RECENT_S + 1)


def test_once_table_is_bounded():
    prefetch._started.clear()
    for i in range(prefetch._MAX_KEYS + 50):
        prefetch._once((f"S{i}", "symbol"), now=float(i))           # all inside the window
    assert len(prefetch._started) <= prefetch._MAX_KEYS


def test_start_symbol_never_raises_and_dedups(pool):
    prefetch.start_symbol("xyz")
    first = list(pool.calls)
    assert first == ["_profile_then_fundamentals", "_boom", "_boom", "_boom", "_boom"]
    prefetch.start_symbol("XYZ")                                     # same symbol, within the window
    assert pool.calls == first
    prefetch.start_symbol("")                                        # empty: nothing
    prefetch.start_symbol(None)
    assert pool.calls == first


def test_start_symbol_survives_internal_errors(monkeypatch, pool):
    monkeypatch.setattr(prefetch, "normalize_symbol", _boom)
    prefetch.start_symbol("XYZ")                                     # must not raise
    monkeypatch.setattr(prefetch, "_POOL", None)                    # submit itself fails
    monkeypatch.setattr(prefetch, "normalize_symbol", lambda s: s)
    prefetch.start_symbol("ABC")


def test_start_profile_never_raises_and_dedups(pool):
    prefetch.start_profile(_prof())
    n = len(pool.calls)
    assert n == 9                                                    # 7 fetches + peers + load_fundamentals
    prefetch.start_profile(_prof())
    assert len(pool.calls) == n
    prefetch.start_profile(None)
    prefetch.start_profile(_prof("FND", fund=True))                 # funds: nothing to warm
    assert len(pool.calls) == n


def test_profile_chain_starts_phase_b(monkeypatch, pool):
    from core.fetch import FetchResult
    monkeypatch.setattr(prefetch, "get_profile", lambda s: FetchResult(value=_prof(s)))
    prefetch.start_symbol("CHN")
    assert ("CHN", "profile") in prefetch._started
    assert len(pool.calls) == 5 + 9


def test_peers_prefetched_only_when_cache_key_is_stable():
    names = lambda p: [getattr(f, "__name__", "") for f, _ in prefetch.profile_jobs(p)]  # noqa: E731
    assert "_peers" in names(_prof(ccy="USD", fin_ccy="USD"))
    assert "_peers" in names(_prof(ccy="JPY", fin_ccy="JPY"))
    assert "_peers" not in names(_prof(ccy="GBp", fin_ccy="USD"))   # BP.L-style: key needs ctx
    assert "load_fundamentals" in names(_prof(ccy="GBp", fin_ccy="USD"))
    assert prefetch.profile_jobs(_prof(fund=True)) == []
