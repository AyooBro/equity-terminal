"""HTML tables for the DCF block: FCFF derivation, WACC build-up, projection, default sources."""
from __future__ import annotations

from core import dcf
from core.dcf_inputs import Setup
from core.fmt import fmt_big, fmt_pct, is_missing
from ui.widgets import esc

_SOURCE_LABELS = [("growth", "Revenue growth"), ("target_margin", "Operating margin"), ("tax_rate", "Tax rate"),
                  ("capex_pct", "Capex % of sales"), ("da_pct", "D&A % of sales"), ("nwc_pct", "Working capital"),
                  ("wacc", "WACC"), ("beta", "Beta"), ("cost_of_debt", "Cost of debt"), ("erp", "Equity risk premium"),
                  ("terminal_growth", "Terminal growth"), ("exit_multiple", "Exit multiple")]


def _table(head: list[str], rows: list[str], cls: str = "") -> str:
    th = "".join(f"<th>{esc(h)}</th>" for h in head)
    return (f'<div class="stmt-wrap {cls}"><table class="stmt"><thead><tr>{th}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def derivation_html(setup: Setup, ccy: str | None) -> str:
    """Starting FCFF: EBIT × (1 − t) + D&A − capex − ΔNWC (latest twelve months)."""
    rows = []
    for st in setup.fcff_steps:
        cls = ' class="key"' if st.label.startswith("=") or st.label.startswith("Operating") else ""
        note = f' <span class="faint">({esc(st.note)})</span>' if st.note else ""
        rows.append(f"<tr{cls}><td>{esc(st.label)}{note}</td><td>{esc(fmt_big(st.value, decimals=2))}</td></tr>")
    return (f'<div class="card"><div class="card-title">Starting free cash flow ({esc(setup.basis)}, '
            f'{esc(ccy or "")})</div>' + _table(["Item", "Value"], rows, "vt") + "</div>")


def wacc_html(setup: Setup, wacc_used: float) -> str:
    """CAPM cost of equity, after-tax cost of debt, market-value weights."""
    w = setup.wacc
    if w is None:
        return ""
    src = setup.sources
    lines = [
        ("Risk-free rate (US 10Y)", fmt_pct(w.rf, 2), "live ^TNX yield" if setup.rf_live else "fallback: ^TNX unavailable"),
        ("× Beta", f"{w.beta:.2f}", src.get("beta", "")),
        ("× Equity risk premium", fmt_pct(w.erp, 1), "default"),
        ("= Cost of equity", fmt_pct(w.cost_of_equity, 2), "rf + β × ERP"),
        ("Cost of debt (pre-tax)", fmt_pct(w.cost_of_debt, 2), src.get("cost_of_debt", "")),
        ("After-tax cost of debt", fmt_pct(w.cost_of_debt * (1 - w.tax_rate), 2), f"× (1 − {fmt_pct(w.tax_rate, 1)})"),
        ("Equity weight E/(D+E)", fmt_pct(w.equity_weight, 1), "market cap"),
        ("Debt weight D/(D+E)", fmt_pct(w.debt_weight, 1), "total debt incl. leases"),
        ("= WACC (computed)", fmt_pct(w.wacc, 2), ""),
        ("WACC used in the model", fmt_pct(wacc_used, 2), "edit above"),
    ]
    rows = [f'<tr{" class=key" if lab.startswith("=") or lab.startswith("WACC") else ""}><td>{esc(lab)}'
            + (f' <span class="faint">({esc(note)})</span>' if note else "") + f"</td><td>{esc(val)}</td></tr>"
            for lab, val, note in lines]
    return '<div class="card"><div class="card-title">WACC build-up</div>' + _table(["Component", "Value"], rows, "vt") + "</div>"


def projection_html(res: dcf.Result, labels: list[str], basis_rev: float, ccy: str | None) -> str:
    """Year-by-year projection table (money in compact units)."""
    ys = res.years
    head = ["", "Base"] + labels
    def money(vals: list[float | None]) -> str:
        return "".join(f"<td>{esc(fmt_big(v, decimals=1))}</td>" for v in vals)
    def pct(vals: list[float]) -> str:
        return "".join(f"<td>{esc(fmt_pct(v, 1))}</td>" for v in vals)
    rows = [
        f"<tr class=key><td>Revenue</td><td>{esc(fmt_big(basis_rev, decimals=1))}</td>{money([y.revenue for y in ys])}</tr>",
        f"<tr><td>Revenue growth</td><td></td>{pct([y.growth for y in ys])}</tr>",
        f"<tr><td>Operating margin</td><td></td>{pct([y.margin for y in ys])}</tr>",
        f"<tr><td>EBIT</td><td></td>{money([y.ebit for y in ys])}</tr>",
        f"<tr><td>− Taxes</td><td></td>{money([-y.tax for y in ys])}</tr>",
        f"<tr><td>+ D&amp;A</td><td></td>{money([y.da for y in ys])}</tr>",
        f"<tr><td>− Capex</td><td></td>{money([-y.capex for y in ys])}</tr>",
        f"<tr><td>− Increase in NWC</td><td></td>{money([-y.d_nwc for y in ys])}</tr>",
        f"<tr class=key><td>= FCFF</td><td></td>{money([y.fcff for y in ys])}</tr>",
        f"<tr><td>Discount factor</td><td></td>{''.join(f'<td>{y.discount:.3f}</td>' for y in ys)}</tr>",
        f"<tr class=key><td>PV of FCFF</td><td></td>{money([y.pv for y in ys])}</tr>",
    ]
    return (f'<div class="card"><div class="card-title">Projection ({esc(ccy or "")}; base = latest twelve months)'
            "</div>" + _table(head, rows) + "</div>")


def sources_html(setup: Setup) -> str:
    """Where every default came from."""
    rows = [f"<tr><td>{esc(lab)}</td><td class='txt'>{esc(setup.sources[k])}</td></tr>"
            for k, lab in _SOURCE_LABELS if k in setup.sources]
    return _table(["Assumption", "Default comes from"], rows, "vt")


def exit_line(res: dcf.Result, a: dcf.Assumptions) -> str:
    """One-sentence exit-multiple cross-check."""
    if res.implied_exit_multiple is None:
        return "Exit-multiple cross-check unavailable (year-5 EBITDA is not positive)."
    txt = f"The Gordon terminal value equals {res.implied_exit_multiple:.1f}x year-5 EBITDA."
    if a.exit_multiple and res.exit_equity is not None and res.equity and res.equity > 0:
        g = res.exit_implied_growth
        txt += (f" At a {a.exit_multiple:.1f}x exit multiple instead, equity value would be "
                f"{fmt_big(res.exit_equity, decimals=1)} ({res.exit_equity / res.equity - 1:+.0%} vs Gordon), "
                f"implying {fmt_pct(g, 1) if not is_missing(g) else 'N/A'} perpetual growth.")
    return txt
