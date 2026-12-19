"""Section 5: key ratios dashboard (grouped cards: value, sparkline, peer-median badge)."""
from __future__ import annotations

from core.fmt import fmt_num, fmt_pct, is_missing
from core.fundamentals import Fundamentals
from core.models import CompanyProfile, Ratio
from core.normalize import no_statements_reason
from core.ratios import GROUPS
from ui import theme
from ui.widgets import badge, caption, esc, html_block, section_header, sparkline

# Card stacks per column, paired so the row counts balance (7+3 / 6+3 / 5+4 and 7+3+3 / 6+5+4).
LAYOUT_3 = [["Valuation", "Dividends"], ["Profitability", "Growth"], ["Financial health", "Efficiency"]]
LAYOUT_2 = [["Valuation", "Growth", "Dividends"], ["Profitability", "Financial health", "Efficiency"]]
# Groups whose positive values are "growth" (green ▲) and negatives "decline" (red ▼).
SIGNED_GROUPS = {"Growth"}
# Groups where a negative value is a loss (red ▼) but a positive one stays neutral.
LOSS_GROUPS = {"Profitability"}


def fmt_ratio(value: float | None, kind: str) -> str:
    """Format by ratio kind: 24.1x, 12.4%, 31 d, 1.23."""
    if is_missing(value):
        return "N/A"
    if kind == "pct":
        return fmt_pct(value, 1)
    if kind == "days":
        return f"{float(value):,.0f} d"
    if kind == "x":
        return f"{fmt_num(value, 1 if abs(float(value)) >= 10 else 2)}x"
    return fmt_num(value, 2)


def _value_html(r: Ratio) -> str:
    text = esc(fmt_ratio(r.value, r.kind))
    if r.value is None:
        return f'<span class="muted">{text}</span>'
    v = float(r.value)
    if text.lstrip("+-").strip("0.%x ") == "":   # rounds to zero on screen ("0.0%"): neutral
        return text
    if r.group in SIGNED_GROUPS and v != 0 or (r.group in LOSS_GROUPS and v < 0):
        return f'<span style="color:{theme.signed_color(v)}">{theme.arrow(v)} {text}</span>'
    return text


def _badge_html(r: Ratio, peer_names: str) -> str:
    """Short verdict pill (better / worse / in line) with the peer median underneath."""
    if r.value is None:   # own value N/A or n/m: a peer number alone invites a false comparison
        return ""
    if r.peer_median is None:
        tip = f"Fewer than 2 peers report this ({r.peer_count})." if r.peer_count else "No peer data for this ratio."
        return f'<span class="faint" title="{esc(tip)}">no peer data</span>'
    med = fmt_ratio(r.peer_median, r.kind)
    mrq = " MRQ" if r.peer_basis == "yahoo" else ""
    direction = {True: "Higher is better.", False: "Lower is better.", None: "Neither direction is better."}
    basis = ("Compared on Yahoo's most-recent-quarter YoY growth for both: "
             f"this stock {fmt_ratio(r.compare_value, r.kind)} vs peers {med}. "
             if r.peer_basis == "yahoo" else "")
    tip = (f"Median of {r.peer_count} peers ({peer_names}): {med}. {basis}"
           f"{direction[r.higher_is_better]} Within ±5% counts as in line.")
    med_html = f'<span class="r-med">peers{mrq} {esc(med)}</span>'
    if r.peer_basis == "yahoo":   # the verdict uses MRQ growth, not the FY figure shown: say so
        med_html += f'<span class="r-med">this MRQ {esc(fmt_ratio(r.compare_value, r.kind))}</span>'
    if r.verdict is None:
        return f'<div class="r-peer" title="{esc(tip)}">{med_html}</div>'
    pill = badge(r.verdict, r.verdict if r.verdict in ("better", "worse") else None, tip)
    return f'<div class="r-peer">{pill}{med_html}</div>'


def _spark_html(r: Ratio) -> str:
    pairs = [f"{lab}: {fmt_ratio(v, r.kind)}" for lab, v in zip(r.history_labels, r.history, strict=False)]
    return sparkline(r.history, title=" · ".join(pairs) if pairs else "No history")


def _row(r: Ratio, peer_names: str) -> str:
    tip = f"{r.label}: {r.formula}" + (f" [{r.basis}]" if r.basis else "")
    note = f'<span class="r-note">{esc(r.note)}</span>' if r.note else ""
    basis = f'<span class="r-basis">{esc(r.basis)}</span>' if r.value is not None and r.basis else ""
    one_line = r.value is None and sum(not is_missing(v) for v in r.history) < 2   # nothing for a 2nd line
    cls = "rrow r-1l" if one_line else "rrow"
    return (f'<div class="{cls}"><div class="r-lbl" title="{esc(tip)}">{esc(r.label)}{note}</div>'
            f'<div class="r-val" title="{esc(tip)}">{_value_html(r)}{basis}</div>'
            f'<div class="r-spk">{_spark_html(r)}</div><div class="r-pk">{_badge_html(r, peer_names)}</div></div>')


def _summary(symbol: str, ratios: list[Ratio]) -> str:
    """One-line takeaway: overall better/worse count, valuation tilt, net strengths and weaknesses."""
    better = [r for r in ratios if r.verdict == "better"]
    worse = [r for r in ratios if r.verdict == "worse"]
    judged = len(better) + len(worse) + sum(1 for r in ratios if r.verdict == "in line")
    if not judged:
        return "No peer comparison available; values are shown on their own."
    net = {g: sum(1 for r in better if r.group == g) - sum(1 for r in worse if r.group == g) for g in GROUPS}
    v = net.pop("Valuation", 0)
    tilt = ("trades at richer multiples than peers" if v < 0 else
            "trades cheaper than peers" if v > 0 else "is valued roughly like peers")
    strong = [g.lower() for g in GROUPS if net.get(g, 0) > 0]
    weak = [g.lower() for g in GROUPS if net.get(g, 0) < 0]
    parts = [f"{symbol} beats the peer median on {len(better)} of {judged} compared ratios and trails on "
             f"{len(worse)}; it {tilt}."]
    if strong:
        parts.append(f"Net strengths: {', '.join(strong)}.")
    if weak:
        parts.append(f"Net weaknesses: {', '.join(weak)}.")
    return " ".join(parts)


def render(profile: CompanyProfile, fund: Fundamentals | None) -> None:
    """Draw the grouped ratio cards (or an explanation when ratios do not apply)."""
    section_header("ratios", "Key ratios")
    if profile.is_fund:
        html_block('<div class="card muted">Ratios built from financial statements do not apply here: '
                   f"{esc(no_statements_reason(profile.quote_type))}.</div>")
        return
    if fund is None or not fund.ratios:
        why = "; ".join(fund.errors) if fund and fund.errors else "no statement data"
        html_block(f'<div class="card muted">Ratios unavailable for {esc(profile.symbol)} ({esc(why)}).</div>')
        return
    peers = fund.peers.peers if fund.peers else []
    peer_names = ", ".join(p.symbol for p in peers) or "none"
    cards = {}
    for group in GROUPS:
        rows = "".join(_row(r, peer_names) for r in fund.ratios if r.group == group)
        cards[group] = f'<div class="rgroup"><div class="card-title">{esc(group)}</div>{rows}</div>'

    def stacks(layout: list[list[str]], cls: str) -> str:
        cols = "".join('<div class="rcol">' + "".join(cards[g] for g in col) + "</div>" for col in layout)
        return f'<div class="rgrid {cls}">{cols}</div>'
    html_block(f'<div class="rwrap">{stacks(LAYOUT_3, "rg3")}{stacks(LAYOUT_2, "rg2")}</div>')
    ccy = fund.ctx.fin_ccy if fund.ctx else None
    src = fund.peers.source if fund.peers else "peers unavailable"
    notes = list(fund.ctx.notes if fund.ctx else []) + [f"Data issue: {e}" for e in fund.errors]
    html_block(
        f'<div class="faint" style="margin-top:6px">Peers ({len(peers)}): {esc(peer_names)} — {esc(src)}. '
        "Badges compare with the peer median from Yahoo (valuation: lower = better). "
        f"Values computed from statements in {esc(ccy or 'N/A')}; TTM = trailing twelve months, "
        "sparklines = fiscal years (hover for values and formulas). 5-yr CAGRs need 6 fiscal years; "
        "Yahoo provides about 4, so they are usually N/A."
        + (f"<br>{esc(' '.join(notes))}" if notes else "") + "</div>")
    caption(_summary(profile.symbol, fund.ratios))
