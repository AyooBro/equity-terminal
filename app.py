"""Equity Research Terminal — Streamlit entry point (layout only; logic lives in core/)."""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="Equity Research Terminal", page_icon="📈", layout="wide",
                   initial_sidebar_state="collapsed")

from core.data import get_profile  # noqa: E402  (set_page_config must run first)
from core.fundamentals import load_fundamentals  # noqa: E402
from ui import theme  # noqa: E402
from ui.sections import (analyst, earnings, financials, footer, header, macro, news, price, ratios,  # noqa: E402
                         search, technicals, valuation)
from ui.widgets import esc, html_block, skeleton  # noqa: E402

# (anchor id, nav label) for sections built so far; extend as phases land.
SECTIONS = [("overview", "Overview"), ("price", "Price"), ("ratios", "Ratios"), ("financials", "Financials"),
            ("valuation", "Valuation"), ("technicals", "Technicals"), ("earnings", "Earnings & Owners"),
            ("news", "News"), ("analysts", "Analysts")]


def _nav() -> None:
    links = "".join(f'<a href="#{a}">{esc(label)}</a>' for a, label in SECTIONS)
    with st.container(key="secnav"):
        html_block(f'<div class="secnav">{links}</div>')


def main() -> None:
    """Render the single-page tear-sheet."""
    html_block(theme.APP_CSS)
    macro.render()
    symbol = search.render()
    if not symbol:
        footer.render(None)
        return

    holder = st.empty()
    holder.markdown(skeleton(170), unsafe_allow_html=True)
    with st.spinner(f"Loading {symbol}…"):
        res = get_profile(symbol)
    holder.empty()
    if res.error == "not_found":
        html_block(f'<div class="card">Couldn\'t find <b>{esc(symbol)}</b> on Yahoo Finance. '
                   "Check the ticker (non-US listings need a suffix, e.g. <span class='mono'>7203.T</span>, "
                   "<span class='mono'>SHOP.TO</span>) or search by company name.</div>")
        footer.render(None)
        return
    if not res.ok or res.value is None:
        html_block(f'<div class="card">Yahoo Finance is not responding for <b>{esc(symbol)}</b> '
                   f'({esc(res.error)}). Wait a moment and press Enter again.</div>')
        footer.render(None)
        return

    profile = res.value
    _nav()
    html_block('<div id="overview" class="sec-anchor"></div>')
    header.render(profile)
    price.render(profile)

    fund = None
    if not profile.is_fund:   # funds: sections explain why ratios/statements are hidden
        holder = st.empty()
        holder.markdown(skeleton(420), unsafe_allow_html=True)
        with st.spinner(f"Loading statements, ratios and peers for {symbol}…"):
            fund = load_fundamentals(profile)
        holder.empty()
    ratios.render(profile, fund)
    financials.render(profile, fund)
    valuation.render(profile, fund)
    technicals.render(profile)
    earnings.render(profile)
    news.render(profile)
    analyst.render(profile)
    footer.render(profile.fetched_at)


main()
