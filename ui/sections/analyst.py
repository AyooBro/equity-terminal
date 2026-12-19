"""Section 4.11: analyst consensus (rating mix, price targets, recent rating changes)."""
from __future__ import annotations

import streamlit as st

from core.analyst import TARGET_KEYS, AnalystView, RatingChange, build_analyst
from core.data import get_info
from core.data_events import get_analyst_raw
from core.fmt import fmt_num, fmt_pct, fmt_price
from core.models import CompanyProfile
from core.normalize import NO_COMPANY_DATA_KINDS
from ui import analyst_charts, theme
from ui.widgets import badge, caption, esc, html_block, section_header, skeleton

_CFG = {"displayModeBar": False}
_CSS = f"""
.an-up {{ font-family: {theme.FONT_MONO}; font-size: 0.78rem; display: block; }}
.an-sub {{ color: {theme.FAINT}; font-size: 0.70rem; display: block; }}
.an-counts {{ font-family: {theme.FONT_MONO}; font-size: 0.84rem; color: {theme.TEXT}; margin: 2px 0 6px; }}
table.stmt th.txt {{ text-align: left; }}
"""
_TARGET_NAMES = {"low": "Low", "mean": "Mean", "median": "Median", "high": "High"}


def _upside_span(up: float | None) -> str:
    """'▲ +12.3% vs price' colored green/red (gray N/A)."""
    if up is None:
        return f'<span class="an-up" style="color:{theme.MUTED}">upside N/A</span>'
    return (f'<span class="an-up" style="color:{theme.signed_color(up)}">{theme.arrow(up)} '
            f"{esc(fmt_pct(up, 1, signed=True))} vs price</span>")


def _tile(label: str, value: str, sub_html: str = "", title: str | None = None) -> str:
    t = f' title="{esc(title)}"' if title else ""
    return (f'<div class="kv"{t}><span class="kv-k">{esc(label)}</span><span class="kv-v">{esc(value)}</span>'
            f"{sub_html}</div>")


def _kpis(v: AnalystView) -> str:
    ccy = v.currency
    cross = (f" Yahoo recommendationMean: {fmt_num(v.yahoo_mean, 2)}"
             + (f" ({v.yahoo_key})" if v.yahoo_key else "") + ".") if v.yahoo_mean is not None else ""
    cons_val = f"{v.label} · {fmt_num(v.score, 2)}" if v.label else "N/A"
    tiles = [_tile("Consensus", cons_val, '<span class="an-sub">1 = strong buy … 5 = strong sell</span>',
                   title="Weighted mean of this month's ratings: strong buy 1, buy 2, hold 3, sell 4, strong sell 5. "
                         "≤1.5 Strong buy, ≤2.5 Buy, ≤3.5 Hold, ≤4.5 Sell." + cross),
             _tile("Analysts", fmt_num(v.n_ratings, 0) if v.n_ratings else "N/A",
                   f'<span class="an-sub">{esc(fmt_num(v.n_opinions, 0))} with price targets</span>'
                   if v.n_opinions else "",
                   title="Ratings in the current month's distribution (Yahoo recommendations '0m'); "
                         "price-target count = Yahoo numberOfAnalystOpinions.")]
    for key in ("mean", "high", "low"):
        val, up = v.targets.get(key), v.upside.get(key)
        tiles.append(_tile(f"{_TARGET_NAMES[key]} target", fmt_price(val, ccy), _upside_span(up),
                           title=f"Yahoo analyst {key} price target in {ccy or 'quote currency'}; "
                                 f"upside = target ÷ current price {fmt_price(v.price, ccy)} − 1."))
    return f'<div class="vkpi">{"".join(tiles)}</div>'


def _dist_caption(v: AnalystView) -> str:
    cur = v.current
    if cur is None:
        return "No current-month rating distribution."
    text = (f"{cur.buys} of {cur.total} analysts ({fmt_pct(cur.buy_share, 0)}) rate it a buy, "
            f"{cur.counts['hold']} hold, {cur.sells} sell; consensus {v.label} ({fmt_num(v.score, 2)}")
    if len(v.months) > 1 and v.months[-1].score is not None:
        text += f" vs {fmt_num(v.months[-1].score, 2)} {v.months[-1].label}; lower = more bullish"
    return text + ")."


def _target_caption(v: AnalystView) -> str:
    """Caption HTML (pre-escaped) with the mean target's upside colored and arrowed."""
    up = v.upside.get("mean")
    lo, hi = v.targets.get("low"), v.targets.get("high")
    if up is None:
        return f'<div class="caption">Mean target {esc(fmt_price(v.targets.get("mean"), v.currency))}; ' \
               "upside N/A (price or target missing).</div>"
    span = (f'<span style="color:{theme.signed_color(up)}">{theme.arrow(up)} '
            f"{esc(fmt_pct(abs(up), 1))} {'upside' if up >= 0 else 'downside'}</span>")
    where = ""
    if v.price is not None and lo is not None and hi is not None:
        where = (" Price is below every target." if v.price < lo else
                 " Price is above every target." if v.price > hi else " Price sits inside the target range.")
    return (f'<div class="caption">Mean target {esc(fmt_price(v.targets.get("mean"), v.currency))} implies {span} '
            f"from {esc(fmt_price(v.price, v.currency))}.{esc(where)}</div>")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _count_span(n: int, word: str, color: str, arrow: str) -> str:
    """Green/red with an arrow only when the count is non-zero; a zero count is plain muted text."""
    if not n:
        return f'<span class="muted">{_plural(0, word)}</span>'
    return f'<span style="color:{color}">{arrow} {_plural(n, word)}</span>'


def _action_badge(c: RatingChange) -> str:
    if c.action == "up":
        return badge("Upgrade", "better")
    if c.action == "down":
        return badge("Downgrade", "worse")
    return badge(c.action_label, None)


def _target_cell(c: RatingChange, ccy: str | None) -> str:
    if c.target is None:
        return "–"
    txt = fmt_price(c.target, ccy)
    if c.prior_target is not None and c.prior_target != c.target:
        txt = f"{fmt_price(c.prior_target, ccy)} → {txt}"
    tc = c.target_change
    tail = f" ({fmt_pct(tc, 1, signed=True)})" if tc is not None and tc != 0 else ""
    act = f" · {c.target_action}" if c.target_action else ""
    return esc(txt + tail + act)


def _changes(v: AnalystView, symbol: str) -> None:
    html_block('<div class="sub-h">Recent rating changes</div>')
    if not v.has_history:
        html_block(f'<div class="card muted">No rating-change history for {esc(symbol)}: Yahoo publishes '
                   "upgrades/downgrades for US listings only.</div>")
        return
    n = v.counts
    html_block(f'<div class="an-counts" title="Rating actions dated in the last 90 days (Yahoo upgrades_downgrades)">'
               f'Last 90 days: {_count_span(n.get("up", 0), "upgrade", theme.GREEN, theme.UP_ARROW)} · '
               f'{_count_span(n.get("down", 0), "downgrade", theme.RED, theme.DOWN_ARROW)} · '
               f'<span class="muted">{_plural(n.get("init", 0), "initiation")} · {n.get("main", 0)} '
               "maintained/reiterated</span></div>")
    rows = []
    for c in v.changes:
        grade = (f"{c.from_grade} → {c.to_grade}" if c.from_grade and c.from_grade != c.to_grade
                 else (c.to_grade or "N/A"))
        rows.append(f"<tr><td>{esc(c.date.strftime('%Y-%m-%d'))}</td><td class='txt'>{esc(c.firm)}</td>"
                    f"<td>{_action_badge(c)}</td><td class='txt'>{esc(grade)}</td>"
                    f"<td>{_target_cell(c, v.currency)}</td></tr>")
    html_block('<div class="stmt-wrap"><table class="stmt"><thead><tr><th>Date (UTC)</th><th class="txt">Firm</th>'
               f'<th>Action</th><th class="txt">Rating</th>'
               f"<th>Price target ({esc(v.currency or 'N/A')})</th></tr></thead>"
               f"<tbody>{''.join(rows)}</tbody></table></div>")
    html_block(f'<div class="faint">Latest actions plus every upgrade/downgrade from the last 90 days '
               f"({len(v.changes)} rows). ▲ green = upgrade, ▼ red = downgrade; "
               "maintained/reiterated/initiated are neutral. Missing prior targets shown as the new target only.</div>")


def render(profile: CompanyProfile) -> None:
    """KPI tiles, rating-distribution + price-target charts, and recent rating changes."""
    section_header("analysts", "Analyst consensus")
    if profile.is_fund:
        html_block('<div class="card muted">Analyst ratings and price targets are not published for '
                   f"{NO_COMPANY_DATA_KINDS}.</div>")
        return
    html_block(f"<style>{_CSS}</style>")
    holder = st.empty()
    holder.markdown(skeleton(260), unsafe_allow_html=True)
    with st.spinner(f"Loading analyst views for {profile.symbol}…"):
        res = get_analyst_raw(profile.symbol)
        info = get_info(profile.symbol)
        view = build_analyst(res.value, profile.price, profile.currency, info.value if info.ok else None)
    holder.empty()
    if res.value is None and not view.has_targets:   # whole bundle failed and info has no targets either
        html_block(f'<div class="card muted">Analyst data unavailable for {esc(profile.symbol)} '
                   f"({esc(res.error)}).</div>")
        return
    if view.errors:   # some parts failed (not cached): say so, so "No rating distribution" is not read as fact
        html_block(f'<div class="faint">Some analyst data failed to load and will be retried: '
                   f"{esc('; '.join(view.errors))}.</div>")
    if not view.has_coverage:
        html_block(f'<div class="card muted">No analyst coverage on Yahoo Finance for {esc(profile.symbol)}.</div>')
        return
    html_block(_kpis(view))
    c1, c2 = st.columns(2)
    with c1:
        if view.months:
            st.plotly_chart(analyst_charts.distribution_chart(
                view.months, title=f"{profile.symbol} · Analyst ratings by month (count)"), width="stretch",
                config=_CFG)
            caption(_dist_caption(view))
        else:
            html_block('<div class="card muted">No rating distribution on Yahoo.</div>')
    with c2:
        if view.has_targets:
            st.plotly_chart(analyst_charts.target_chart(
                view.targets, view.price, view.currency,
                title=f"{profile.symbol} · 12-month price targets ({view.currency or 'N/A'})"),
                width="stretch", config=_CFG)
            html_block(_target_caption(view))
        else:
            html_block('<div class="card muted">No analyst price targets on Yahoo.</div>')
    if view.has_targets and all(view.targets.get(k) is not None for k in TARGET_KEYS):
        html_block(f'<div class="faint">Targets in {esc(view.currency or "quote currency")}, as published by Yahoo '
                   "(sub-units such as GBp are kept). Analyst targets are opinions, not forecasts of fair value."
                   "</div>")
    _changes(view, profile.symbol)
