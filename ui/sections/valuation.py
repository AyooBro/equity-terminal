"""Section 7: valuation — DCF, comps and the football field (one fragment, so edits rerun only this section)."""
from __future__ import annotations

import streamlit as st

from core import dcf, football, valuation
from core.data import get_risk_free
from core.dcf_inputs import build_setup
from core.fmt import fmt_price
from core.fundamentals import Fundamentals
from core.models import CompanyProfile
from core.normalize import no_statements_reason
from ui import val_charts
from ui.sections.comps_ui import render_comps
from ui.sections.dcf_ui import render_dcf
from ui.widgets import caption, esc, guarded, html_block, section_header

_CFG = {"displayModeBar": False}


def render(profile: CompanyProfile, fund: Fundamentals | None) -> None:
    """Valuation section (or an explanation when it does not apply)."""
    section_header("valuation", "Valuation")
    if profile.is_fund:
        why = ("a fund's value is the market value of its holdings (net asset value), not discounted cash flows "
               "of its own" if profile.quote_type in ("ETF", "MUTUALFUND") else no_statements_reason(profile.quote_type))
        html_block(f'<div class="card muted">DCF and comparable-company valuation do not apply here: {esc(why)}.</div>')
        return
    if fund is None or fund.ctx is None or fund.ctx.mcap is None:
        why = "; ".join(fund.errors) if fund and fund.errors else "no statement or market-cap data"
        html_block(f'<div class="card muted">Valuation unavailable for {esc(profile.symbol)} ({esc(why)}).</div>')
        return
    rf = get_risk_free()
    _body(profile, fund, rf.value)


@st.fragment
def _body(profile: CompanyProfile, fund: Fundamentals, rf: float | None) -> None:
    guarded("Valuation", _draw, profile, fund, rf)


def _draw(profile: CompanyProfile, fund: Fundamentals, rf: float | None) -> None:
    ctx, sym = fund.ctx, profile.symbol
    auto = fund.peers.peers if fund.peers else []
    em, em_src = valuation.exit_multiple(auto, fund.ratios)
    setup = build_setup(ctx, fund.info, rf, em, em_src)

    html_block('<div class="sub-h">Discounted cash flow (free cash flow to the firm)</div>')
    if profile.is_financial:   # no DCF at all: a value next to this warning would still be read as a verdict
        html_block('<div class="warn">⚠ Banks and insurers: free cash flow to the firm is not meaningful (debt and '
                   "deposits are raw material, not financing; insurers' float is an operating liability), so no "
                   "FCFF DCF is shown. Lean on the P/E, P/B and P/S comps below.</div>")
        a = None
    else:
        a = render_dcf(profile, setup, ctx.mcap, ctx.fin_ccy)

    html_block('<div class="sub-h">Comparable companies</div>')
    subject = valuation.subject_metrics(ctx, fund.info, profile.price, profile.is_financial)
    implied = render_comps(profile, auto, fund.peers.source if fund.peers else "peers unavailable",
                           valuation.subject_values(fund.ratios, fund.info), subject)

    html_block('<div class="sub-h">Football field</div>')
    rng = valuation.dcf_range(a, ctx.mcap, profile.price, dcf.max_terminal_growth(setup.rf)) if a is not None else None
    dcf_left_out = a is not None and rng is None   # n/m DCF (negative equity somewhere in the range): no bar
    bars = football.build(rng, implied, fund.info, profile.low_52w, profile.high_52w,
                          is_financial=profile.is_financial)
    if not bars:
        html_block('<div class="card muted">No valuation ranges available.</div>')
        return
    st.plotly_chart(val_charts.football_field(bars, price=profile.price, currency=profile.currency,
                                              title=f"{sym} · Fair-value ranges vs current price ({profile.currency})"),
                    width="stretch", config=_CFG)
    shown = football.BANK_METHODS if profile.is_financial else football.FIELD_METHODS
    dropped = [i.label for i in implied if i.key in shown and i.ok and i.mid is not None and i.mid <= 0]
    caption(_ff_caption(bars, profile.price, profile.currency, dropped)
            + (" DCF left out: its fair value is not meaningful (negative equity or long-run cash flow) at or around "
               "these drivers."
               if dcf_left_out else ""))


def _ff_caption(bars: list[football.Bar], price: float | None, ccy: str | None,
                dropped: list[str] | None = None) -> str:
    """Where the price sits relative to the valuation midpoints. `dropped`: comps methods whose midpoint is not
    positive (debt above the implied enterprise value); they are named, never silently left out."""
    mids = [b for b in bars if b.mid is not None]
    if not price or not mids:
        return "Bars show low–high fair-value ranges; the dashed line is today's price."
    above = [b.label for b in mids if b.mid > price]
    below = [b.label for b in mids if b.mid <= price]
    if dropped:
        return (f"Midpoints above today's {fmt_price(price, ccy)}: {', '.join(above) or 'none'}; at or below: "
                f"{', '.join(below) or 'none'}. {', '.join(dropped)} comps point to no value left for shareholders "
                "(net debt exceeds the implied enterprise value).")
    if not below:
        return f"Every method's midpoint is above today's {fmt_price(price, ccy)}: the range points to upside."
    if not above:
        return f"Every method's midpoint is below today's {fmt_price(price, ccy)}: the range points to downside."
    return (f"Midpoints above today's {fmt_price(price, ccy)}: {', '.join(above)}; at or below: {', '.join(below)}. "
            "Bars show low–high ranges, ticks the midpoints.")
