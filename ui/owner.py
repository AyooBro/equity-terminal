"""Who may change things: the owner's passcode, the settings it lives in, and the unlock box in the sidebar.

The app link is public, so visitors are view-only by default. The owner is whoever typed `[watchlist] passcode`
(Streamlit secrets) in this session. Without a passcode only a plain local install counts as the owner's own: as
soon as any secret is configured (or the secrets file is unreadable) a missing passcode means nobody can edit.
"""
from __future__ import annotations

import hmac
import threading
import time
from pathlib import Path
from typing import Any

import streamlit as st

from ui.widgets import html_block

UNLOCKED_KEY = "watchlist_unlocked"
_BAD_KEY = "watchlist_bad_passcode"
_TRIES_KEY = "watchlist_tries"           # times of this session's wrong passcodes
_PASS_KEY = "wl_pass"
SESSION_LIMIT = 5                        # wrong tries per visitor session before a pause of WINDOW_S
WINDOW_S = 15 * 60
# Wrong tries app-wide in WINDOW_S. From then on every try waits BUSY_DELAY_S, and a SHORT passcode (guessable by
# many parallel sessions) pauses for everyone. A long one is never paused, or strangers could lock the owner out.
BUSY_LIMIT = 10
LONG_ENOUGH = 12
DELAY_S, BUSY_DELAY_S = 1.0, 3.0
_failures: list[float] = []
_failures_lock = threading.Lock()


def _all_secrets() -> dict[str, Any] | None:
    """Every secret; {} when no secrets file exists; None when one exists but cannot be read."""
    try:
        return st.secrets.to_dict()
    except Exception:  # noqa: BLE001 - missing file and broken file raise the same error
        try:
            exists = any(Path(p).exists() for p in st.config.get_option("secrets.files"))
        except Exception:  # noqa: BLE001
            exists = True
        return None if exists else {}


def settings() -> dict[str, Any]:
    """The [watchlist] secrets table ({} when absent or malformed)."""
    table = (_all_secrets() or {}).get("watchlist")
    return dict(table) if isinstance(table, dict) else {}


def _filled(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_filled(v) for v in value.values())
    return bool(str(value).strip()) if value is not None else False


def passcode() -> str | None:
    """The configured passcode without surrounding spaces; None when it is missing or blank."""
    code = settings().get("passcode")
    return (str(code).strip() or None) if code is not None and not isinstance(code, (dict, list, bool)) else None


def needs_passcode() -> bool:
    """True when the app is set up with secrets but no usable passcode: view-only for everyone."""
    secrets = _all_secrets()
    return passcode() is None and (secrets is None or _filled(secrets))


def is_owner() -> bool:
    """True for a visitor who entered the passcode, and on a local install without any secrets."""
    if passcode() is None:
        return not needs_passcode()
    return bool(st.session_state.get(UNLOCKED_KEY))


def _recent(times: list[float], now: float) -> list[float]:
    return [t for t in times if now - t < WINDOW_S]


def _busy(now: float) -> bool:
    with _failures_lock:
        _failures[:] = _recent(_failures, now)
        return len(_failures) >= BUSY_LIMIT


def _take_slot(now: float, short: bool) -> bool | None:
    """Count this try before it is checked, so parallel tries cannot slip past the limit together.
    None = refused (short passcode, limit reached); else whether the app is busy with wrong tries."""
    with _failures_lock:
        _failures[:] = _recent(_failures, now)[-1000:]
        busy = len(_failures) >= BUSY_LIMIT
        if busy and short:
            return None
        _failures.append(now)
        return busy


def locked_out(now: float) -> bool:
    """This session used up its tries, or the passcode is short and somebody is guessing it."""
    if len(passcode() or "") < LONG_ENOUGH and _busy(now):
        return True
    return len(_recent(st.session_state.get(_TRIES_KEY, []), now)) >= SESSION_LIMIT


def on_unlock() -> None:
    """Form callback: check the typed passcode (constant-time compare, with a delay before every answer)."""
    now = time.time()
    typed = str(st.session_state.get(_PASS_KEY) or "").strip()
    expected = passcode()
    if locked_out(now) or expected is None or not typed:
        return
    busy = _take_slot(now, len(expected) < LONG_ENOUGH)
    if busy is None:
        return
    time.sleep(BUSY_DELAY_S if busy else DELAY_S)
    if hmac.compare_digest(typed.encode("utf-8"), expected.encode("utf-8")):
        st.session_state[UNLOCKED_KEY] = True
        st.session_state[_BAD_KEY] = False
        st.session_state[_TRIES_KEY] = []
        with _failures_lock:
            if now in _failures:           # a correct code is not a failure
                _failures.remove(now)
        return
    st.session_state[_TRIES_KEY] = _recent(st.session_state.get(_TRIES_KEY, []), now) + [now]
    st.session_state[_BAD_KEY] = True


def _on_lock() -> None:
    st.session_state[UNLOCKED_KEY] = False


def lock_ui() -> None:
    """The unlock box (or the lock button), or how to set a passcode when one is missing."""
    if passcode() is None:
        if needs_passcode():
            html_block('<div class="faint wl-note">View only: no passcode is set. Owner: add <b>passcode</b> under '
                       '[watchlist] in the app\'s Secrets to allow editing.</div>')
        return
    if st.session_state.get(UNLOCKED_KEY):
        st.button("🔓 Editing unlocked · lock", key="wl_lock", type="tertiary", on_click=_on_lock)
        return
    with st.expander("🔒 Owner: unlock editing"):
        if locked_out(time.time()):
            html_block('<div class="faint wl-note">Too many wrong passcodes. Try again in 15 minutes.</div>')
            return
        with st.form("wl_unlock", clear_on_submit=True, border=False):
            st.text_input("Passcode", type="password", key=_PASS_KEY, autocomplete="current-password", max_chars=200)
            st.form_submit_button("Unlock", on_click=on_unlock)
        if st.session_state.get(_BAD_KEY):
            html_block('<div class="faint wl-note">Wrong passcode.</div>')
