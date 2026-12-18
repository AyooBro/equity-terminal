"""Small HTML building blocks shared by sections (all colors come from ui.theme)."""
from __future__ import annotations

import html
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from core.fmt import fmt_change, fmt_price, is_missing
from core.normalize import range_position
from ui import theme


def esc(text: object) -> str:
    """HTML-escape any value for safe injection into markdown."""
    return html.escape(str(text)) if text is not None else ""


def html_block(markup: str) -> None:
    """Render trusted, pre-escaped HTML."""
    st.markdown(markup, unsafe_allow_html=True)


def change_span(abs_change: float | None, pct_change: float | None, css_class: str = "") -> str:
    """Colored '▲ +1.23 (+0.45%)' span; the arrow keeps sign readable without color."""
    ref = pct_change if not is_missing(pct_change) else abs_change
    color = theme.signed_color(ref)
    text = fmt_change(abs_change, pct_change)
    return f'<span class="{css_class}" style="color:{color}">{theme.arrow(ref)} {esc(text)}</span>'


def section_header(anchor: str, title: str) -> None:
    """Section title with a scroll anchor used by the sticky nav."""
    html_block(f'<div id="{esc(anchor)}" class="sec-anchor"></div><div class="section-h">{esc(title)}</div>')


def caption(text: str) -> None:
    """One-line takeaway under a chart."""
    html_block(f'<div class="caption">{esc(text)}</div>')


def kv(label: str, value: str, title: str | None = None) -> str:
    """Label/value pair markup; `title` becomes a hover tooltip (formula or source)."""
    t = f' title="{esc(title)}"' if title else ""
    return f'<div class="kv"{t}><span class="kv-k">{esc(label)}</span><span class="kv-v">{esc(value)}</span></div>'


def range_bar(low: float | None, high: float | None, price: float | None, currency: str | None,
              label: str = "52-week range") -> str:
    """Horizontal low–high bar with a marker at the current price."""
    pos = range_position(price, low, high)
    if pos is None:
        return kv(label, "N/A")
    pct = pos * 100
    return (
        f'<div class="kv-k">{esc(label)}</div><div class="rng-wrap">'
        f'<div class="rng-track"><div class="rng-fill" style="width:{pct:.1f}%"></div>'
        f'<div class="rng-dot" style="left:calc({pct:.1f}% - 1px)"></div></div>'
        f'<div class="rng-labels"><span>{esc(fmt_price(low, currency))}</span>'
        f'<span>{pct:.0f}% of range</span><span>{esc(fmt_price(high, currency))}</span></div></div>'
    )


def skeleton(height_px: int = 120) -> str:
    """Animated placeholder block shown while data loads."""
    return f'<div class="skel" style="height:{height_px}px;margin:6px 0"></div>'


def fmt_time(ts: datetime | None, tz: str | None = None) -> str:
    """'2026-12-17 16:00 EST' in the given IANA tz (UTC if none)."""
    if ts is None:
        return "N/A"
    try:
        local = ts.astimezone(ZoneInfo(tz)) if tz else ts
    except Exception:  # noqa: BLE001 - unknown tz name
        local = ts
    return local.strftime("%Y-%m-%d %H:%M %Z")
