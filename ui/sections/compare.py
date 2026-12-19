"""Compare mode (spec §8): pick 2–4 tickers → rebased performance, side-by-side ratios, factor radar."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import compare
from core.data import get_history, get_info, get_profile
from core.fmt import fmt_big, fmt_num, fmt_pct, is_missing
from core.models import CompanyProfile
from core.normalize import normalize_symbol
from core.ratio_context import quote_major
from ui import compare_charts, theme
from ui.widgets import caption, esc, html_block, section_header, skeleton

_CFG = {"displayModeBar": False}
QP_KEY = "c"
RANGES = {"6M": 6, "1Y": 12, "3Y": 36, "5Y": 60}
DEFAULT_RANGE = "1Y"

_CSS = f"""<style>
table.cmp th {{ text-align: right; }}
table.cmp th .faint {{ display: block; font-weight: 400; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; max-width: 150px; margin-left: auto; }}
table.cmp tr.grp td {{ color: {theme.AMBER}; font-family: {theme.FONT_SANS}; font-size: 0.72rem;
  letter-spacing: .06em; text-transform: uppercase; padding-top: 10px; border-bottom: 1px solid {theme.BORDER}; }}
table.cmp td .tag {{ font-family: {theme.FONT_SANS}; font-size: 0.66rem; margin-left: 4px; }}
table.cmp tr[title] {{ cursor: help; }}
</style>"""


def _parse(raw: object) -> list[str]:
    """'aapl, msft,brk.b' -> ['AAPL', 'MSFT', 'BRK-B'] (normalized, de-duplicated, max 4)."""
    items = raw if isinstance(raw, list) else str(raw or "").split(",")
    out: list[str] = []
    for s in items:
        sym = normalize_symbol(str(s))
        if sym and sym not in out:
            out.append(sym)
    return out[:compare.MAX_TICKERS]


def _pick(default_symbols: list[str]) -> list[str]:
    """Editable multiselect (typed tickers allowed), seeded from ?c= on first load, synced back to ?c=."""
    defaults = _parse(default_symbols)
    key = f"cmp:pick::{defaults[0] if defaults else ''}"    # a new main ticker re-seeds the picker
    qp = _parse(st.query_params.get(QP_KEY))
    if qp and not st.session_state.get("cmp:qp_used"):      # a shared ?c= link wins on the first load only
        defaults = qp
    st.session_state["cmp:qp_used"] = True
    seeded = st.session_state.setdefault(f"cmp:seed::{key}", defaults)   # stable default for this key
    chosen = st.multiselect(
        "Tickers to compare — type a ticker and press Enter to add (2–4)", options=list(seeded),
        default=list(seeded), key=key, accept_new_options=True, max_selections=compare.MAX_TICKERS,
        help="Defaults: the current ticker plus its watchlist / peers. The selection is kept in the URL (?c=).")
    syms = _parse(chosen)
    joined = ",".join(syms)
    if st.query_params.get(QP_KEY, "") != joined:
        if joined:
            st.query_params[QP_KEY] = joined
        elif QP_KEY in st.query_params:
            del st.query_params[QP_KEY]
    return syms


def _load(syms: list[str]) -> tuple[list[CompanyProfile], dict[str, pd.Series], dict[str, dict], list[str]]:
    """Profiles (unknown symbols → skipped with a reason), daily closes and Yahoo info per loaded ticker."""
    profiles: list[CompanyProfile] = []
    closes: dict[str, pd.Series] = {}
    infos: dict[str, dict] = {}
    skipped: list[str] = []
    for sym in syms:
        prof = get_profile(sym)
        if prof.value is None:
            reason = "not found" if prof.error == "not_found" else f"Yahoo not responding ({prof.error})"
            skipped.append(f"{sym}: {reason}")
            continue
        p = prof.value
        if any(x.symbol == p.symbol for x in profiles):
            continue
        profiles.append(p)
        infos[p.symbol] = get_info(p.symbol).value or {}
        hist = get_history(p.symbol, "max", "1d")
        if hist.ok and hist.value is not None and not hist.value.df.empty:
            closes[p.symbol] = hist.value.df["close"]
    return profiles, closes, infos, skipped


def render(default_symbols: list[str]) -> None:
    """Compare section: picker, then performance chart, ratio table and factor radar for 2–4 tickers."""
    section_header("compare", "Compare")
    html_block(_CSS)
    syms = _pick(default_symbols)
    if len(syms) < 2:
        html_block('<div class="card muted">Pick at least two tickers above to compare them '
                   "(stocks, ETFs and indices all work; fund ratios are mostly N/A).</div>")
        return
    holder = st.empty()
    holder.markdown(skeleton(420), unsafe_allow_html=True)
    with st.spinner(f"Loading {', '.join(syms)}…"):
        profiles, closes, infos, skipped = _load(syms)
    holder.empty()
    if skipped:
        html_block(f'<div class="faint">Skipped: {esc("; ".join(skipped))}</div>')
    if len(profiles) < 2:
        html_block('<div class="card muted">Fewer than two of the chosen tickers could be loaded: '
                   "add another ticker to compare.</div>")
        return
    order = [p.symbol for p in profiles]
    ccy = {p.symbol: p.currency for p in profiles}
    data = {p.symbol: compare.metrics_for(infos.get(p.symbol), closes.get(p.symbol),
                                          p.net_assets if p.is_fund and p.market_cap is None else p.market_cap)
            for p in profiles}
    _perf({s: closes[s] for s in order if s in closes}, ccy)
    _table(profiles, data)
    _radar(order, data)


@st.fragment
def _perf(closes: dict[str, pd.Series], ccy: dict[str, str | None]) -> None:
    html_block('<div class="sub-h">Performance</div>')
    rng = st.radio("Performance range", list(RANGES), index=list(RANGES).index(DEFAULT_RANGE), horizontal=True,
                   key="cmp:range", label_visibility="collapsed") or DEFAULT_RANGE
    frame = compare.perf_frame(closes, RANGES[rng])
    if frame.empty or len(frame) < 2 or frame.shape[1] < 2:
        html_block('<div class="card muted">Not enough overlapping daily history to chart performance '
                   f"over {esc(rng)}.</div>")
        return
    st.plotly_chart(compare_charts.perf_chart(frame, ccy), width="stretch", config=_CFG)
    caption(perf_caption(compare.range_returns(closes, RANGES[rng]), rng, pd.Timestamp(frame.index[0])))


def perf_caption(rets: dict[str, float | None], rng: str, start: pd.Timestamp) -> str:
    """Range returns on the price chart's definition (for 1Y: the table's '1Y return'), so 'best' agrees with
    the table; the lines themselves are rebased at the common start date."""
    have = {s: r for s, r in rets.items() if r is not None}
    short = [s for s, r in rets.items() if r is None]
    how = f"each ticker's last close vs its close {rng} earlier, as on its price chart"
    how += " and in the table's 1Y return" if rng == "1Y" else ""
    text = (f"{rng} return: {perf_takeaway(have)} ({how}; dividend-adjusted, each in its own currency)."
            if have else f"No ticker has {rng} of history.")
    if short and have:
        text += f" {', '.join(short)}: less than {rng} of history."
    return (text + f" Lines are rebased to 100 at the first common date ({start:%Y-%m-%d}); other exchanges' "
            "holidays are carried forward.")


def perf_takeaway(rets: dict[str, float]) -> str:
    """'best X ▲ +12.0%, worst Y ▼ -3.0%'; a single ticker or an all-equal result is stated plainly."""
    def one(sym: str) -> str:
        return f"{sym} {theme.arrow(rets[sym])} {fmt_pct(rets[sym], 1, signed=True)}"
    best = max(rets, key=lambda s: rets[s])
    worst = min(rets, key=lambda s: rets[s])
    if len(rets) == 1 or rets[best] == rets[worst]:
        return ", ".join(one(s) for s in rets)
    return f"best {one(best)}, worst {one(worst)}"


def _fmt(v: float | None, kind: str, ccy: str | None) -> str:
    """Format one table value by metric kind ('N/A' when missing)."""
    if is_missing(v):
        return "N/A"
    if kind == "pct":
        return fmt_pct(v, 1)
    if kind == "x":
        return f"{float(v):.1f}x"
    if kind == "big":
        return f"{fmt_big(v, decimals=1)} {ccy or ''}".strip()
    return fmt_num(v, 2)


def _cell(row: compare.Row, sym: str, ccy: str | None) -> str:
    """<td> for one value: green ▲ best / red ▼ worst, plain otherwise."""
    text = esc(_fmt(row.values.get(sym), row.kind, ccy))
    # No cell-level title: it would hide the row's formula/source hover on exactly the highlighted cells.
    if sym == row.best:
        return f'<td style="color:{theme.GREEN}">{theme.UP_ARROW} {text}<span class="tag">best</span></td>'
    if sym == row.worst:
        return f'<td style="color:{theme.RED}">{theme.DOWN_ARROW} {text}<span class="tag">worst</span></td>'
    return f"<td>{text}</td>"


def table_html(profiles: list[CompanyProfile], rows: list[compare.Row]) -> str:
    """Side-by-side ratio table: tickers as columns, rows grouped Market → Dividends."""
    syms = [p.symbol for p in profiles]
    major = {p.symbol: quote_major(p.currency)[0] for p in profiles}
    head = "".join(f'<th><span class="mono">{esc(p.symbol)}</span><span class="faint">{esc(p.name)}</span></th>'
                   for p in profiles)
    body: list[str] = []
    for group in compare.GROUPS:
        g_rows = [r for r in rows if r.group == group]
        if not g_rows:
            continue
        body.append(f'<tr class="grp"><td colspan="{len(syms) + 1}">{esc(group)}</td></tr>')
        for r in g_rows:
            cells = "".join(_cell(r, s, major[s]) for s in syms)
            body.append(f'<tr title="{esc(r.title)}"><td>{esc(r.label)}</td>{cells}</tr>')
    return (f'<div class="stmt-wrap"><table class="stmt cmp"><thead><tr><th>Metric</th>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def _table(profiles: list[CompanyProfile], data: dict[str, dict[str, float | None]]) -> None:
    html_block('<div class="sub-h">Side-by-side ratios</div>')
    html_block(table_html(profiles, compare.build_table(data)))
    notes = ["Ratios: Yahoo basis (may differ slightly from statement-based ratios on the tear sheet).",
             "Green ▲ = best, red ▼ = worst in each row; market cap, beta and dividend yield are not ranked; "
             "non-positive multiples are dropped as not meaningful. Hover a row for its formula."]
    majors = {quote_major(p.currency)[0] for p in profiles if p.currency}
    if len(majors) > 1:
        notes.append("Tickers trade in different currencies: market caps are in each quote's major unit "
                     "(not converted), so compare them with care.")
    html_block(f'<div class="faint" style="margin:4px 0 8px">{esc(" ".join(notes))}</div>')


def _radar(order: list[str], data: dict[str, dict[str, float | None]]) -> None:
    html_block('<div class="sub-h">Factor scores</div>')
    sc = compare.scores({s: data[s] for s in order})
    if all(v is None for d in sc.values() for v in d.values()):
        html_block('<div class="card muted">No valuation, growth, profitability or health metrics available '
                   "for these tickers (funds and indices report few ratios).</div>")
        return
    st.plotly_chart(compare_charts.radar(sc), width="stretch", config=_CFG)
    parts = []
    for s in order:
        top = compare.strongest(sc[s])
        parts.append(f"{s} strongest in {top[0]} ({top[1]:.0f})" if top else f"{s}: no scores")
    missing = sorted({f for d in sc.values() for f, v in d.items() if v is None})
    tail = f" Missing factors plot at 0 (hover shows N/A): {', '.join(missing)}." if missing else ""
    caption("; ".join(parts) + "." + tail)
    with st.expander("How scores are computed"):
        lines = ["Each metric maps linearly from its worst anchor (score 0) to its best anchor (score 100), "
                 "clipped to 0–100; a factor is the mean of its available metric scores (banks/insurers skip "
                 "EV and liquidity metrics). Absolute anchors, not relative to the group:"]
        items = []
        for factor, anchors in compare.SCORE_ANCHORS.items():
            parts_f = []
            for k, (w, b) in anchors.items():
                spec = compare.SPEC_BY_KEY[k]
                parts_f.append(f"{spec.label} {_fmt(w, spec.kind, None)} → 0, {_fmt(b, spec.kind, None)} → 100")
            items.append(f"<li><b>{esc(factor.capitalize())}</b>: {esc('; '.join(parts_f))}</li>")
        html_block(f'<div class="muted">{esc(lines[0])}<ul>{"".join(items)}</ul></div>')
