"""Ticker / company-name search bar with a dropdown of matches."""
from __future__ import annotations

import streamlit as st

from core.data import search_tickers
from core.normalize import best_match_index, looks_like_symbol, normalize_symbol
from ui.widgets import esc, html_block

DEFAULT_SYMBOL = "AAPL"
VIEW_KEY = "view"                       # session key of the Tear sheet / Compare switch (app.py)
TEAR_SHEET, COMPARE = "Tear sheet", "Compare"


def current_symbol() -> str:
    """The ticker in the URL (?t=), else the default; used when the search bar is not drawn."""
    return normalize_symbol(st.query_params.get("t", DEFAULT_SYMBOL)) or DEFAULT_SYMBOL


def render() -> str | None:
    """Return the symbol to load, or None (with a friendly message) if nothing matches."""
    initial = st.query_params.get("t", DEFAULT_SYMBOL)
    c1, c2 = st.columns([2, 3])
    query = c1.text_input("Ticker or company name", value=initial, key="query",
                          placeholder="AAPL, microsoft, 7203.T, SPY …",
                          help="Type a ticker or company name and press Enter.").strip()
    if not query:
        html_block('<div class="faint">Type a ticker or company name to load a tear-sheet.</div>')
        return None

    res = search_tickers(query)
    matches = res.value or []
    symbol: str | None = None
    if matches:
        labels = {m.symbol: m.label for m in matches}
        # index=None when every hit is fuzzy noise (ZZZQXJ -> ZZZAX): nothing auto-loads, suggestions stay pickable.
        symbol = c2.selectbox("Matches", list(labels), index=best_match_index(matches, query),
                              placeholder="No close match: pick a suggestion",
                              format_func=lambda s: labels.get(s, s), key=f"pick::{query.lower()}")
    if symbol is None and looks_like_symbol(query):
        symbol = normalize_symbol(query)          # no relevant hit: try the symbol as typed (BTC-USD, GC=F, BRK.B)
        if res.error:
            c2.caption(f"Search unavailable ({res.error}); trying {symbol} directly.")
    if symbol is None:
        why = f" (search unavailable: {esc(res.error)})" if res.error else ""
        hint = ", or pick a suggestion on the right" if matches else ""
        html_block(f'<div class="card">No match for <b>{esc(query)}</b>{why}. Try a ticker like '
                   f'<span class="mono">AAPL</span> or a company name like <i>Microsoft</i>{hint}.</div>')
        return None

    if st.query_params.get("t") != symbol:
        st.query_params["t"] = symbol
    return symbol
