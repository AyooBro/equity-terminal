"""Search-as-you-type bar: type a company name (or ticker), tap a suggestion to load it.

The text box commits after a short typing pause (`live`), and only this fragment reruns while typing; a tap on
a suggestion puts the ticker in the URL (?t=) and reruns the whole app. The loaded ticker always comes from the
URL, so the box itself starts empty.
"""
from __future__ import annotations

import streamlit as st

from core.data import MAX_QUERY_CHARS, search_tickers
from core.models import SearchMatch
from core.normalize import best_match_index, clean_symbol, looks_like_symbol, quote_type_label
from ui import theme
from ui.widgets import esc, html_block

DEFAULT_SYMBOL = "AAPL"
VIEW_KEY = "view"                       # session key of the Tear sheet / Compare switch (app.py)
TEAR_SHEET, COMPARE = "Tear sheet", "Compare"
QUERY_KEY = "query"                     # the text box (watchlist.py clears it when a row is clicked)
_PICK_KEY = "search_pick"               # ticker chosen in a suggestion callback, loaded by the fragment
MAX_SUGGESTIONS = 6
TYPING_PAUSE = "400ms"                  # each pause = one (cached) Yahoo search

_CSS = f"""<style>
.st-key-srch_sugg [data-testid="stVerticalBlock"] {{ gap: 4px; }}
.st-key-srch_sugg button {{ justify-content: flex-start; text-align: left; padding: 6px 10px; }}
.st-key-srch_sugg button > div {{ justify-content: flex-start !important; }}
.st-key-srch_sugg button p {{ font-size: 0.92rem; line-height: 1.3; }}
.st-key-srch_sugg button code {{ color: {theme.AMBER}; background: transparent; font-size: 0.85rem; }}
</style>"""


def current_symbol() -> str:
    """The ticker in the URL (?t=) when it is ticker-shaped, else the default."""
    return clean_symbol(st.query_params.get("t", DEFAULT_SYMBOL)) or DEFAULT_SYMBOL


def suggestions(matches: list[SearchMatch], query: str) -> list[SearchMatch]:
    """Matches to offer, best first: the exact-ticker / most relevant hit leads, then Yahoo's order."""
    best = best_match_index(matches, query)
    ordered = ([matches[best]] + matches[:best] + matches[best + 1:]) if best is not None else list(matches)
    return ordered[:MAX_SUGGESTIONS]


def label(m: SearchMatch) -> str:
    """Button text: the company name first (bold), then the ticker, exchange and kind."""
    name = (m.name or m.symbol).replace("*", "").replace("`", "")
    kind = "" if m.quote_type.upper() == "EQUITY" else f" · {quote_type_label(m.quote_type)}"
    where = f" · {m.exchange}" if m.exchange else ""
    return f"**{name}**  \n`{m.symbol}`{where}{kind}"


def _on_pick(symbol: str) -> None:
    st.session_state[_PICK_KEY] = symbol
    st.session_state[QUERY_KEY] = ""       # empty box again once the pick loads


@st.fragment
def _search_box() -> None:
    pick = st.session_state.pop(_PICK_KEY, None)
    if pick:
        st.query_params["t"] = pick
        st.rerun(scope="app")

    query = (st.text_input("Search a company", key=QUERY_KEY, type="search", live=TYPING_PAUSE,
                           max_chars=MAX_QUERY_CHARS,
                           placeholder="Type a company name, e.g. apple, coca cola, tesla",
                           help="Start typing a company name (or a ticker) and tap a suggestion.",
                           autocomplete="off") or "").strip()
    if not query:
        return
    res = search_tickers(query)
    shown = suggestions(res.value or [], query)
    # "Open XYZ as typed" only when Yahoo has nothing relevant (BTC-USD, GC=F), not for every word ("apple").
    no_hit = best_match_index(res.value or [], query) is None
    typed = clean_symbol(query) if no_hit and looks_like_symbol(query) else None
    with st.container(key="srch_sugg"):
        if typed and not any(m.symbol == typed for m in shown):
            st.button(f"Open `{typed}` as typed", key=f"sg::typed::{typed}", on_click=_on_pick, args=(typed,),
                      width="stretch")
        for m in shown:
            st.button(label(m), key=f"sg::{m.symbol}", on_click=_on_pick, args=(m.symbol,), width="stretch")
    if res.error:
        html_block(f'<div class="faint">Search is not answering right now ({esc(res.error)}). '
                   "Try again in a moment, or type the exact ticker.</div>")
    elif not shown and not typed:
        html_block(f'<div class="faint">No company found for <b>{esc(query)}</b>. Check the spelling, '
                   "or try a shorter name.</div>")


def render() -> str:
    """Draw the search bar; return the ticker to load (from the URL, else the default)."""
    html_block(_CSS)
    _search_box()
    symbol = current_symbol()
    if st.query_params.get("t") != symbol:
        st.query_params["t"] = symbol
    return symbol
