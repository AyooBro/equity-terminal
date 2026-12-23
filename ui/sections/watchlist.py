"""Sidebar watchlist: add/remove the loaded ticker, click a row to load it (spec §8).

The list lives in st.session_state["watchlist"], loaded once per session. Storage: with
`[watchlist] github_token` in Streamlit secrets, a secret GitHub gist (core/watch_store.py; survives cloud
restarts, shared by every device); without it, data/watchlist.json. Each change is applied to a fresh read
of the stored list, so edits from another device are not lost. With `[watchlist] passcode` set, the list is
view-only until the passcode is entered (the app link is public). Quotes come from one batched download of
unadjusted daily closes; the session keeps the last batch (core.watchlist.QuoteCache) so removing a row
redraws instantly and adding one downloads only the new symbol.
"""
from __future__ import annotations

import hmac
import time
from datetime import date
from typing import Any, Callable

import streamlit as st

from core import watchlist as wl
from core.watch_store import GistStore
from core.data import PRICE_TTL_S, search_tickers
from core.data_watch import WatchQuote, get_watch_quotes
from core.fmt import fmt_price
from core.models import CompanyProfile
from ui import theme
from ui.sections import search
from ui.widgets import change_span, esc, html_block, sparkline

STATE_KEY = "watchlist"
_SAVE_ERR_KEY = "watchlist_save_error"
_QUOTES_KEY = "watchlist_quotes"         # core.watchlist.QuoteCache of this session's downloads
_STORE_KEY = "watchlist_store"           # this session's GistStore (remembers the gist id)
_LOAD_ERR_KEY = "watchlist_load_error"   # str when the saved list could not be read (editing paused)
_UNLOCKED_KEY = "watchlist_unlocked"
_BAD_KEY = "watchlist_bad_passcode"
_PASS_KEY = "wl_pass"
# Wrong passcodes, app-wide (all visitors): after FAIL_LIMIT in FAIL_WINDOW_S, unlocking pauses for that window.
FAIL_LIMIT = 10
FAIL_WINDOW_S = 15 * 60
_failures: list[float] = []
# Widget keys owned by ui/sections/search.py (text box and the per-query match selectbox).
_SEARCH_QUERY_KEY = "query"
_SEARCH_PICK_PREFIX = "pick::"

_SPARK_TITLE = "1-month daily closes (unadjusted)"
_CHG_TITLE = ("Daily change: last close vs previous close (unadjusted daily closes, the quote header's basis, "
              "so ex-dividend days match it)")
_NAME_MAX = 26

_CSS = f"""<style>
section[data-testid="stSidebar"][aria-expanded="true"] {{ min-width: 300px; max-width: 300px; }}
.wl-h {{ color: {theme.AMBER}; font-weight: 600; letter-spacing: 0.06em; font-size: 0.8rem;
        text-transform: uppercase; margin: 0 0 4px; }}
.st-key-wl_list, .st-key-wl_list [data-testid="stVerticalBlock"] {{ gap: 2px; }}
.st-key-wl_list [data-testid="stHorizontalBlock"] {{ gap: 4px; align-items: center; overflow: visible; }}
.st-key-wl_list [data-testid="stColumn"] {{ min-width: 0 !important; }}
.st-key-wl_list [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.st-key-wl_list button {{ min-height: 0; padding: 1px 4px; line-height: 1.2; }}
.st-key-wl_list button p {{ font-family: {theme.FONT_MONO}; font-size: 0.8rem; }}
.st-key-wl_list [class*="st-key-wl_rm_"] button p {{ color: {theme.FAINT}; font-size: 0.75rem; }}
.st-key-wl_list [class*="st-key-wl_row_"] {{ border-bottom: 1px solid {theme.BORDER}; padding: 2px 0; }}
.wl-info {{ display: grid; grid-template-columns: 1fr auto; column-gap: 6px; align-items: center;
           font-size: 0.78rem; line-height: 1.25; }}
.wl-px {{ font-family: {theme.FONT_MONO}; color: {theme.TEXT}; white-space: nowrap; }}
.wl-chg {{ font-family: {theme.FONT_MONO}; text-align: right; white-space: nowrap; }}
.wl-name {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 0.72rem; }}
.wl-info .spark {{ display: block; justify-self: end; }}
.wl-note {{ font-size: 0.72rem; margin-top: 4px; }}
</style>"""


# ---------------------------------------------------------------- storage + lock
def _settings() -> dict[str, Any]:
    """The [watchlist] secrets table ({} when there is no secrets file or no such table)."""
    try:
        return dict(st.secrets.get("watchlist", {}))
    except Exception:          # no secrets.toml at all (local runs)
        return {}


def _store() -> GistStore | None:
    token = _settings().get("github_token")
    if not token:
        return None
    if _STORE_KEY not in st.session_state:
        st.session_state[_STORE_KEY] = GistStore(str(token))
    return st.session_state[_STORE_KEY]


def _passcode() -> str | None:
    code = _settings().get("passcode")
    return str(code) if code else None


def _can_edit() -> bool:
    """Editing needs a readable list (never overwrite one we could not read) and, if set, the passcode."""
    if st.session_state.get(_LOAD_ERR_KEY):
        return False
    return _passcode() is None or bool(st.session_state.get(_UNLOCKED_KEY))


def _locked_out(now: float) -> bool:
    _failures[:] = [t for t in _failures if now - t < FAIL_WINDOW_S]
    return len(_failures) >= FAIL_LIMIT


# ---------------------------------------------------------------- state + callbacks
def _entries() -> list[wl.Entry]:
    """In-memory copy of the watchlist, read from storage once per session."""
    if STATE_KEY not in st.session_state:
        store = _store()
        got = store.load() if store else wl.load()
        st.session_state[_LOAD_ERR_KEY] = (store.last_error or "unknown error") if got is None and store else None
        st.session_state[STATE_KEY] = got or []
    return st.session_state[STATE_KEY]


def _commit(change: Callable[[list[wl.Entry]], list[wl.Entry]]) -> None:
    """Apply `change` to the freshest stored list and save it."""
    if not _can_edit():
        return
    store = _store()
    if store is None:
        new = change(_entries())
        ok = wl.save(new)
    else:
        fresh = store.load()
        if fresh is None:
            st.session_state[_SAVE_ERR_KEY] = store.last_error or True
            return
        new = change(fresh)
        ok = store.save(new)
    st.session_state[STATE_KEY] = new
    st.session_state[_SAVE_ERR_KEY] = None if ok else ((store.last_error if store else None) or True)


def _on_add(symbol: str, name: str, currency: str | None) -> None:
    _commit(lambda es: wl.add(es, symbol, name, currency))


def _on_remove(symbol: str) -> None:
    _commit(lambda es: wl.remove(es, symbol))


def _on_unlock() -> None:
    now = time.time()
    code = str(st.session_state.get(_PASS_KEY) or "")
    if _locked_out(now):
        return
    expected = _passcode() or ""
    if expected and hmac.compare_digest(code.encode("utf-8"), expected.encode("utf-8")):
        st.session_state[_UNLOCKED_KEY] = True
        st.session_state[_BAD_KEY] = False
    else:
        _failures.append(now)
        st.session_state[_BAD_KEY] = True
        time.sleep(1)          # slows guessing


def _on_lock() -> None:
    st.session_state[_UNLOCKED_KEY] = False


def _on_load(symbol: str) -> None:
    """Point the search bar at `symbol` so the next rerun loads it (search.py reads these keys)."""
    st.query_params["t"] = symbol
    st.session_state[search.VIEW_KEY] = search.TEAR_SHEET   # a click in compare mode opens the tear sheet
    st.session_state[_SEARCH_QUERY_KEY] = symbol
    pick_key = f"{_SEARCH_PICK_PREFIX}{symbol.lower()}"
    if pick_key in st.session_state:   # an older choice for this query would win over the symbol: reset it
        matches = search_tickers(symbol).value or []
        if any(m.symbol == symbol for m in matches):
            st.session_state[pick_key] = symbol
        else:
            del st.session_state[pick_key]


# ---------------------------------------------------------------- rendering
def _short(name: str) -> str:
    return name if len(name) <= _NAME_MAX else name[: _NAME_MAX - 1].rstrip() + "…"


def _quotes(symbols: tuple[str, ...]) -> tuple[dict[str, WatchQuote], str | None]:
    """Quotes for `symbols`: reused from this session's last download when possible (removing a row needs no
    new download), otherwise only the symbols not fetched yet are downloaded. Returns (quotes, error)."""
    cache = st.session_state.get(_QUOTES_KEY)
    now = time.time()
    have, missing = wl.plan_quotes(cache, symbols, now, PRICE_TTL_S)
    if not missing:
        return have, None
    with st.spinner("Loading watchlist prices…"):
        res = get_watch_quotes(missing)
    if not res.ok:                       # not cached in the session: the next rerun retries
        return {**have, **(res.value or {})}, res.error
    cache = wl.update_cache(cache, missing, res.value or {}, now, PRICE_TTL_S)
    st.session_state[_QUOTES_KEY] = cache
    return {s: cache.quotes[s] for s in symbols if s in cache.quotes}, None


def _info_html(entry: wl.Entry, q: WatchQuote | None, lag: date | None = None) -> str:
    """Price + daily change on top, faint name + sparkline below; `lag` = this row's older last-bar date."""
    name = entry.get("name") or entry["symbol"]
    if q is None:
        px, chg, spark = "N/A", '<span class="faint">N/A</span>', sparkline([], 60, 20, title=_SPARK_TITLE)
    else:
        px = fmt_price(q.last, entry.get("currency"))
        chg = (change_span(None, q.change_pct) if q.change_pct is not None
               else '<span class="faint">N/A</span>')
        spark = sparkline(q.closes, 60, 20, color=theme.BLUE, title=_SPARK_TITLE)
    label, tip = _short(name), name
    if lag is not None:
        label = f"as of {lag:%b %d} · {label}"
        tip = f"{name}. Last daily bar {lag:%Y-%m-%d}: older than the other rows (no newer close from Yahoo yet)"
    return (f'<div class="wl-info"><span class="wl-px">{esc(px)}</span>'
            f'<span class="wl-chg" title="{esc(_CHG_TITLE)}">{chg}</span>'
            f'<span class="wl-name faint" title="{esc(tip)}">{esc(label)}</span>{spark}</div>')


def _add_button(entries: list[wl.Entry], current: CompanyProfile | None) -> None:
    """'☆ Add SYM' for the loaded ticker, or '★ In watchlist' (click to remove). Hidden while view-only."""
    if current is None or not _can_edit():
        return
    sym = current.symbol
    if wl.contains(entries, sym):
        st.button(f"★ In watchlist · remove {sym}", key="wl_toggle", width="stretch",
                  help=f"Remove {sym} from the watchlist", on_click=_on_remove, args=(sym,))
        return
    full = len(entries) >= wl.MAX_ITEMS
    st.button(f"☆ Add {sym}", key="wl_toggle", width="stretch", disabled=full,
              help=f"Watchlist is full ({wl.MAX_ITEMS} max)" if full else f"Save {sym} to the sidebar watchlist",
              on_click=_on_add, args=(sym, current.name or sym, current.currency))


def _rows(entries: list[wl.Entry], quotes: dict[str, WatchQuote], current_sym: str | None, editable: bool) -> None:
    lags = wl.lagging(quotes)
    with st.container(key="wl_list"):
        for i, entry in enumerate(entries):
            sym = entry["symbol"]
            with st.container(key=f"wl_row_{i}"):
                widths = [1.3, 2.5, 0.3] if editable else [1.3, 2.8]
                cols = st.columns(widths, gap="xxsmall", vertical_alignment="center", wrap=False)
                c1, c2 = cols[0], cols[1]
                active = sym == current_sym
                c1.button(f"{'› ' if active else ''}{sym}", key=f"wl_go::{sym}", type="tertiary",
                          help=f"Load {sym} into the terminal", on_click=_on_load, args=(sym,), disabled=active)
                with c2:
                    html_block(_info_html(entry, quotes.get(sym), lags.get(sym)))
                if editable:
                    cols[2].button("✕", key=f"wl_rm_{i}", type="tertiary", help=f"Remove {sym}",
                                   on_click=_on_remove, args=(sym,))


def _lock_ui() -> None:
    """Owner unlock (only when a passcode is configured)."""
    if _passcode() is None or st.session_state.get(_LOAD_ERR_KEY):
        return
    if st.session_state.get(_UNLOCKED_KEY):
        st.button("🔓 Editing unlocked · lock", key="wl_lock", type="tertiary", on_click=_on_lock)
        return
    with st.expander("🔒 Owner: unlock editing"):
        if _locked_out(time.time()):
            html_block('<div class="faint wl-note">Too many wrong passcodes. Try again in 15 minutes.</div>')
            return
        with st.form("wl_unlock", clear_on_submit=True, border=False):
            st.text_input("Passcode", type="password", key=_PASS_KEY, autocomplete="current-password")
            st.form_submit_button("Unlock", on_click=_on_unlock)
        if st.session_state.get(_BAD_KEY):
            html_block('<div class="faint wl-note">Wrong passcode.</div>')


def render_sidebar(current: CompanyProfile | None) -> None:
    """Draw the watchlist inside the sidebar. `current` is the loaded profile (None if nothing loaded)."""
    with st.sidebar:
        html_block(_CSS)
        html_block('<div class="wl-h">Watchlist</div>')
        entries = _entries()
        editable = _can_edit()
        _add_button(entries, current)
        load_err = st.session_state.get(_LOAD_ERR_KEY)
        if load_err:
            html_block(f'<div class="faint wl-note">Could not load the saved watchlist ({esc(load_err)}). Editing is '
                       'paused so nothing gets overwritten; reload the page to try again.</div>')
        save_err = st.session_state.get(_SAVE_ERR_KEY)
        if save_err:
            why = f" ({save_err})" if isinstance(save_err, str) else ""
            html_block(f'<div class="faint wl-note">Could not save the watchlist{esc(why)}; the last change lasts '
                       'this session only.</div>')
        if not entries:
            hint = "Load a ticker and click ☆ Add to track it here." if editable else "Nothing saved yet."
            html_block(f'<div class="faint wl-note">Empty. {hint}</div>')
            _lock_ui()
            return
        quotes, err = _quotes(tuple(e["symbol"] for e in entries))
        _rows(entries, quotes, current.symbol if current else None, editable)
        if err:
            html_block(f'<div class="faint wl-note">Prices unavailable ({esc(err)}); showing N/A.</div>')
        stamps = [q.as_of for q in quotes.values() if q.as_of is not None]
        if stamps:
            older = " (rows marked 'as of' are older)" if wl.lagging(quotes) else ""
            html_block(f'<div class="faint wl-note">Unadjusted daily closes, latest {max(stamps):%Y-%m-%d}{older} · '
                       f'{len(entries)}/{wl.MAX_ITEMS} saved</div>')
        _lock_ui()
