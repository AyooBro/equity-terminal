"""Comps block of the valuation section: peer picker, comps table, multiple bars, implied prices."""
from __future__ import annotations

import streamlit as st

from core import comps
from core.data_fin import get_peer_snapshot
from core.fmt import fmt_big, fmt_pct, fmt_price, is_missing
from core.models import CompanyProfile
from core.normalize import normalize_symbol
from core.peers import OUTLIER_CAPS, PeerSnapshot, is_outlier, same_company
from core.ratio_context import quote_major
from ui import theme, val_charts
from ui.widgets import caption, esc, html_block

_CFG = {"displayModeBar": False}
MAX_PEERS = 10
BAR_KEYS = ("pe", "fwd_pe", "ev_ebitda", "ev_sales", "ps", "pb")


def _fmt(v: float | None, kind: str) -> str:
    if is_missing(v):
        return "–"
    return fmt_pct(v, 1) if kind == "pct" else f"{float(v):.1f}x"


def pick_peers(sym: str, auto: list[PeerSnapshot]) -> list[PeerSnapshot]:
    """Multiselect seeded with the automatic peers; typed tickers are fetched and added."""
    by_sym = {p.symbol: p for p in auto}
    chosen = st.multiselect(
        "Peers — remove any, or type a ticker and press Enter to add one", options=list(by_sym),
        default=list(by_sym), key=f"comps:{sym}", accept_new_options=True, max_selections=MAX_PEERS,
        help="Defaults: largest US-listed companies in the same Yahoo industry with a similar market cap.")
    out: list[PeerSnapshot] = []
    bad: list[str] = []
    for s in chosen:
        s_up = normalize_symbol(s)           # 'brk.b' -> 'BRK-B', so duplicates and self are caught
        if not s_up or any(p.symbol == s_up for p in out) or same_company(s_up, None, sym, None):
            continue
        snap = by_sym.get(s_up) or get_peer_snapshot(s_up).value
        if snap is not None:
            out.append(snap)
        else:
            bad.append(s_up)
    if bad:
        html_block(f'<div class="faint">Not added (not found, a fund, or Yahoo not responding): {esc(", ".join(bad))}</div>')
    return out


def _cell(r: comps.CompRow, key: str, kind: str) -> str:
    """One comps-table cell; a peer's implausible multiple gets "†" and a hover saying it is left out."""
    v = r.values.get(key)
    if not r.is_target and is_outlier(key, v):
        return (f'<td title="excluded from the peer median and mean (outlier above {OUTLIER_CAPS[key]:.0f}x)">'
                f"{esc(_fmt(v, kind))} †</td>")
    return f"<td>{esc(_fmt(v, kind))}</td>"


def outlier_caps_text() -> str:
    """'P/E > 150x, Fwd P/E > 150x, …' from peers.OUTLIER_CAPS, for the note under the comps table."""
    labels = {k: lab for k, lab, _ in comps.COLUMNS}
    return ", ".join(f"{labels.get(k, k)} > {cap:.0f}x" for k, cap in OUTLIER_CAPS.items())


def table_html(rows: list[comps.CompRow], stats: comps.Stats) -> str:
    """Comps table: target row highlighted, then peers, then peer median / mean rows."""
    head = "".join(f"<th>{esc(lab)}</th>" for _, lab, _ in comps.COLUMNS)
    body = []
    for r in rows:
        cls = ' class="tgt"' if r.is_target else ""
        cells = "".join(_cell(r, k, kind) for k, _, kind in comps.COLUMNS)
        body.append(f'<tr{cls}><td title="{esc(r.name)}"><span class="mono">{esc(r.symbol)}</span>'
                    f'<span class="faint cmp-name">{esc(r.name)}</span></td>'
                    f"<td>{esc(fmt_big(r.market_cap, decimals=1))} {esc(r.currency or '')}</td>{cells}</tr>")
    for label, d in (("Peer median", stats.median), ("Peer mean", stats.mean)):
        cells = "".join(f"<td>{esc(_fmt(d.get(k), kind))}</td>" for k, _, kind in comps.COLUMNS)
        body.append(f'<tr class="stat"><td>{label}</td><td></td>{cells}</tr>')
    # Compact: name on its own (ellipsized) line, headers may wrap; if it still overflows, the wrapper scrolls
    # horizontally with an edge shadow as the hint (theme .xscroll) and the company column stays pinned.
    return (f'<div class="stmt-wrap xscroll"><table class="stmt cmp"><thead><tr><th>Company</th><th>Mkt cap</th>'
            f'{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def implied_html(implied: list[comps.Implied], price: float | None, qccy: str | None) -> str:
    rows = []
    for i in implied:
        mult = (f"{i.multiples[0]:.1f}x – <b>{i.multiples[1]:.1f}x</b> – {i.multiples[2]:.1f}x"
                if i.multiples else "–")
        if i.ok and i.mid and i.mid > 0 and price:
            up = i.mid / price - 1
            px = f"{esc(fmt_price(i.low, qccy))} – <b>{esc(fmt_price(i.mid, qccy))}</b> – {esc(fmt_price(i.high, qccy))}"
            vs = f'<span style="color:{theme.signed_color(up)}">{theme.arrow(up)} {esc(fmt_pct(up, 1, signed=True))}</span>'
        else:
            px, vs = "–", "–"
        note = f'<span class="faint">{esc(i.note or "")}</span>'
        rows.append(f"<tr><td>{esc(i.label)}<br><span class='faint'>× {esc(i.applied_to)}</span></td><td>{mult}</td><td>{px}</td>"
                    f"<td>{vs}</td><td class='txt'>{note}</td></tr>")
    return ('<div class="stmt-wrap vt"><table class="stmt"><thead><tr><th>Method</th><th>Peer multiple (25th – median – 75th)'
            "</th><th>Implied price (low – mid – high)</th><th>Mid vs price</th><th>Note</th></tr>"
            f'</thead><tbody>{"".join(rows)}</tbody></table></div>')


def bars(rows: list[comps.CompRow], stats: comps.Stats, sym: str) -> None:
    names = [r.symbol for r in rows]
    labels = {k: (lab, kind) for k, lab, kind in comps.COLUMNS}
    for start in range(0, len(BAR_KEYS), 3):
        cols = st.columns(3)
        for col, key in zip(cols, BAR_KEYS[start:start + 3], strict=False):
            lab, kind = labels[key]
            vals = [r.values.get(key) for r in rows]
            med = stats.median.get(key)
            n_ok = sum(not is_missing(v) for v in vals)
            with col:
                if n_ok == 0:
                    html_block(f'<div class="card muted" style="margin-bottom:8px"><div class="card-title">{esc(lab)}'
                               "</div>No meaningful values for this multiple (negative, not reported, or n/m for "
                               "banks/insurers).</div>")
                    continue
                st.plotly_chart(val_charts.comps_bar(names, vals, target=sym, median=med, kind=kind,
                                                     title=f"{lab}", height=90 + 24 * n_ok,
                                                     cap=OUTLIER_CAPS.get(key)),
                                width="stretch", config=_CFG)
                tv = rows[0].values.get(key)
                if is_missing(tv) or med is None:
                    caption(f"{lab}: {'not meaningful for ' + sym if is_missing(tv) else 'too few peers'} "
                            "— no comparison.")
                else:
                    caption(f"{sym} {_fmt(tv, kind)} vs peer median {_fmt(med, kind)} "
                            f"({float(tv) / med - 1:+.0%}).")


def render_comps(profile: CompanyProfile, auto: list[PeerSnapshot], source: str,
                 subject_values: dict[str, float | None], subject: comps.SubjectMetrics) -> list[comps.Implied]:
    """Draw the comps block; returns implied prices (for the football field)."""
    sym = profile.symbol
    peers = pick_peers(sym, auto)
    mcap_ccy = quote_major(profile.currency)[0]   # Yahoo marketCap is in the major unit (GBP, not GBp)
    rows = comps.table_rows(sym, profile.name, profile.market_cap, mcap_ccy, subject_values, peers)
    stats = comps.peer_stats(peers)
    html_block(table_html(rows, stats))
    html_block(f'<div class="faint" style="margin:4px 0 8px">Auto peers: {esc(source)}. Peer values are Yahoo\'s '
               f"(negative multiples dropped as not meaningful); {esc(sym)}'s multiples and margins are computed "
               "from statements (TTM), revenue growth is Yahoo's most-recent-quarter YoY for every row. "
               "Median/mean need 3+ peers. † = implausible multiple, left out of the median, mean and implied "
               f"prices ({esc(outlier_caps_text())}); bars for such values are hatched and cut off.</div>")
    if len(peers) == 0:
        html_block('<div class="card muted">No peers selected: add tickers above to see comparisons.</div>')
        return []
    bars(rows, stats, sym)
    implied = comps.implied_all(subject, peers)
    html_block('<div class="sub-h">Implied value from peer multiples</div>')
    html_block(implied_html(implied, profile.price, profile.currency))
    html_block('<div class="faint" style="margin-top:4px">Implied price = current price × implied equity value ÷ '
               "market cap. EV methods subtract net debt (total debt incl. leases − cash & ST investments) and "
               "minority/preferred interests. Methods with a negative or missing base are excluded.</div>")
    return implied
