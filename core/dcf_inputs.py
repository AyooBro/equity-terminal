"""Default DCF inputs derived from the company's own statements (pure; no network).

Every default records where it came from (`Setup.sources`) so the UI can show it.
Operating income is the EBIT proxy (Yahoo's "EBIT" row ≈ pre-tax + interest and includes
non-operating items); falls back to EBIT when operating income is missing.
Debt = balance-sheet Total Debt, which in yfinance already includes lease obligations.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from core import dcf
from core.fmt import fmt_pct, is_missing
from core.info_fallback import FALLBACK_SOURCE_KEY
from core.ratio_context import RatioContext
from core.statements import cagr, row, safe_div

RF_FALLBACK = 0.0425        # used only when the live US 10-year yield is unavailable
KD_SPREAD_FALLBACK = 0.015  # cost of debt = rf + 1.5pp when interest expense is not reported
DEFAULT_TAX = 0.21          # US statutory rate when the effective rate is not meaningful
BETA_FALLBACK = 1.0
HIST_YEARS = 3              # fiscal years averaged for margin / capex / D&A defaults


@dataclass(frozen=True)
class Step:
    """One line of the starting-FCFF derivation."""

    label: str
    value: float | None
    note: str = ""


@dataclass
class Setup:
    """Base-case assumptions plus everything needed to explain them."""

    base: dcf.Assumptions | None
    wacc: dcf.WaccBuild | None
    rf: float
    fcff_steps: list[Step] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    hist_labels: list[str] = field(default_factory=list)
    hist_fcff: list[float | None] = field(default_factory=list)
    year_labels: list[str] = field(default_factory=list)
    basis: str = ""                       # "TTM" or "FY2025"
    debt: float | None = None
    cash: float | None = None
    other_claims: float = 0.0             # minority interest + preferred stock
    equity_investments: float = 0.0       # equity-method stakes added back to equity value
    rf_live: bool = True                  # False when RF_FALLBACK was used
    error: str | None = None


def _mean(vals: list[float | None]) -> float | None:
    v = [float(x) for x in vals if not is_missing(x)]
    return sum(v) / len(v) if v else None


def _first(*vals: float | None) -> float | None:
    return next((v for v in vals if v is not None), None)


def _pcts(vals: list[float | None]) -> str:
    return ", ".join(fmt_pct(v, 1) for v in vals if not is_missing(v))


def _annual(ctx: RatioContext) -> pd.DataFrame:
    """Per fiscal year: revenue, operating income, tax rate, D&A, capex (positive), change in WC, FCFF."""
    cols = ctx.inc.columns
    cf = ctx.cf.reindex(columns=cols) if not ctx.cf.empty else pd.DataFrame(columns=cols)
    op = row(ctx.inc, "operating_income").fillna(row(ctx.inc, "ebit"))
    tax = (row(ctx.inc, "tax_provision") / row(ctx.inc, "pretax_income").where(row(ctx.inc, "pretax_income") > 0))
    tax = tax.clip(*dcf.CLAMPS["tax_rate"]).fillna(DEFAULT_TAX)
    # missing D&A / working-capital rows count as 0, exactly as in the starting-FCFF derivation
    da = row(ctx.inc, "d_and_a").fillna(row(cf, "cf_d_and_a").reindex(cols)).fillna(0.0)
    capex = row(cf, "capex").reindex(cols).abs()
    cwc = row(cf, "change_wc").reindex(cols).fillna(0.0)
    nopat = op - op.clip(lower=0) * tax
    df = pd.DataFrame({"revenue": ctx.revenue_annual.reindex(cols), "op": op, "tax": tax, "da": da,
                       "capex": capex, "cwc": cwc})
    df["fcff"] = nopat + da - capex + cwc       # cwc < 0 = cash invested in working capital
    return df


def _ttm_flow(ctx: RatioContext, *keys: str) -> float | None:
    for k in keys:
        v, _ = ctx.ttm(k)
        if v is not None:
            return v
    return None


def build_setup(ctx: RatioContext, info: dict, rf: float | None, exit_multiple: float | None = None,
                exit_source: str = "") -> Setup:
    """Base-case DCF assumptions from history (clamped), the WACC build-up and the FCFF derivation."""
    notes: list[str] = []
    rf_live = rf is not None and rf > 0
    if not rf_live:
        notes.append(f"US 10-year yield unavailable: risk-free rate assumed {fmt_pct(RF_FALLBACK, 2)}.")
        rf = RF_FALLBACK
    rev0, basis = ctx.ttm("revenue")
    op0 = _ttm_flow(ctx, "operating_income", "ebit")
    if rev0 is None or rev0 <= 0:
        return Setup(None, None, rf, notes=notes, error="No positive revenue reported: nothing to project.")
    if op0 is None:
        return Setup(None, None, rf, notes=notes, error="No operating income (EBIT) reported, so free cash flow "
                     "to the firm cannot be derived.")
    if ctx.mcap is None or ctx.mcap <= 0:
        return Setup(None, None, rf, notes=notes, error="Market cap unavailable: cannot weight WACC or "
                     "convert equity value to a share price.")
    src: dict[str, str] = {}
    hist = _annual(ctx)
    recent = hist.tail(HIST_YEARS)
    fy = list(ctx.labels[-HIST_YEARS:])

    # --- tax rate
    prov, pretax = _ttm_flow(ctx, "tax_provision"), _ttm_flow(ctx, "pretax_income")
    eff = safe_div(prov, pretax) if pretax is not None and pretax > 0 else None
    if eff is None:
        tax = DEFAULT_TAX
        src["tax_rate"] = "21% US statutory rate (no positive pre-tax income to measure an effective rate)"
    else:
        tax = dcf.clamp(eff, "tax_rate")
        src["tax_rate"] = (f"Effective {basis} rate {fmt_pct(eff, 1)} (tax provision ÷ pre-tax income)"
                           + (f", clamped to {fmt_pct(tax, 0)}" if tax != eff else ""))

    # --- starting free cash flow to the firm
    da0 = _ttm_flow(ctx, "d_and_a", "cf_d_and_a")
    capex0 = _ttm_flow(ctx, "capex")
    cwc0 = _ttm_flow(ctx, "change_wc")
    tax0 = max(op0, 0.0) * tax
    fcff0 = op0 - tax0 + (da0 or 0.0) - abs(capex0 or 0.0) + (cwc0 or 0.0)
    steps = [Step(f"Operating income (EBIT), {basis}", op0),
             Step(f"− Taxes at {fmt_pct(tax, 1)}", -tax0, "only on positive EBIT"),
             Step("+ Depreciation & amortization", da0, "" if da0 is not None else "not reported: 0"),
             Step("− Capital expenditure", -abs(capex0) if capex0 is not None else None,
                  "" if capex0 is not None else "not reported: 0"),
             Step("± Change in working capital", cwc0,
                  "cash-flow statement; negative = cash tied up, positive = released" if cwc0 is not None
                  else "not reported: 0"),
             Step("= Free cash flow to the firm (FCFF)", fcff0)]

    # --- growth: FY revenue CAGR, clamped, tapering to terminal growth
    tg = min(dcf.DEFAULT_TERMINAL_GROWTH, dcf.max_terminal_growth(rf))
    rev_a = hist["revenue"]
    k = min(HIST_YEARS, len(rev_a) - 1)
    g_hist = cagr(rev_a, k) if k >= 1 else None
    if g_hist is None:
        g1 = dcf.clamp(tg + 0.02, "growth")
        src["growth"] = (f"Not enough revenue history: year 1 set to {fmt_pct(g1, 1)}, tapering to "
                         f"terminal growth")
    else:
        g1 = dcf.clamp(g_hist, "growth")
        src["growth"] = (f"Year 1 = {k}-yr revenue CAGR {fmt_pct(g_hist, 1)} ({ctx.labels[-k - 1]}→{ctx.labels[-1]})"
                         + (f", clamped to {fmt_pct(g1, 0)}" if g1 != g_hist else "")
                         + "; tapers linearly toward terminal growth by year 6")
    src["terminal_growth"] = (f"Default {fmt_pct(dcf.DEFAULT_TERMINAL_GROWTH, 1)}, capped at risk-free − "
                              f"{fmt_pct(dcf.TG_BELOW_RF, 1)} = {fmt_pct(dcf.max_terminal_growth(rf), 2)}")

    # --- margins and reinvestment rates: average of recent fiscal years and the TTM value
    m0 = op0 / rev0
    # the TTM value is a separate observation only when it is truly trailing (else it IS the last FY)
    ttm_obs = basis == "TTM"
    also = f" and {basis}" if ttm_obs else ""
    margins = (recent["op"] / recent["revenue"].where(recent["revenue"] > 0)).tolist()
    m_obs = margins + ([m0] if ttm_obs else [])
    m_avg = _mean(m_obs)
    target = dcf.clamp(m_avg if m_avg is not None else m0, "margin")
    src["target_margin"] = (f"Average operating margin of {', '.join(fy)}{also} ({_pcts(m_obs)})"
                            + (f", clamped to {fmt_pct(target, 0)}" if m_avg is not None and target != m_avg else "")
                            + f"; moves linearly from today's {fmt_pct(m0, 1)} to the target by year 5")
    capex_pct = dcf.clamp(_mean((recent["capex"] / recent["revenue"]).tolist()
                                + ([abs(capex0) / rev0 if capex0 is not None else None] if ttm_obs else []))
                          or 0.0, "capex_pct")
    src["capex_pct"] = f"Average capex ÷ revenue of {', '.join(fy)}{also}"
    da_pct = dcf.clamp(_mean((recent["da"] / recent["revenue"]).tolist()
                             + ([da0 / rev0 if da0 is not None else None] if ttm_obs else [])) or 0.0, "da_pct")
    src["da_pct"] = f"Average D&A ÷ revenue of {', '.join(fy)}{also}"
    ca, cl = ctx.bs_latest("current_assets"), ctx.bs_latest("current_liabilities")
    cash = _first(ctx.bs_latest("cash_sti"), ctx.bs_latest("cash"))
    if ca is None or cl is None:
        nwc_pct = 0.0
        src["nwc_pct"] = "No current assets/liabilities reported: working-capital investment set to 0"
    else:
        nwc = (ca - (cash or 0.0)) - (cl - (ctx.bs_latest("current_debt_lease") or 0.0))
        raw = nwc / rev0
        nwc_pct = dcf.clamp(raw, "nwc_pct")
        src["nwc_pct"] = (f"Operating working capital ÷ revenue = {fmt_pct(raw, 1)} (current assets − cash, minus "
                          "current liabilities − short-term debt); each extra unit of revenue ties up this much"
                          + (f", clamped to {fmt_pct(nwc_pct, 0)}" if nwc_pct != raw else ""))

    # --- WACC
    beta_raw = info.get("beta")
    if is_missing(beta_raw):
        beta = BETA_FALLBACK
        why = ("Yahoo sent only basic data just now, without this stock's beta" if info.get(FALLBACK_SOURCE_KEY)
               else "Yahoo publishes no beta for this stock (often too little history)")
        src["beta"] = (f"{why}: market beta 1.0 "
                       "assumed; the risk card's own weekly beta is not used for WACC")
    else:
        beta = dcf.clamp(float(beta_raw), "beta")
        src["beta"] = f"Yahoo 5-yr monthly beta {float(beta_raw):.2f}" + (
            f", clamped to {beta:.2f} (range 0.6–2.0)" if beta != float(beta_raw) else "")
    debt = ctx.bs_latest("total_debt") or 0.0
    intexp = _ttm_flow(ctx, "interest_expense")
    avg_debt = ctx.bs_avg("total_debt")
    kd_raw = safe_div(abs(intexp), avg_debt) if intexp and avg_debt and avg_debt > 0 else None
    if kd_raw is None:
        kd = dcf.clamp(rf + KD_SPREAD_FALLBACK, "cost_of_debt")
        src["cost_of_debt"] = f"No interest expense reported: risk-free + {fmt_pct(KD_SPREAD_FALLBACK, 1)}"
    else:
        kd = dcf.clamp(kd_raw, "cost_of_debt")
        src["cost_of_debt"] = (f"Interest expense ÷ average total debt = {fmt_pct(kd_raw, 1)}"
                               + (f", clamped to {fmt_pct(kd, 0)}" if kd != kd_raw else ""))
    wb = dcf.build_wacc(rf, beta, dcf.DEFAULT_ERP, kd, tax, ctx.mcap, debt)
    wacc = max(dcf.clamp(wb.wacc, "wacc"), tg + dcf.MIN_WACC_SPREAD)
    src["wacc"] = "CAPM build-up below" + (f"; {fmt_pct(wb.wacc, 1)} adjusted to {fmt_pct(wacc, 1)} (sane range "
                                           "4–20%, ≥ 1pp above terminal growth)" if wacc != wb.wacc else "")
    src["erp"] = f"Default equity risk premium {fmt_pct(dcf.DEFAULT_ERP, 1)}"

    # --- equity bridge
    other = (ctx.bs_latest("minority") or 0.0) + (ctx.bs_latest("preferred") or 0.0)
    eq_inv = max(ctx.bs_latest("equity_investments") or 0.0, 0.0)
    net_debt = debt - (cash or 0.0)
    if exit_multiple:
        src["exit_multiple"] = exit_source or "EV/EBITDA"
    base = dcf.Assumptions(revenue0=rev0, margin0=m0, growth=dcf.taper(g1, tg), target_margin=target,
                           tax_rate=tax, capex_pct=capex_pct, da_pct=da_pct, nwc_pct=nwc_pct, wacc=wacc,
                           terminal_growth=tg, net_debt=net_debt, minority=other, non_operating=eq_inv,
                           exit_multiple=exit_multiple)
    cols = list(ctx.q_inc.columns) + list(ctx.inc.columns) + list(ctx.ttm_inc.columns)
    end = max((pd.Timestamp(c) for c in cols), default=pd.Timestamp.now())
    return Setup(base=base, wacc=wb, rf=rf, fcff_steps=steps, sources=src, notes=notes + list(ctx.notes),
                 hist_labels=list(ctx.labels), hist_fcff=[None if pd.isna(v) else float(v) for v in hist["fcff"]],
                 year_labels=[f"{end.year + t}E" for t in range(1, dcf.YEARS + 1)], basis=basis,
                 debt=debt, cash=cash, other_claims=other, equity_investments=eq_inv, rf_live=rf_live)
