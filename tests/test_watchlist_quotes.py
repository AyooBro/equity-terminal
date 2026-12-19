"""Watchlist quote basis (unadjusted Close), per-row as-of dates and session reuse of fetched quotes (offline)."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from core import watchlist as wl

_DATES = pd.date_range("2026-12-15", periods=4, freq="B")


def _download(data: dict[str, tuple[list[float], list[float]]]) -> pd.DataFrame:
    """auto_adjust=False shape: (Ticker, Price) with both 'Adj Close' and 'Close'."""
    cols, values = [], []
    for sym, (close, adj) in data.items():
        for f, v in (("Open", close), ("High", close), ("Low", close), ("Close", close), ("Adj Close", adj),
                     ("Volume", [1.0] * len(close))):
            cols.append((sym, f))
            values.append(v)
    return pd.DataFrame(np.array(values).T, index=_DATES,
                        columns=pd.MultiIndex.from_tuples(cols, names=["Ticker", "Price"]))


def test_parse_uses_unadjusted_close_not_adj_close():
    # SPY-like ex-dividend day: adjusted prior close is lower than the quoted previous close.
    df = _download({"SPY": ([710.0, 712.0, 716.80, 726.57], [707.0, 709.0, 713.78, 726.57])})
    q = wl.parse_download(df, ["SPY"])["SPY"]
    assert q.last == 726.57 and q.closes[-2] == 716.80
    assert round(q.change_pct, 4) == round(726.57 / 716.80 - 1, 4)      # +1.36%, as the header shows
    flat = df["SPY"]                                                    # single-ticker flat frame
    assert wl.parse_download(flat, ["SPY"])["SPY"].last == 726.57


def _q(sym: str, day: int) -> wl.WatchQuote:
    return wl.WatchQuote(sym, 1.0, 0.0, [1.0], as_of=datetime(2026, 12, day))


def test_lagging_rows_are_the_ones_older_than_the_newest_bar():
    quotes = {"SPY": _q("SPY", 18), "7203.T": _q("7203.T", 17), "AAPL": _q("AAPL", 18),
              "NA": wl.WatchQuote("NA", None, None)}
    assert wl.lagging(quotes) == {"7203.T": datetime(2026, 12, 17).date()}
    assert wl.lagging({"SPY": _q("SPY", 18)}) == {} and wl.lagging({}) == {}


def test_row_markup_shows_as_of_for_lagging_rows():
    from ui.sections.watchlist import _info_html
    entry = {"symbol": "7203.T", "name": "Toyota Motor Corporation", "currency": "JPY"}
    html = _info_html(entry, _q("7203.T", 17), datetime(2026, 12, 17).date())
    assert "as of Dec 17 · Toyota" in html and "2026-12-17" in html
    assert "as of" not in _info_html(entry, _q("7203.T", 17))
    assert "unadjusted" in html                                       # change hover names the basis


def test_plan_reuses_cache_for_subsets_and_fetches_only_new_symbols():
    cache = wl.update_cache(None, ("AAPL", "SPY", "BAD"), {"AAPL": _q("AAPL", 18), "SPY": _q("SPY", 18)}, 100.0, 300)
    have, missing = wl.plan_quotes(cache, ("AAPL", "BAD"), 150.0, 300)       # a row was removed
    assert set(have) == {"AAPL"} and missing == ()                           # BAD was tried: no refetch
    have, missing = wl.plan_quotes(cache, ("AAPL", "SPY", "MSFT"), 150.0, 300)   # a row was added
    assert set(have) == {"AAPL", "SPY"} and missing == ("MSFT",)
    merged = wl.update_cache(cache, missing, {"MSFT": _q("MSFT", 18)}, 150.0, 300)
    assert merged.fetched_at == 100.0 and set(merged.quotes) == {"AAPL", "SPY", "MSFT"}
    assert "MSFT" in merged.symbols and "BAD" in merged.symbols


def test_plan_refetches_everything_when_expired_or_empty():
    cache = wl.update_cache(None, ("AAPL",), {"AAPL": _q("AAPL", 18)}, 100.0, 300)
    assert wl.plan_quotes(cache, ("AAPL", "SPY"), 400.0, 300) == ({}, ("AAPL", "SPY"))
    assert wl.plan_quotes(None, ("AAPL", "AAPL", ""), 0.0, 300) == ({}, ("AAPL",))
    fresh = wl.update_cache(cache, ("AAPL", "SPY"), {"SPY": _q("SPY", 18)}, 400.0, 300)   # expired → replaced
    assert fresh.fetched_at == 400.0 and set(fresh.quotes) == {"SPY"}


def test_download_is_unadjusted(monkeypatch):
    from core import data_watch
    seen = {}
    monkeypatch.setattr(data_watch.yf, "download", lambda *a, **k: seen.update(k) or pd.DataFrame())
    data_watch._yf_download(["AAPL"])
    assert seen["auto_adjust"] is False
