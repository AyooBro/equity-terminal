"""Section: analyst-style summary — rule-based cards by default, Claude markdown behind a toggle."""
from __future__ import annotations

import json
from datetime import date

import streamlit as st

from core.fundamentals import Fundamentals
from core.models import CompanyProfile
from core.summary import Bullet, Summary, rule_based
from core.summary_ai import MODEL, api_key, claude_summary
from ui.sections.watchlist import is_owner
from core.summary_data import gather
from ui import theme
from ui.widgets import esc, guarded, html_block, section_header, skeleton

_MARK = {"pos": (theme.GREEN, theme.UP_ARROW), "neg": (theme.RED, theme.DOWN_ARROW), "neutral": (theme.FAINT, "•")}
_KEY_HELP = ("Claude mode sends the compact metrics shown on this page (not raw data) to the Anthropic API and "
             "writes a narrative summary. It needs an ANTHROPIC_API_KEY environment variable or Streamlit secret.")

_CSS = f"""<style>
.sumgrid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin: 6px 0 4px; }}
@media (max-width: 900px) {{ .sumgrid {{ grid-template-columns: 1fr; }} }}
.sumgrid .card {{ padding: 10px 14px; }}
.sumgrid ul {{ list-style: none; margin: 0; padding: 0; }}
.sumgrid li {{ display: flex; gap: 8px; color: {theme.TEXT}; font-size: 0.86rem; line-height: 1.4; margin: 3px 0; }}
.sumgrid li .mk {{ flex: 0 0 auto; width: 12px; text-align: center; font-size: 0.75rem; padding-top: 2px; }}
.summode {{ margin: 2px 0 6px; }}
div.st-key-sum_ai_card {{ background: {theme.PANEL}; border: 1px solid {theme.BORDER}; border-radius: 6px;
  padding: 10px 18px; }}
div.st-key-sum_ai_card h3 {{ color: {theme.AMBER}; font-size: 0.85rem; letter-spacing: .06em;
  text-transform: uppercase; margin: 10px 0 2px; padding: 0; }}
</style>"""


def _bullet_html(b: Bullet) -> str:
    color, mark = _MARK.get(b.tone, _MARK["neutral"])
    t = f' title="{esc(b.title)}"' if b.title else ""
    return f'<li{t}><span class="mk" style="color:{color}">{mark}</span><span>{esc(b.text)}</span></li>'


def cards_html(s: Summary) -> str:
    """Rule-based sections as a 2-column grid of cards (1 column on narrow screens)."""
    cards = [f'<div class="card"><div class="card-title">{esc(title)}</div><ul>'
             + "".join(_bullet_html(b) for b in bullets) + "</ul></div>" for title, bullets in s.sections]
    return f'<div class="sumgrid">{"".join(cards)}</div>'


def _chip(text: str) -> None:
    html_block(f'<div class="summode"><span class="chip">{esc(text)}</span></div>')


def _md_safe(text: str) -> str:
    """Escape '$' (Streamlit renders $..$ as LaTeX) and '~' (~a ... ~b renders as strikethrough)."""
    for ch in ("$", "~"):
        text = text.replace("\\" + ch, ch).replace(ch, "\\" + ch)
    return text


def render(profile: CompanyProfile, fund: Fundamentals | None) -> None:
    """Gather the metrics (cache hits after the other sections), then draw the summary fragment."""
    section_header("summary", "Summary")
    html_block(_CSS)
    holder = st.empty()
    holder.markdown(skeleton(260), unsafe_allow_html=True)
    try:
        with st.spinner(f"Summarizing {profile.symbol}…"):
            metrics = gather(profile, fund)
    except Exception as exc:  # noqa: BLE001 - gather never raises, but the page must survive regardless
        holder.empty()
        html_block(f'<div class="card muted">Summary unavailable for {esc(profile.symbol)} '
                   f"({esc(type(exc).__name__)}).</div>")
        return
    holder.empty()
    _body(profile, metrics)


@st.fragment
def _body(profile: CompanyProfile, metrics: dict) -> None:
    guarded("Summary", _draw, profile, metrics)


def _draw(profile: CompanyProfile, metrics: dict) -> None:
    sym = profile.symbol
    has_key = api_key() is not None
    owner = is_owner()                 # each Claude call is billed to the key's owner: strangers can't run it
    if not has_key:
        why = " No key found, so the toggle is disabled."
    elif not owner:
        why = " Owner only: unlock editing in the sidebar (the key's owner pays for each call)."
    else:
        why = ""
    use_ai = st.toggle("Claude mode", key=f"sum_ai:{sym}", disabled=not (has_key and owner), help=_KEY_HELP + why)
    use_ai = use_ai and owner
    if use_ai and has_key:
        payload = json.dumps(metrics, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with st.spinner(f"Asking Claude ({MODEL})…"):
            res = claude_summary(sym, date.today().isoformat(), payload)
        if res.ok and res.value:
            _chip(f"Claude ({MODEL}) · cached for today")
            with st.container(key="sum_ai_card"):
                st.markdown(_md_safe(res.value.text))
            with st.expander("Metrics sent to Claude"):   # the JSON of the day's (cached) call, not today's latest
                st.json(res.value.sent_json, expanded=False)
            return
    s = rule_based(metrics)
    _chip(f"Claude unavailable ({res.error}) — showing rule-based" if use_ai and has_key else s.label)
    html_block(cards_html(s))
    if s.note:
        html_block(f'<div class="faint">{esc(s.note)}</div>')
    html_block('<div class="faint">Thresholds are fixed rules of thumb (core/summary.py THRESHOLDS), not '
               "recommendations. ▲/▼ mark gains/declines, beats/misses and buy/sell signals; • is context. "
               "Not financial advice.</div>")
