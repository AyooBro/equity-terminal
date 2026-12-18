"""Watchlist persistence, list edits and yf.download parsing (offline, hand-built frames)."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from core import watchlist as wl

# ---------------------------------------------------------------- persistence


def test_load_missing_file_returns_empty(tmp_path):
    assert wl.load(tmp_path / "nope.json") == []


def test_save_load_roundtrip_creates_dir(tmp_path):
    path = tmp_path / "sub" / "watchlist.json"
    entries = wl.add([], "aapl", "Apple Inc.", "USD")
    entries = wl.add(entries, "7203.T", "Toyota Motor", "JPY")
    assert wl.save(entries, path) is True
    assert wl.load(path) == entries
    assert not (path.parent / "watchlist.json.tmp").exists()


@pytest.mark.parametrize("text", ["{not json", "", "\x00\x01"])
def test_load_corrupt_json(tmp_path, text):
    p = tmp_path / "w.json"
    p.write_text(text, encoding="utf-8")
    assert wl.load(p) == []


@pytest.mark.parametrize("payload", [42, "AAPL", {"foo": 1}, None, {"items": "x"}])
def test_load_wrong_shape(tmp_path, payload):
    p = tmp_path / "w.json"
    p.write_text(json.dumps(payload), encoding="utf-8")
    assert wl.load(p) == []


def test_load_drops_malformed_and_dedupes(tmp_path):
    p = tmp_path / "w.json"
    raw = [{"symbol": "AAPL", "name": "Apple", "currency": "USD"}, "MSFT", {"name": "no symbol"},
           {"symbol": 7}, {"symbol": "aapl", "name": "dupe"}, {"symbol": "brk.b"}, {"symbol": "  "}]
    p.write_text(json.dumps(raw), encoding="utf-8")
    out = wl.load(p)
    assert [e["symbol"] for e in out] == ["AAPL", "BRK-B"]
    assert out[0]["name"] == "Apple"
    assert out[1] == {"symbol": "BRK-B", "name": "BRK-B", "currency": None}


def test_load_accepts_items_wrapper(tmp_path):
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"items": [{"symbol": "SPY"}]}), encoding="utf-8")
    assert [e["symbol"] for e in wl.load(p)] == ["SPY"]


# ---------------------------------------------------------------- list edits


def test_add_normalizes_and_dedupes():
    e = wl.add([], " brk.b ", "Berkshire Hathaway", "USD")
    assert e == [{"symbol": "BRK-B", "name": "Berkshire Hathaway", "currency": "USD"}]
    assert wl.add(e, "BRK-B", "again", "USD") == e
    assert wl.contains(e, "brk.b") and not wl.contains(e, "AAPL")
    assert wl.add(e, "", "blank") == e


def test_add_returns_new_list():
    base: list = []
    out = wl.add(base, "MSFT", "Microsoft", "USD")
    assert base == [] and len(out) == 1


def test_add_caps_at_max_items():
    entries: list = []
    for i in range(wl.MAX_ITEMS + 5):
        entries = wl.add(entries, f"T{i}", f"Name {i}", "USD")
    assert len(entries) == wl.MAX_ITEMS
    assert entries[-1]["symbol"] == f"T{wl.MAX_ITEMS - 1}"   # newest appended until full


def test_remove():
    e = wl.add(wl.add([], "AAPL"), "MSFT")
    assert [x["symbol"] for x in wl.remove(e, "aapl")] == ["MSFT"]
    assert wl.remove(e, "ZZZ") == e
    assert len(e) == 2   # original untouched


# ---------------------------------------------------------------- parse_download

_DATES = pd.date_range("2026-12-01", periods=4, freq="B")
_FIELDS = ["Open", "High", "Low", "Close", "Volume"]


def _block(closes: list[float]) -> dict[str, list[float]]:
    return {"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": [1.0] * len(closes)}


def _multi(data: dict[str, list[float]], ticker_first: bool = True) -> pd.DataFrame:
    cols, values = [], []
    for sym, closes in data.items():
        for f, v in _block(closes).items():
            cols.append((sym, f) if ticker_first else (f, sym))
            values.append(v)
    names = ["Ticker", "Price"] if ticker_first else ["Price", "Ticker"]
    return pd.DataFrame(np.array(values).T, index=_DATES, columns=pd.MultiIndex.from_tuples(cols, names=names))


def test_parse_multi_ticker_with_all_nan():
    df = _multi({"AAPL": [100, 101, 102, 104.04], "BAD": [np.nan] * 4, "MSFT": [50, np.nan, 51, 50]})
    out = wl.parse_download(df, ["AAPL", "BAD", "MSFT"])
    assert set(out) == {"AAPL", "MSFT"}
    a = out["AAPL"]
    assert a.last == pytest.approx(104.04)
    assert a.change_pct == pytest.approx(104.04 / 102 - 1)
    assert a.closes == [100, 101, 102, 104.04]
    assert a.as_of.date().isoformat() == _DATES[-1].date().isoformat()
    m = out["MSFT"]
    assert m.closes == [50, 51, 50]                      # NaN gap dropped
    assert m.change_pct == pytest.approx(50 / 51 - 1)


def test_parse_price_first_column_order():
    df = _multi({"AAPL": [10, 11, 12, 12], "SPY": [1, 2, 3, 6]}, ticker_first=False)
    out = wl.parse_download(df, ["AAPL", "SPY"])
    assert out["SPY"].change_pct == pytest.approx(1.0)
    assert out["AAPL"].change_pct == pytest.approx(0.0)


def test_parse_single_ticker_multiindex_and_flat():
    df = _multi({"AAPL": [1, 2, 3, 4]})
    assert wl.parse_download(df, ["AAPL"])["AAPL"].last == 4
    flat = pd.DataFrame(_block([1, 2, 3, 5]), index=_DATES)
    q = wl.parse_download(flat, ["AAPL"])["AAPL"]
    assert q.last == 5 and q.change_pct == pytest.approx(5 / 3 - 1)
    assert wl.parse_download(flat, ["AAPL", "MSFT"]) == {}   # flat frame is ambiguous for >1 symbol


def test_parse_one_row_ticker_has_no_change():
    df = _multi({"NEW": [np.nan, np.nan, np.nan, 20.0], "OLD": [1, 1, 1, 1]})
    q = wl.parse_download(df, ["NEW", "OLD"])["NEW"]
    assert q.last == 20.0 and q.change_pct is None and q.closes == [20.0]


def test_parse_case_insensitive_symbols_and_empty():
    df = _multi({"BP.L": [400, 410, 420, 430]})
    assert wl.parse_download(df, ["bp.l"])["bp.l"].last == 430
    assert wl.parse_download(pd.DataFrame(), ["AAPL"]) == {}
    assert wl.parse_download(None, ["AAPL"]) == {}
    assert wl.parse_download(df, []) == {}


def test_parse_keeps_last_month_of_points():
    dates = pd.date_range("2026-10-01", periods=40, freq="B")
    cols = pd.MultiIndex.from_tuples([("AAPL", f) for f in _FIELDS])
    vals = np.repeat(np.arange(40, dtype=float)[:, None], 5, axis=1)
    out = wl.parse_download(pd.DataFrame(vals, index=dates, columns=cols), ["AAPL"])
    assert len(out["AAPL"].closes) == wl.SPARK_POINTS and out["AAPL"].closes[-1] == 39


def test_default_path_resolved_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setattr(wl, "DEFAULT_PATH", tmp_path / "d" / "w.json")
    assert wl.save(wl.add([], "SPY", "SPDR S&P 500", "USD"))
    assert [e["symbol"] for e in wl.load()] == ["SPY"]


# ---------------------------------------------------------------- review edge cases


def test_load_drops_non_ticker_symbols_and_truncates(tmp_path):
    p = tmp_path / "w.json"
    raw = [{"symbol": "**BOLD**"}, {"symbol": "<script>"}, {"symbol": "^GSPC"}, {"symbol": "eurusd=x"}]
    raw += [{"symbol": f"T{i}"} for i in range(wl.MAX_ITEMS + 3)]
    p.write_text(json.dumps(raw), encoding="utf-8")
    out = wl.load(p)
    assert [e["symbol"] for e in out[:2]] == ["^GSPC", "EURUSD=X"]
    assert len(out) == wl.MAX_ITEMS
    assert wl.add([], "not a ticker!") == []


def test_save_failure_returns_false(tmp_path):
    target = tmp_path / "is_a_dir"
    target.mkdir()
    assert wl.save([{"symbol": "AAPL", "name": "Apple", "currency": "USD"}], target) is False
    assert not (tmp_path / "is_a_dir.tmp").exists()


def test_parse_drops_inf_and_zero_previous_close():
    df = _multi({"X": [1.0, np.inf, 0.0, 5.0], "Y": [2.0, 2.0, -np.inf, 3.0]})
    out = wl.parse_download(df, ["X", "Y"])
    assert out["X"].closes == [1.0, 0.0, 5.0] and out["X"].change_pct is None   # prev close 0 -> no %
    assert out["Y"].closes == [2.0, 2.0, 3.0] and out["Y"].change_pct == pytest.approx(0.5)


def test_parse_negative_change_is_fraction():
    out = wl.parse_download(_multi({"AAPL": [100, 100, 100, 97.5]}), ["AAPL"])
    assert out["AAPL"].change_pct == pytest.approx(-0.025)


# ---------------------------------------------------------------- fetch wrapper (offline, patched download)


@pytest.fixture
def dw(monkeypatch):
    from core import data_watch, fetch
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    data_watch._quotes_cached.clear()
    yield data_watch
    data_watch._quotes_cached.clear()


def test_get_watch_quotes_normalizes_and_sorts(dw, monkeypatch):
    seen: list = []

    def fake(symbols):
        seen.append(list(symbols))
        return _multi({"AAPL": [1, 2, 3, 4], "BRK-B": [10, 10, 10, 11], "BAD": [np.nan] * 4})

    monkeypatch.setattr(dw, "_yf_download", fake)
    res = dw.get_watch_quotes(("brk.b", "aapl", "BAD", "", "AAPL"))
    assert res.ok and set(res.value) == {"AAPL", "BRK-B"}
    assert seen == [["AAPL", "BAD", "BRK-B"]]
    assert dw.get_watch_quotes(("BAD", "AAPL", "BRK-B")).ok and len(seen) == 1   # same cache key, order-free
    assert dw.get_watch_quotes(()).value == {} and len(seen) == 1


def test_get_watch_quotes_failures_never_raise(dw, monkeypatch):
    def boom(symbols):
        raise ConnectionError("offline")

    monkeypatch.setattr(dw, "_yf_download", boom)
    res = dw.get_watch_quotes(("AAPL",))
    assert res.value == {} and "offline" in res.error
    monkeypatch.setattr(dw, "_yf_download", lambda symbols: _multi({"AAPL": [np.nan] * 4}))
    res = dw.get_watch_quotes(("AAPL",))
    assert res.value == {} and res.error                      # all-NaN = nothing parsed: not cached


# ---------------------------------------------------------------- sidebar row markup (colors / formats)


def test_row_markup_colors_and_formats():
    from ui import theme
    from ui.sections.watchlist import _info_html

    entry = {"symbol": "BP.L", "name": "BP p.l.c. & a very long company name", "currency": "GBp"}
    up = _info_html(entry, wl.WatchQuote("BP.L", 545.9, 0.0156, [530.0, 540.0, 545.9]))
    assert "p 545.90" in up and "+1.56%" in up and theme.UP_ARROW in up and theme.GREEN in up
    assert theme.BLUE in up and "1-month daily closes" in up and "&amp;" in up and "…" in up
    down = _info_html(entry, wl.WatchQuote("BP.L", 500.0, -0.02, [510.0, 500.0]))
    assert theme.DOWN_ARROW in down and theme.RED in down and theme.GREEN not in down
    missing = _info_html(entry, None)
    assert missing.count("N/A") == 2 and theme.GREEN not in missing and theme.RED not in missing
