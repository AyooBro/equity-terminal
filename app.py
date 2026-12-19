"""Equity Research Terminal — Streamlit entry point (layout only; logic lives in core/)."""
from __future__ import annotations

import logging
from typing import Any, Callable

import streamlit as st

st.set_page_config(page_title="Equity Research Terminal", page_icon="📈", layout="wide",
                   initial_sidebar_state="expanded")

from core import prefetch  # noqa: E402  (set_page_config must run first)
from core import watchlist as wl  # noqa: E402
from core.data import ensure_shared_session, get_profile  # noqa: E402
from core.fundamentals import load_fundamentals  # noqa: E402
from core.models import CompanyProfile  # noqa: E402
from ui import theme  # noqa: E402
from ui.sections import (analyst, compare, earnings, financials, footer, header, macro, news, price,  # noqa: E402
                         ratios, search, summary, technicals, valuation, watchlist)
from ui.widgets import esc, html_block, skeleton  # noqa: E402

try:   # st.rerun / st.stop control flow: BaseException subclasses, but never swallow them explicitly either
    from streamlit.runtime.scriptrunner_utils.exceptions import ScriptControlException as _Control  # noqa: E402
except ImportError:  # pragma: no cover - older/newer Streamlit layout
    class _Control(BaseException):  # type: ignore[no-redef]
        """Placeholder: nothing is an instance of it."""
try:   # a failing @st.fragment body: Streamlit already drew its traceback inside the fragment, then raises this
    from streamlit.errors import FragmentHandledException as _FragmentFailed  # noqa: E402
except ImportError:  # pragma: no cover
    class _FragmentFailed(Exception):  # type: ignore[no-redef]
        """Placeholder: nothing is an instance of it."""

log = logging.getLogger(__name__)

# (anchor id, nav label) in page order.
SECTIONS = [("overview", "Overview"), ("price", "Price"), ("summary", "Summary"), ("ratios", "Ratios"),
            ("financials", "Financials"), ("valuation", "Valuation"), ("technicals", "Technicals"),
            ("earnings", "Earnings & Owners"), ("news", "News"), ("analysts", "Analysts")]


def _safe(anchor: str | None, fn: Callable[..., Any], *args: Any, slot: Any = None) -> None:
    """Per-section error boundary: render fn(*args) into its own slot; on an unexpected exception replace
    whatever the section drew with a muted card, and carry on with the rest of the page.

    On a full run a failing @st.fragment body (valuation, technicals) arrives as FragmentHandledException
    after Streamlit drew its traceback in the slot; replacing the slot removes that too. Fragment-only reruns
    never pass through here, so those bodies need their own guard (summary._body has one)."""
    slot = slot if slot is not None else st.empty()
    try:
        with slot.container():
            fn(*args)
    except _Control:
        raise
    except Exception as exc:  # noqa: BLE001 - one broken section must not take the page down
        if isinstance(exc, _FragmentFailed) and exc.args and isinstance(exc.args[0], BaseException):
            exc = exc.args[0]                    # report the fragment's real error type
        log.error("section %s failed to render", anchor or getattr(fn, "__module__", fn), exc_info=exc)
        # ONE element replaces the partial block (a new container at the same path would keep the old
        # block's extra same-run children, e.g. a skeleton); header markup mirrors widgets.section_header.
        head = (f'<div id="{esc(anchor)}" class="sec-anchor"></div><div class="section-h">'
                f'{esc(dict(SECTIONS).get(anchor, anchor.title()))}</div>') if anchor else ""
        slot.markdown(f'{head}<div class="card muted">This section failed to render ({esc(type(exc).__name__)}): '
                      "the rest of the page is unaffected.</div>", unsafe_allow_html=True)


def _sidebar(profile: CompanyProfile | None) -> None:
    """Watchlist sidebar behind the same boundary (it draws into st.sidebar itself, so no main-area slot)."""
    try:
        watchlist.render_sidebar(profile)
    except _Control:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("watchlist sidebar failed to render")
        st.sidebar.markdown(f'<div class="card muted">The watchlist failed to render ({esc(type(exc).__name__)}).'
                            "</div>", unsafe_allow_html=True)


def _nav() -> None:
    links = "".join(f'<a href="#{a}">{esc(label)}</a>' for a, label in SECTIONS)
    with st.container(key="secnav"):
        html_block(f'<div class="secnav">{links}</div>')


def _view() -> str:
    """Tear sheet / Compare switch, mirrored in the URL (?view=compare) so links are shareable."""
    if search.VIEW_KEY not in st.session_state:
        st.session_state[search.VIEW_KEY] = (search.COMPARE if st.query_params.get("view") == "compare"
                                             else search.TEAR_SHEET)
    view = st.segmented_control("View", [search.TEAR_SHEET, search.COMPARE], key=search.VIEW_KEY,
                                label_visibility="collapsed") or search.TEAR_SHEET
    if view == search.COMPARE:
        st.query_params["view"] = "compare"
    elif "view" in st.query_params:
        del st.query_params["view"]
    return view


def _compare_view() -> None:
    """Compare mode: the current ticker plus up to three watchlist names (else its peers) as defaults."""
    sym = search.current_symbol()
    res = get_profile(sym)
    profile = res.value if res.ok else None
    _sidebar(profile)
    defaults = [sym] + [e["symbol"] for e in st.session_state.get("watchlist", wl.load()) if e["symbol"] != sym]
    if len(defaults) < 2 and profile is not None and not profile.is_fund:
        fund = load_fundamentals(profile)            # cached when the tear sheet was just viewed
        defaults += [p.symbol for p in (fund.peers.peers if fund.peers else [])][:2]
    _safe("compare", compare.render, defaults[:4])
    footer.render(None)


def _error_card(symbol: str, error: str | None) -> None:
    if error == "not_found":
        html_block(f'<div class="card">Couldn\'t find <b>{esc(symbol)}</b> on Yahoo Finance. '
                   "Check the ticker (non-US listings need a suffix, e.g. <span class='mono'>7203.T</span>, "
                   "<span class='mono'>SHOP.TO</span>) or search by company name.</div>")
    else:
        html_block(f'<div class="card">Yahoo Finance is not responding for <b>{esc(symbol)}</b> '
                   f'({esc(error)}). Wait a moment and press Enter again.</div>')


def _tear_sheet(profile: CompanyProfile) -> None:
    """All tear-sheet sections; the summary slot is filled last, when every input is a cache hit."""
    _nav()
    html_block('<div id="overview" class="sec-anchor"></div>')
    _safe(None, header.render, profile)
    _safe("price", price.render, profile)
    summary_slot = st.empty()        # placeholder: skeleton now, summary once the other sections are cached
    summary_slot.markdown(skeleton(160), unsafe_allow_html=True)

    fund = None
    if not profile.is_fund:   # funds: sections explain why ratios/statements are hidden
        holder = st.empty()
        holder.markdown(skeleton(420), unsafe_allow_html=True)
        with st.spinner(f"Loading statements, ratios and peers for {profile.symbol}…"):
            fund = load_fundamentals(profile)
        holder.empty()
    _safe("ratios", ratios.render, profile, fund)
    _safe("financials", financials.render, profile, fund)
    _safe("valuation", valuation.render, profile, fund)       # fragment: a full-run failure is replaced here
    _safe("technicals", technicals.render, profile)           # fragment
    _safe("earnings", earnings.render, profile)
    _safe("news", news.render, profile)
    _safe("analysts", analyst.render, profile)
    _safe("summary", summary.render, profile, fund, slot=summary_slot)
    footer.render(profile.fetched_at)


def _compare_requested() -> bool:
    """Compare view chosen (session state, else ?view=compare) — read before the switch is drawn."""
    if search.VIEW_KEY in st.session_state:
        return st.session_state[search.VIEW_KEY] == search.COMPARE
    return st.query_params.get("view") == "compare"


def main() -> None:
    """Render the terminal: macro bar, view switch, then the tear-sheet or compare mode."""
    html_block(theme.APP_CSS)
    ensure_shared_session()              # yf.download (watchlist) swaps a default session into yfinance
    if not _compare_requested():
        prefetch.start_symbol(search.current_symbol())   # URL ticker: warm it while the macro bar loads
    _safe(None, macro.render)
    if _view() == search.COMPARE:
        _compare_view()
        return
    symbol = search.render()
    if not symbol:
        watchlist.render_sidebar(None)
        footer.render(None)
        return

    prefetch.start_symbol(symbol)        # no-op when it is the URL ticker warmed above
    holder = st.empty()
    holder.markdown(skeleton(170), unsafe_allow_html=True)
    with st.spinner(f"Loading {symbol}…"):
        res = get_profile(symbol)
    holder.empty()
    if not res.ok or res.value is None:
        watchlist.render_sidebar(None)
        _error_card(symbol, res.error)
        footer.render(None)
        return
    prefetch.start_profile(res.value)    # no-op when the symbol prefetch already chained it
    _sidebar(res.value)
    ensure_shared_session()
    _tear_sheet(res.value)


main()
