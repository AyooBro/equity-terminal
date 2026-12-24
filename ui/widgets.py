"""Small HTML building blocks shared by sections (all colors come from ui.theme)."""
from __future__ import annotations

import html
import logging
import re
from datetime import datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

import streamlit as st

from core.fmt import fmt_change, fmt_price, is_missing
from core.normalize import range_position
from ui import theme


_LINE_BREAKS = re.compile(r"\s*[\r\n\v\f\x85\u2028\u2029]\s*")


def esc(text: object) -> str:
    """HTML-escape any value for safe injection into markdown. Line breaks become spaces: a blank line would
    end the surrounding HTML block and let the rest be read as markdown."""
    return html.escape(_LINE_BREAKS.sub(" ", str(text))) if text is not None else ""


def html_block(markup: str) -> None:
    """Render trusted, pre-escaped HTML."""
    st.markdown(markup, unsafe_allow_html=True)


def guarded(what: str, fn: Callable[..., Any], *args: Any) -> None:
    """Error boundary for an @st.fragment body: draw fn(*args) in one slot; on an unexpected exception
    replace the slot with a muted card. Fragment-only reruns never pass through app._safe, so each fragment
    body calls this. st.rerun / st.stop raise BaseException subclasses, which pass through untouched."""
    slot = st.empty()
    try:
        with slot.container():
            fn(*args)
    except Exception as exc:  # noqa: BLE001 - one broken section must not show a traceback
        logging.getLogger(__name__).error("%s failed to render", what, exc_info=exc)
        slot.markdown(f'<div class="card muted">{esc(what)} could not be drawn ({esc(type(exc).__name__)}).</div>',
                      unsafe_allow_html=True)


def change_span(abs_change: float | None, pct_change: float | None, css_class: str = "",
                decimals: int = 2) -> str:
    """Colored '▲ +1.23 (+0.45%)' span; the arrow keeps sign readable without color."""
    ref = pct_change if not is_missing(pct_change) else abs_change
    color = theme.signed_color(ref)
    text = fmt_change(abs_change, None, decimals) if not is_missing(abs_change) else ""
    if not is_missing(pct_change) or not text:
        pct = fmt_change(None, pct_change)
        text = f"{text} ({pct})" if text else pct
    return f'<span class="{css_class}" style="color:{color}">{theme.arrow(ref)} {esc(text)}</span>'


def section_header(anchor: str, title: str) -> None:
    """Section title with a scroll anchor used by the sticky nav."""
    html_block(f'<div id="{esc(anchor)}" class="sec-anchor"></div><div class="section-h">{esc(title)}</div>')


def caption(text: str) -> None:
    """One-line takeaway under a chart."""
    html_block(f'<div class="caption">{esc(text)}</div>')


def kv(label: str, value: str, title: str | None = None, sub: str | None = None) -> str:
    """Label/value pair markup; `title` becomes a hover tooltip (formula or source); `sub` is a small
    faint line under the value (a qualifier such as 'estimated', kept off the value line so it can't clip)."""
    t = f' title="{esc(title)}"' if title else ""
    extra = f'<span class="kv-sub">{esc(sub)}</span>' if sub else ""
    return (f'<div class="kv"{t}><span class="kv-k">{esc(label)}</span><span class="kv-v">{esc(value)}</span>'
            f"{extra}</div>")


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


def sparkline(values: list[float | None], width: int = 92, height: int = 26, color: str | None = None,
              title: str | None = None) -> str:
    """Tiny inline-SVG trend line (neutral color) with a dot on the latest point.

    Missing points are skipped; fewer than 2 valid points renders an empty placeholder
    of the same size so tile layouts stay aligned.
    """
    pts = [(i, float(v)) for i, v in enumerate(values) if not is_missing(v)]
    color = color or theme.BLUE
    t = f"<title>{esc(title)}</title>" if title else ""
    if len(pts) < 2:
        return f'<svg class="spark" width="{width}" height="{height}">{t}</svg>'
    n = max(len(values) - 1, 1)
    ys = [p[1] for p in pts]
    lo, hi = min(ys), max(ys)
    span = (hi - lo) or abs(hi) or 1.0
    pad = 3

    def xy(i: int, v: float) -> tuple[float, float]:
        x = pad + (width - 2 * pad) * i / n
        y = pad + (height - 2 * pad) * (1 - (v - lo) / span) if hi != lo else height / 2
        return x, y

    coords = [xy(i, v) for i, v in pts]
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
    zero = ""
    if lo < 0 < hi:   # faint zero line when the series crosses zero
        _, zy = xy(0, 0.0)
        zero = f'<line x1="{pad}" x2="{width - pad}" y1="{zy:.1f}" y2="{zy:.1f}" stroke="{theme.FAINT}" stroke-width="0.6" stroke-dasharray="2,2"/>'
    lx, ly = coords[-1]
    return (f'<svg class="spark" width="{width}" height="{height}" viewBox="0 0 {width} {height}">{t}{zero}'
            f'<polyline fill="none" stroke="{color}" stroke-width="1.4" points="{poly}"/>'
            f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2" fill="{color}"/></svg>')


def badge(text: str, verdict: str | None, title: str | None = None) -> str:
    """Peer-comparison badge. verdict: 'better' (green ▲), 'worse' (red ▼), else neutral."""
    if verdict == "better":
        color, mark = theme.GREEN, theme.UP_ARROW
    elif verdict == "worse":
        color, mark = theme.RED, theme.DOWN_ARROW
    else:
        color, mark = theme.MUTED, "•"
    t = f' title="{esc(title)}"' if title else ""
    return f'<span class="badge" style="color:{color};border-color:{color}"{t}>{mark} {esc(text)}</span>'
