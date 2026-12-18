"""Section 1: macro bar (S&P 500, Nasdaq, VIX, US 10Y, dollar index)."""
from __future__ import annotations

from core.data import get_macro
from core.fmt import fmt_num, fmt_pct, is_missing
from core.models import MacroQuote
from ui import theme
from ui.widgets import esc, html_block, skeleton


def _cell(q: MacroQuote) -> str:
    if q.error or is_missing(q.last):
        return (f'<div class="macro-cell" title="{esc(q.error or "no data")}">'
                f'<div class="macro-label">{esc(q.label)}</div>'
                f'<span class="macro-value">N/A</span></div>')
    ref = q.change_pct
    color = theme.signed_color(ref)
    if q.kind == "yield":
        value = f"{q.last:.3f}%"
        bp = q.change * 100 if not is_missing(q.change) else None   # 1 pct-point = 100 bp
        chg = f"{bp:+.1f} bp" if bp is not None else "N/A"
        tip = f"{q.symbol}: yield in percent; change in basis points vs prior close"
    else:
        value = fmt_num(q.last, 2)
        chg = fmt_pct(q.change_pct, 2, signed=True)
        tip = f"{q.symbol}: last close vs prior close"
    as_of = q.as_of.strftime("%Y-%m-%d") if q.as_of is not None else ""
    return (f'<div class="macro-cell" title="{esc(tip)} · {esc(as_of)}">'
            f'<div class="macro-label">{esc(q.label)}</div>'
            f'<span class="macro-value">{esc(value)}</span>'
            f'<span class="macro-chg" style="color:{color}">{theme.arrow(ref)} {esc(chg)}</span></div>')


def render() -> None:
    """Draw the macro strip; degrades to N/A cells if Yahoo is unavailable."""
    res = get_macro()
    if not res.ok or res.value is None:
        html_block(skeleton(44))
        html_block(f'<div class="faint">Macro data unavailable right now ({esc(res.error)}).</div>')
        return
    quotes, _fetched = res.value
    html_block('<div class="macro-bar">' + "".join(_cell(q) for q in quotes) + "</div>")
