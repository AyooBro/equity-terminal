"""Regression tests of the safety review: public-link input, the owner lock, watchlist storage."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from core import data, data_fin, prefetch
from core import watchlist as wl
from core.normalize import clean_symbol, looks_like_symbol
from core.watch_store import FILENAME, GistStore
from ui import owner
from ui.sections import watchlist
from ui.widgets import esc


class _Boom(Exception):
    pass


def _raise(*_a):
    raise _Boom


# ---------------------------------------------------------------- symbols and markup
@pytest.mark.parametrize("raw,exp", [
    ("aapl", "AAPL"), (" brk.b ", "BRK-B"), ("^gspc", "^GSPC"), ("GC=F", "GC=F"), ("m&m.ns", "M&M.NS"),
    ("7203.T", "7203.T"), ("<img src=x>", ""), ("AAPL\n\n# HI", ""), ("A" * 21, ""), ("../../etc", ""),
    ("[a](http://x)", ""), ("", ""), (None, ""), ("AAPL?x=1", ""),
])
def test_clean_symbol(raw, exp):
    assert clean_symbol(raw) == exp


def test_newline_never_passes_as_a_ticker():
    assert clean_symbol("AAPL\n") == "AAPL"            # stripped, not smuggled through
    assert not looks_like_symbol("AA\nPL")


def test_esc_removes_line_breaks_and_markup():
    out = esc("a\n\n# big <b>\r\n x\u2028y")
    assert not any(c in out for c in "\r\n\u2028<") and "&lt;b&gt;" in out


def test_bad_symbol_never_reaches_yahoo(monkeypatch):
    monkeypatch.setattr(data, "_info_cached", _raise)
    monkeypatch.setattr(data_fin, "_info_cached", _raise)
    assert data.get_profile("<b>x</b>").error == "not_found"
    assert data.get_info("a/b/c").value == {}
    assert data_fin.get_peer_snapshot("<b>").value is None


# ---------------------------------------------------------------- owner lock
@pytest.fixture
def lock(monkeypatch):
    """Owner module with fake secrets, session state and clock delays; returns (state, box)."""
    state: dict = {}
    box: dict = {"secrets": {}, "slept": []}
    monkeypatch.setattr(owner.st, "session_state", state)
    monkeypatch.setattr(owner, "_all_secrets", lambda: box["secrets"])
    monkeypatch.setattr(owner, "time", SimpleNamespace(time=time.time, sleep=box["slept"].append))
    monkeypatch.setattr(owner, "_failures", [])
    return state, box


@pytest.mark.parametrize("secrets,expected", [
    ({}, True),                                                          # plain local install
    ({"ANTHROPIC_API_KEY": "", "watchlist": {"github_token": "", "passcode": ""}}, True),   # untouched example
    ({"watchlist": {"github_token": "t"}}, False),
    ({"watchlist": {"github_token": "t", "passcode": "   "}}, False),
    ({"ANTHROPIC_API_KEY": "k"}, False),
    ({"watchlist": "oops"}, False),
    ({"watchlist": {"passcode": ["x"]}}, False),
    (None, False),                                                       # unreadable secrets file
])
def test_missing_passcode_fails_closed(lock, secrets, expected):
    lock[1]["secrets"] = secrets
    assert owner.is_owner() is expected


def _try(state, code):
    state[owner._PASS_KEY] = code
    owner.on_unlock()


def test_unlock_and_session_limit(lock):
    state, box = lock
    box["secrets"] = {"watchlist": {"passcode": " 12345 "}}
    assert not owner.is_owner()
    for _ in range(owner.SESSION_LIMIT):
        _try(state, "nope")
    assert owner.locked_out(time.time())
    _try(state, "12345")
    assert not owner.is_owner()                                          # this session is paused
    state.clear()
    _try(state, "12345")
    assert owner.is_owner()


def test_strangers_cannot_lock_the_owner_out(lock):
    state, box = lock
    box["secrets"] = {"watchlist": {"passcode": "a long passcode"}}
    owner._failures.extend([time.time()] * 500)
    _try(state, "a long passcode")
    assert owner.is_owner() and box["slept"] == [owner.BUSY_DELAY_S]     # slower, never blocked


def test_short_passcode_cannot_be_guessed_from_many_sessions(lock):
    state, box = lock
    box["secrets"] = {"watchlist": {"passcode": "1234"}}
    for _ in range(owner.BUSY_LIMIT):
        state.clear()                                                    # a fresh session per guess
        _try(state, "0000")
    state.clear()
    _try(state, "1234")
    assert not owner.is_owner()


# ---------------------------------------------------------------- watchlist storage
class _MemStore:
    """A stored list with a slow read-change-save, like the gist."""

    last_error = None

    def __init__(self):
        self.entries: list = []

    def load(self):
        got = list(self.entries)
        time.sleep(0.02)
        return got

    def save(self, entries):
        self.entries = entries
        return True


def test_simultaneous_edits_are_all_kept(monkeypatch):
    store = _MemStore()
    monkeypatch.setattr(watchlist, "_store", lambda: store)
    monkeypatch.setattr(watchlist, "_can_edit", lambda: True)
    monkeypatch.setattr(watchlist.st, "session_state", {})
    ts = [threading.Thread(target=watchlist._on_add, args=(s, s, "USD")) for s in ("AAPL", "MSFT", "NVDA", "KO")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert {e["symbol"] for e in store.entries} == {"AAPL", "MSFT", "NVDA", "KO"}


def test_unreadable_local_file_is_never_overwritten(monkeypatch, tmp_path):
    f = tmp_path / "w.json"
    f.write_text('[{"symbol": "AAPL"},', encoding="utf-8")               # a typo made by hand
    monkeypatch.setattr(wl, "DEFAULT_PATH", f)
    monkeypatch.setattr(watchlist, "_store", lambda: None)
    monkeypatch.setattr(watchlist, "_can_edit", lambda: True)
    monkeypatch.setattr(watchlist.st, "session_state", {})
    watchlist._on_add("MSFT", "Microsoft", "USD")
    assert "AAPL" in f.read_text(encoding="utf-8") and watchlist.st.session_state[watchlist._SAVE_ERR_KEY]
    f.unlink()
    watchlist._on_add("MSFT", "Microsoft", "USD")                        # a missing file is simply a new list
    assert [e["symbol"] for e in wl.load()] == ["MSFT"]


@pytest.mark.parametrize("content", ["{broken", '"text"', "", '{"other": 1}'])
def test_damaged_gist_is_an_error_not_an_empty_list(monkeypatch, content):
    store = GistStore("tok")
    monkeypatch.setattr(store, "_find", lambda: {"id": "g", "files": {FILENAME: {"content": content}}})
    assert store.load() is None and "damaged" in store.last_error
    assert wl.parse_strict("[]") == []


def test_token_is_not_sent_on_after_a_redirect():
    seen = []

    def opener(req, timeout=None):
        seen.append(req)
        raise OSError("stop")
    GistStore("tok", opener=opener).load()
    assert "Authorization" not in seen[0].headers and seen[0].get_header("Authorization") == "Bearer tok"


# ---------------------------------------------------------------- queue
def test_prefetch_queue_is_bounded(monkeypatch):
    held = []
    monkeypatch.setattr(prefetch, "_POOL", SimpleNamespace(submit=lambda *a: held.append(a)))
    monkeypatch.setattr(prefetch, "_slots", threading.BoundedSemaphore(3))
    prefetch._submit([(len, ("x",))] * 50)
    assert len(held) == 3
    prefetch._run(len, "x")                                              # a finished job frees its place
    prefetch._submit([(len, ("x",))] * 5)
    assert len(held) == 4
