"""DCF block of the valuation section: scenario toggle, editable drivers, outputs, charts, tables."""
from __future__ import annotations

from dataclasses import replace

import streamlit as st

from core import dcf, dcf_grid, valuation
from core.dcf_inputs import Setup
from core.fmt import fmt_big, fmt_pct, fmt_price
from core.models import CompanyProfile
from ui import dcf_tables, theme, val_charts
from ui.widgets import caption, esc, html_block, kv

_CFG = {"displayModeBar": False}
FAR_FROM_MARKET = 1.0     # |upside| above 100%: flag the inputs, not the market
VERDICT_COLORS = {"undervalued": theme.GREEN, "overvalued": theme.RED, "fairly valued": theme.MUTED}
LIMITATIONS = ("Model limitations: a DCF is only as good as its inputs (garbage in, garbage out). Small changes "
               "in WACC and terminal growth move the value a lot{see}. Defaults are mechanical "
               "extrapolations of the company's recent history, not forecasts, and ignore cyclicality, "
               "one-offs, dilution and off-balance-sheet items. Not investment advice.")


def _pct_input(col, label: str, key: str, default: float, lo: float, hi: float, help_: str) -> float:
    """Percent number input on the 0.1 grid of `valuation.pct_grid` (bounds rounded inward, default clamped
    into them, so Streamlit never raises; the same rounding the summary uses via `default_assumptions`)."""
    lo_p, hi_p, val = valuation.pct_grid(default, lo, hi)
    with col:
        v = st.number_input(label, min_value=lo_p, max_value=hi_p, value=val, step=0.5, format="%.1f", key=key,
                            help=help_, persist_state="session")   # survives a visit to Compare
    return float(v) / 100.0


def _reset_counter(sym: str, scen: str) -> int:
    """Widget keys embed this counter; 'Reset' bumps it so every input is recreated with its default."""
    return int(st.session_state.get(f"dcf:{sym}:{scen}:resets", 0))


def _bump(sym: str, scen: str) -> None:
    st.session_state[f"dcf:{sym}:{scen}:resets"] = _reset_counter(sym, scen) + 1


def _inputs(sym: str, setup: Setup, preset: dcf.Assumptions, scen: str) -> dcf.Assumptions:
    """Editable drivers, keyed per ticker and scenario so each scenario keeps its own edits."""
    k = f"dcf:{sym}:{scen}:{_reset_counter(sym, scen)}:"
    src, tg_max = setup.sources, dcf.max_terminal_growth(setup.rf)
    b = valuation.INPUT_BOUNDS
    html_block('<div class="faint">Revenue growth per year (%)</div>')
    cols = st.columns(dcf.YEARS)
    growth = tuple(_pct_input(cols[i], setup.year_labels[i], f"{k}g{i}", g, *b["growth"], src.get("growth", ""))
                   for i, g in enumerate(preset.growth))
    c = st.columns(5)
    margin = _pct_input(c[0], "Operating margin, yr 5 (%)", f"{k}m", preset.target_margin, *b["target_margin"],
                        src.get("target_margin", ""))
    tax = _pct_input(c[1], "Tax rate (%)", f"{k}tax", preset.tax_rate, *b["tax_rate"], src.get("tax_rate", ""))
    capex = _pct_input(c[2], "Capex % of sales", f"{k}capex", preset.capex_pct, *b["capex_pct"],
                       src.get("capex_pct", ""))
    wacc = _pct_input(c[3], "WACC (%)", f"{k}wacc", preset.wacc, *b["wacc"], "Default: " + src.get("wacc", ""))
    tg = _pct_input(c[4], "Terminal growth (%)", f"{k}tg", preset.terminal_growth, b["terminal_growth"][0], tg_max,
                    src.get("terminal_growth", "") + f". Maximum {tg_max * 100:.1f}% (risk-free − 0.5pp).")
    with st.expander("More drivers: D&A, working capital, exit multiple"):
        d = st.columns(3)
        da = _pct_input(d[0], "D&A % of sales", f"{k}da", preset.da_pct, *b["da_pct"], src.get("da_pct", ""))
        nwc = _pct_input(d[1], "Working capital % of added revenue", f"{k}nwc", preset.nwc_pct, *b["nwc_pct"],
                         src.get("nwc_pct", ""))
        with d[2]:
            em = st.number_input("Exit EV/EBITDA (x, cross-check)", min_value=0.0, max_value=valuation.EXIT_INPUT_MAX,
                                 value=float(preset.exit_multiple or 0.0), step=0.5, format="%.1f",
                                 key=f"{k}exit", persist_state="session",
                                 help=src.get("exit_multiple", "No EV/EBITDA available"))
    return replace(preset, growth=growth, target_margin=margin, tax_rate=tax, capex_pct=capex, wacc=wacc,
                   terminal_growth=tg, da_pct=da, nwc_pct=nwc, exit_multiple=em or None)


def _kpis(res: dcf.Result, fair: float | None, profile: CompanyProfile, ccy: str | None) -> None:
    price, qccy = profile.price, profile.currency
    up = dcf.upside(fair, price)
    verdict = dcf.verdict(fair, price)
    up_html = (f'<span style="color:{theme.signed_color(up)}">{theme.arrow(up)} {esc(fmt_pct(up, 1, signed=True))}</span>'
               if up is not None and fair and fair > 0 else "n/m")
    v_col = VERDICT_COLORS.get(verdict or "", theme.MUTED)
    v_mark = {"undervalued": theme.UP_ARROW, "overvalued": theme.DOWN_ARROW}.get(verdict or "", "•")
    cells = [
        kv("Fair value / share", fmt_price(fair, qccy) if fair and fair > 0 else "n/m",
           "Equity value ÷ market cap × current price (same share basis as the quote)"),
        kv("Current price", fmt_price(price, qccy)),
        f'<div class="kv"><span class="kv-k">Upside / downside</span><span class="kv-v">{up_html}</span></div>',
        f'<div class="kv" title="Margin of safety ±{dcf.MARGIN_OF_SAFETY:.0%}: inside the band = fairly valued">'
        f'<span class="kv-k">Verdict</span><span class="kv-v" style="color:{v_col}">'
        f'{v_mark} {esc(verdict or "n/m")}</span></div>',
        kv("Enterprise value", f"{fmt_big(res.ev)} {ccy or ''}", "PV of 5-yr FCFF + PV of terminal value"),
        kv("Equity value", f"{fmt_big(res.equity)} {ccy or ''}", "EV − net debt − minority interest/preferred"),
        kv("TV % of EV", fmt_pct(res.tv_share, 0) if res.tv_share is not None else "n/m",
           f"Present value of the terminal value as a share of enterprise value; warn above {dcf.TV_SHARE_WARN:.0%}"),
    ]
    html_block('<div class="vkpi">' + "".join(cells) + "</div>")
    warnings = list(res.warnings)
    if up is not None and fair and fair > 0 and abs(up) > FAR_FROM_MARKET:
        warnings.append(f"The model is {abs(up):.0%} away from the market price: check the drivers (WACC, margin, "
                        "growth) before reading anything into it.")
    for w in warnings:
        html_block(f'<div class="warn">⚠ {esc(w)}</div>')


def _tg_columns(tg: float, cap: float) -> tuple[list[float], int]:
    """Terminal-growth columns ±1pp around the input, shifted down so none exceeds the hard cap."""
    cols = dcf_grid.steps(tg, 0.005)
    over = max(cols[-1] - cap, 0.0)
    cols = [round(g - over, 6) for g in cols]
    base = min(range(len(cols)), key=lambda i: abs(cols[i] - tg))
    return cols, base


def _heatmaps(a: dcf.Assumptions, sym: str, profile: CompanyProfile, mcap: float, rf: float) -> bool:
    """Both sensitivity heatmaps; False (and a note instead) when every cell is a negative equity value."""
    price, qccy = profile.price, profile.currency
    to_px = lambda grid: [[dcf.per_share(v, mcap, price) for v in line] for line in grid]  # noqa: E731
    waccs = dcf_grid.steps(a.wacc, 0.01)
    tgs, tg_base = _tg_columns(a.terminal_growth, dcf.max_terminal_growth(rf))
    shifts, margins = dcf_grid.steps(0.0, 0.02), dcf_grid.steps(a.target_margin, 0.02)
    g1, g2 = to_px(dcf_grid.wacc_tg_grid(a, waccs, tgs)), to_px(dcf_grid.growth_margin_grid(a, shifts, margins))
    if all(v is None or v <= 0 for line in g1 + g2 for v in line):
        html_block('<div class="card muted">Sensitivity heatmaps not shown: every combination gives a negative '
                   "equity value (terminal cash flow is negative), so the fair value is not meaningful.</div>")
        return False
    h1, h2 = st.columns(2)
    with h1:
        st.plotly_chart(val_charts.sens_heatmap(
            g1, [f"{w:.1%}" for w in waccs], [f"{g:.1%}" for g in tgs],
            price=price, currency=qccy, title=f"{sym} · Fair value: WACC vs terminal growth",
            x_title="Terminal growth", y_title="WACC", base=(2, tg_base)), width="stretch", config=_CFG)
        caption("Green ▲ = above today's price, red ▼ = below; amber box = current inputs. "
                "Value rises toward the top-right (lower WACC, higher growth).")
    with h2:
        st.plotly_chart(val_charts.sens_heatmap(
            g2, [f"{s * 100:+.0f}pp" for s in shifts],
            [f"{m:.1%}" for m in margins], price=price, currency=qccy,
            title=f"{sym} · Fair value: revenue growth vs operating margin", x_title="Operating margin (yr 5)",
            y_title="Growth shift (all years)", base=(2, 2)), width="stretch", config=_CFG)
        caption("Rows shift every year's revenue growth; columns set the year-5 operating margin. "
                "Shows how much of the value depends on execution.")
    return True


def render_dcf(profile: CompanyProfile, setup: Setup, mcap: float, fin_ccy: str | None) -> dcf.Assumptions | None:
    """Draw the DCF block; returns the assumptions in use (None when the model cannot run)."""
    sym = profile.symbol
    if setup.base is None:
        html_block(f'<div class="card muted">DCF unavailable for {esc(sym)}: {esc(setup.error)}</div>')
        return None
    top = st.columns([3, 1, 2])
    with top[0]:
        scen = st.radio("Scenario", list(dcf.SCENARIOS), index=1, horizontal=True, key=f"dcf:{sym}:scen",
                        help="Bear/Bull shift growth by ±max(3pp, 25%), year-5 margin by ±max(2pp, 15%), "
                             "WACC by ∓1pp and terminal growth by ±0.5pp around the base case.")
    with top[1]:
        st.button("Reset to defaults", key=f"dcf:{sym}:reset:{scen}", on_click=_bump, args=(sym, scen),
                  help="Restore this scenario's default drivers")
    preset = valuation.default_assumptions(setup, scen)   # same grid-rounded drivers the summary quotes
    a = _inputs(sym, setup, preset, scen)
    res = dcf.run(a)
    if res.error:
        html_block(f'<div class="warn">⚠ {esc(res.error)}</div>')
        return None
    fair = dcf.per_share(res.equity, mcap, profile.price) if res.meaningful else None   # None -> n/m everywhere
    _kpis(res, fair, profile, fin_ccy)

    c1, c2 = st.columns(2)
    with c1:
        last = setup.year_labels[-1]
        items = [(f"PV FCFF<br>{setup.year_labels[0][2:-1]}–{last[2:-1]}", res.pv_fcff, "relative"),
                 ("PV of<br>terminal", res.pv_tv, "relative"), ("EV", res.ev, "total"),
                 ("Net debt" if a.net_debt >= 0 else "Net cash", -a.net_debt, "relative")]
        if a.minority:
            items.append(("Minority/<br>preferred", -a.minority, "relative"))
        if a.non_operating:
            items.append(("Equity<br>stakes", a.non_operating, "relative"))
        items.append(("Equity", res.equity, "total"))
        st.plotly_chart(val_charts.bridge(items, title=f"{sym} · DCF bridge to equity value ({fin_ccy})",
                                          currency=fin_ccy), width="stretch", config=_CFG)
        tv_txt = (f"Terminal value is {fmt_pct(res.tv_share, 0)} of enterprise value"
                  if res.tv_share is not None else "Terminal value is negative, so the bridge is not meaningful")
        nd_txt = (f"net cash adds {fmt_big(-a.net_debt)}" if a.net_debt < 0
                  else f"net debt takes away {fmt_big(a.net_debt)}")
        caption(f"{tv_txt}; {nd_txt} {fin_ccy or ''} on the way to equity value.")
    with c2:
        st.plotly_chart(val_charts.fcf_bars(setup.hist_labels, setup.hist_fcff, setup.year_labels,
                                            [y.fcff for y in res.years], [y.pv for y in res.years],
                                            title=f"{sym} · Free cash flow to the firm ({fin_ccy})",
                                            currency=fin_ccy, height=320),   # same height as the bridge
                        width="stretch", config=_CFG)
        caption(f"Projected FCFF goes from {fmt_big(res.years[0].fcff)} to {fmt_big(res.years[-1].fcff)} "
                f"{fin_ccy or ''}; the dotted line is what each year is worth today at {fmt_pct(a.wacc, 1)} WACC.")
    shown = _heatmaps(a, sym, profile, mcap, setup.rf)
    html_block('<div class="vgrid">' + dcf_tables.derivation_html(setup, fin_ccy)
               + dcf_tables.wacc_html(setup, a.wacc) + "</div>")
    html_block(dcf_tables.projection_html(res, setup.year_labels, a.revenue0, fin_ccy))
    html_block(f'<div class="faint" style="margin:6px 0">{esc(dcf_tables.exit_line(res, a))} '
               "Discounting at year end; tax only on positive EBIT; terminal year capex ≥ D&A.</div>")
    with st.expander("Where the defaults come from"):
        html_block(dcf_tables.sources_html(setup))
        for n in setup.notes:
            html_block(f'<div class="faint">{esc(n)}</div>')
    see = " — see the heatmaps" if shown else ""
    html_block(f'<div class="warn" style="border-color:{theme.GRAY}">{esc(LIMITATIONS.format(see=see))}</div>')
    return a
