"""Ratio engine: valuation, profitability, financial health, efficiency (pure; no network).

Headline values use trailing-twelve-month flows (Yahoo 'trailing' statements, else the
sum of the last 4 quarters, else the latest fiscal year) and the latest balance sheet;
"average" balances are the mean of the latest and ~1-year-earlier balance sheets.
Sparklines are fiscal-year values. Growth, dividends and peer badges: core/ratios_extra.py.
"""
from __future__ import annotations

import pandas as pd

from core.fmt import is_missing
from core.models import Ratio
from core.ratio_context import RatioContext, quote_major
from core.statements import avg_series, div_series, row, safe_div

GROUPS = ["Valuation", "Profitability", "Growth", "Financial health", "Efficiency", "Dividends"]
NM_BANK = "n/m for banks/insurers"
NM_XCCY = "n/m: quote and statement currencies differ"   # Yahoo's estimate currency is ambiguous then (as comps)
DEFAULT_TAX_RATE = 0.21


def _hist(s: pd.Series | None, ctx: RatioContext) -> list[float | None]:
    """Align a per-fiscal-year series to the income-statement columns (None where missing)."""
    if s is None or len(s) == 0:
        return []
    s = s.reindex(ctx.inc.columns)
    return [None if pd.isna(v) else float(v) for v in s.tolist()]


def _pos(v: float | None) -> float | None:
    return v if v is not None and v > 0 else None


def _ratio(ctx: RatioContext, key: str, label: str, group: str, value: float | None, *, kind: str = "x",
           hist: pd.Series | None = None, hib: bool | None = None, formula: str = "", basis: str = "",
           note: str | None = None, peer_basis: str = "same") -> Ratio:
    return Ratio(key=key, label=label, group=group, value=value, kind=kind, history=_hist(hist, ctx),
                 history_labels=ctx.labels, higher_is_better=hib, formula=formula, basis=basis,
                 note=note, peer_basis=peer_basis)


def ebitda_ttm(ctx: RatioContext) -> tuple[float | None, str]:
    """Yahoo 'Normalized EBITDA' (no plain EBITDA row exists), else EBIT + D&A."""
    v, basis = ctx.ttm("ebitda")
    if v is not None:
        return v, basis
    ebit, basis = ctx.ttm("ebit")
    da, _ = ctx.ttm("d_and_a")
    return (ebit + da, basis) if ebit is not None and da is not None else (None, basis)


def ebitda_annual(ctx: RatioContext) -> pd.Series:
    """Fiscal-year EBITDA (Yahoo's row, else EBIT + D&A)."""
    e = row(ctx.inc, "ebitda")
    alt = row(ctx.inc, "ebit") + row(ctx.inc, "d_and_a")
    return e.fillna(alt)


def ev_now(ctx: RatioContext) -> float | None:
    """Enterprise value = market cap + total debt - cash & short-term investments (latest BS)."""
    debt, cash = ctx.bs_latest("total_debt"), ctx.bs_latest("cash_sti")
    if ctx.mcap is None or debt is None:
        return None
    return ctx.mcap + debt - (cash or 0.0)


def cross_currency(ctx: RatioContext) -> bool:
    """Quote (major unit) and financial-statement currencies differ, e.g. BP.L quoted in GBp, reporting in USD."""
    major = quote_major(ctx.quote_ccy)[0]
    return bool(major and ctx.fin_ccy) and major.upper() != str(ctx.fin_ccy).upper()


def ev_hist(ctx: RatioContext) -> pd.Series:
    """Fiscal-year enterprise values (FY market cap + debt − cash), aligned to the income-statement columns."""
    debt = row(ctx.bal, "total_debt").reindex(ctx.inc.columns)
    cash = row(ctx.bal, "cash_sti").reindex(ctx.inc.columns).fillna(0.0)
    return ctx.mcap_hist.reindex(ctx.inc.columns) + debt - cash


def valuation(ctx: RatioContext, info: dict) -> list[Ratio]:
    """P/E, forward P/E, PEG, P/S, P/B, EV/EBITDA, EV/Sales. Forward P/E and PEG (Yahoo estimates) are n/m
    across currencies, matching the comps exclusion."""
    g = "Valuation"
    ni, b_ni = ctx.ttm("net_income")
    rev, b_rev = ctx.ttm("revenue")
    eq = ctx.bs_latest("equity")
    ebitda, b_e = ebitda_ttm(ctx)
    ev = None if ctx.is_financial else ev_now(ctx)
    mh = ctx.mcap_hist
    ni_a, eq_a = row(ctx.inc, "net_income"), row(ctx.bal, "equity").reindex(ctx.inc.columns)
    fwd, peg = _num(info.get("forwardPE")), _num(info.get("pegRatio"))
    xccy = cross_currency(ctx)
    fwd_note = NM_XCCY if xccy and fwd is not None else ("n/m: negative forward EPS" if fwd is not None
                                                          and fwd <= 0 else None)
    if xccy:
        fwd, peg = None, None
    out = [
        _ratio(ctx, "pe", "P/E (TTM)", g, safe_div(ctx.mcap, _pos(ni)), basis=b_ni, hib=False,
               hist=div_series(mh, ni_a.where(ni_a > 0)),
               formula="Market cap ÷ net income to common, TTM (= price ÷ diluted EPS)",
               note="n/m: net loss" if ni is not None and ni <= 0 else None),
        _ratio(ctx, "fwd_pe", "Forward P/E", g, _pos(fwd), basis="Yahoo est.", hib=False,
               formula="Price ÷ next-fiscal-year consensus EPS (Yahoo forwardPE); n/m when the quote and statement "
                       "currencies differ, since Yahoo's estimate currency is then ambiguous", note=fwd_note),
        _ratio(ctx, "peg", "PEG", g, _pos(peg), basis="Yahoo", hib=False,
               formula="P/E ÷ expected 5-yr EPS growth (Yahoo pegRatio)",
               note=NM_XCCY if xccy and info.get("pegRatio") is not None else None),
        _ratio(ctx, "ps", "P/S (TTM)", g, safe_div(ctx.mcap, _pos(rev)), basis=b_rev, hib=False,
               hist=div_series(mh, ctx.revenue_annual.where(ctx.revenue_annual > 0)),
               formula="Market cap ÷ revenue, TTM"),
        _ratio(ctx, "pb", "P/B", g, safe_div(ctx.mcap, _pos(eq)), basis="latest BS", hib=False,
               hist=div_series(mh, eq_a.where(eq_a > 0)), formula="Market cap ÷ shareholders' equity (book)",
               note="n/m: negative equity" if eq is not None and eq <= 0 else None),
    ]
    ev_note = NM_BANK if ctx.is_financial else (
        "n/m: cash exceeds market cap plus debt" if ev is not None and ev <= 0 else None)
    ebitda_a = ebitda_annual(ctx)
    out.append(_ratio(ctx, "ev_ebitda", "EV/EBITDA", g, safe_div(_pos(ev), _pos(ebitda)), basis=b_e, hib=False,
                      hist=None if ctx.is_financial else div_series(ev_hist(ctx), ebitda_a.where(ebitda_a > 0)),
                      formula="(Market cap + total debt − cash & ST investments) ÷ EBITDA (TTM)",
                      note=ev_note or ("n/m: negative EBITDA" if ebitda is not None and ebitda <= 0 else None)))
    out.append(_ratio(ctx, "ev_sales", "EV/Sales", g, safe_div(_pos(ev), _pos(rev)), basis=b_rev, hib=False,
                      hist=None if ctx.is_financial else div_series(ev_hist(ctx), ctx.revenue_annual),
                      formula="Enterprise value ÷ revenue (TTM)", note=ev_note))
    if ctx.mcap is None:
        for r in out[:1] + out[3:]:
            r.note = r.note or (ctx.notes[0] if ctx.notes else "Market cap unavailable")
    return out


def profitability(ctx: RatioContext) -> list[Ratio]:
    """Gross / operating / net margins (TTM), and ROE, ROIC and ROA on average balances."""
    g = "Profitability"
    rev, b_rev = ctx.ttm("revenue")
    rev_a = ctx.revenue_annual
    gp, _ = ctx.ttm("gross_profit")
    op, b_op = ctx.ttm("operating_income")
    ni, b_ni = ctx.ttm("net_income")
    ni_a = row(ctx.inc, "net_income")
    eq_avg, ta_avg, ic_avg = ctx.bs_avg("equity"), ctx.bs_avg("total_assets"), ctx.bs_avg("invested_capital")
    ebit, _ = ctx.ttm("ebit")
    ebit = ebit if ebit is not None else op
    tax = _tax_rate(*[ctx.ttm(k)[0] for k in ("tax_provision", "pretax_income")])
    eq_a = avg_series(row(ctx.bal, "equity")).reindex(ctx.inc.columns)
    ic_a = avg_series(row(ctx.bal, "invested_capital")).reindex(ctx.inc.columns)
    ta_a = avg_series(row(ctx.bal, "total_assets")).reindex(ctx.inc.columns)
    ebit_a = row(ctx.inc, "ebit").fillna(row(ctx.inc, "operating_income"))
    tax_a = (row(ctx.inc, "tax_provision") / row(ctx.inc, "pretax_income")).clip(0, 0.5).fillna(DEFAULT_TAX_RATE)
    bank = NM_BANK if ctx.is_financial else None
    return [
        _ratio(ctx, "gross_margin", "Gross margin", g, None if bank else safe_div(gp, _pos(rev)), kind="pct",
               hist=None if bank else div_series(row(ctx.inc, "gross_profit"), rev_a), hib=True, basis=b_rev,
               formula="Gross profit ÷ revenue", note=bank or (None if gp is not None else "No gross profit reported")),
        _ratio(ctx, "op_margin", "Operating margin", g, safe_div(op, _pos(rev)), kind="pct", basis=b_op,
               hist=div_series(row(ctx.inc, "operating_income"), rev_a), hib=True,
               formula="Operating income ÷ revenue", note=None if op is not None else (bank or "No operating income reported")),
        _ratio(ctx, "net_margin", "Net margin", g, safe_div(ni, _pos(rev)), kind="pct", basis=b_ni,
               hist=div_series(ni_a, rev_a), hib=True, formula="Net income to common ÷ revenue"),
        _ratio(ctx, "roe", "ROE", g, safe_div(ni, _pos(eq_avg)), kind="pct", basis=b_ni, hib=True,
               hist=div_series(ni_a, eq_a.where(eq_a > 0)), formula="Net income ÷ average shareholders' equity",
               note="n/m: negative equity" if eq_avg is not None and eq_avg <= 0 else None),
        _ratio(ctx, "roic", "ROIC", g, None if bank or ebit is None else safe_div(ebit * (1 - tax), _pos(ic_avg)),
               kind="pct", basis=b_op, hib=True, hist=None if bank else div_series(ebit_a * (1 - tax_a), ic_a.where(ic_a > 0)),
               formula=f"EBIT × (1 − tax rate) ÷ average invested capital (equity + debt); tax rate now {tax:.0%}",
               note=bank or (None if ebit is not None else "No operating income reported")),
        _ratio(ctx, "roa", "ROA", g, safe_div(ni, _pos(ta_avg)), kind="pct", basis=b_ni, hib=True,
               hist=div_series(ni_a, ta_a), formula="Net income ÷ average total assets"),
    ]


def health(ctx: RatioContext) -> list[Ratio]:
    """Liquidity (current, quick), leverage (D/E, net debt/EBITDA) and interest cover; banks/insurers get NM_BANK."""
    g = "Financial health"
    bank = NM_BANK if ctx.is_financial else None
    ca, cl = ctx.bs_latest("current_assets"), ctx.bs_latest("current_liabilities")
    cash_q, rec_q = ctx.bs_latest("cash_sti"), ctx.bs_latest("receivables_total")
    quick_num = None if cash_q is None else cash_q + (rec_q or 0.0)
    debt, cash, eq = ctx.bs_latest("total_debt"), ctx.bs_latest("cash_sti"), ctx.bs_latest("equity")
    ebitda, b_e = ebitda_ttm(ctx)
    ebit, b_ebit = ctx.ttm("ebit")
    if ebit is None:
        ebit, b_ebit = ctx.ttm("operating_income")
    intexp, _ = ctx.ttm("interest_expense")
    b = ctx.bal.reindex(columns=ctx.inc.columns) if not ctx.bal.empty else ctx.bal
    ca_a, cl_a = row(b, "current_assets"), row(b, "current_liabilities")
    quick_a = row(b, "cash_sti") + row(b, "receivables_total").fillna(0.0)
    eq_a, debt_a, cash_a = row(b, "equity"), row(b, "total_debt"), row(b, "cash_sti").fillna(0.0)
    nd = None if debt is None else debt - (cash or 0.0)
    ie_a = row(ctx.inc, "interest_expense").abs()
    ebit_a = row(ctx.inc, "ebit").fillna(row(ctx.inc, "operating_income"))
    return [
        _ratio(ctx, "current", "Current ratio", g, None if bank else safe_div(ca, cl), basis="latest BS", hib=True,
               hist=None if bank else div_series(ca_a, cl_a), formula="Current assets ÷ current liabilities",
               note=bank or (None if ca is not None else "No current assets reported")),
        _ratio(ctx, "quick", "Quick ratio", g, None if bank else safe_div(quick_num, cl), basis="latest BS",
               hib=True, hist=None if bank else div_series(quick_a, cl_a),
               formula="(Cash & short-term investments + receivables) ÷ current liabilities", note=bank),
        _ratio(ctx, "de", "Debt/Equity", g, safe_div(debt, _pos(eq)), basis="latest BS", hib=False,
               hist=div_series(debt_a, eq_a.where(eq_a > 0)),
               formula="Total debt ÷ shareholders' equity (balance-sheet debt; Yahoo's figure may add leases)",
               note="n/m: negative equity" if eq is not None and eq <= 0 else
               ("Deposit-funded: not comparable" if bank else None)),
        _ratio(ctx, "nd_ebitda", "Net debt/EBITDA", g, None if bank else safe_div(nd, _pos(ebitda)), basis=b_e,
               hib=False, hist=None if bank else div_series(debt_a - cash_a, ebitda_annual(ctx).where(ebitda_annual(ctx) > 0)),
               formula="(Total debt − cash & ST investments) ÷ EBITDA (TTM); negative = net cash",
               note=bank or ("n/m: negative EBITDA" if ebitda is not None and ebitda <= 0 else
                             ("Net cash position" if nd is not None and nd < 0 else None))),
        _ratio(ctx, "int_cov", "Interest coverage", g,
               None if bank or ebit is None or ebit <= 0 or not intexp else safe_div(ebit, abs(intexp)),
               basis=b_ebit, hib=True,
               hist=None if bank else div_series(ebit_a.where(ebit_a > 0), ie_a.where(ie_a > 0)),
               formula="EBIT ÷ interest expense",
               note=bank or ("No interest expense (TTM)" if not intexp else
                             ("n/m: negative EBIT" if ebit is not None and ebit <= 0 else None))),
    ]


def efficiency(ctx: RatioContext) -> list[Ratio]:
    """Asset and inventory turnover, days sales outstanding and FCF conversion (TTM flows, average balances)."""
    g = "Efficiency"
    rev, b_rev = ctx.ttm("revenue")
    cogs, _ = ctx.ttm("cogs")
    fcf, b_fcf = fcf_ttm(ctx)
    ni, _ = ctx.ttm("net_income")
    ta, inv, rec = ctx.bs_avg("total_assets"), ctx.bs_avg("inventory"), ctx.bs_avg("receivables")
    b = ctx.bal.reindex(columns=ctx.inc.columns) if not ctx.bal.empty else ctx.bal
    rev_a = ctx.revenue_annual
    ta_a, inv_a, rec_a = (avg_series(row(b, k)) for k in ("total_assets", "inventory", "receivables"))
    fcf_a, ni_a = fcf_annual(ctx), row(ctx.inc, "net_income")
    bank = NM_BANK if ctx.is_financial else None
    if bank:   # bank balance sheets are loans/deposits: turnover-style ratios mean nothing
        ta = inv = rec = None
        ta_a = inv_a = rec_a = pd.Series(dtype=float)
    return [
        _ratio(ctx, "asset_turnover", "Asset turnover", g, safe_div(rev, ta), basis=b_rev, hib=True,
               hist=div_series(rev_a, ta_a), formula="Revenue ÷ average total assets", note=bank),
        _ratio(ctx, "inv_turnover", "Inventory turnover", g, None if not inv else safe_div(cogs, inv), basis=b_rev,
               hib=True, hist=div_series(row(ctx.inc, "cogs"), inv_a.where(inv_a > 0)),
               formula="Cost of revenue ÷ average inventory", note=bank or (None if inv else "No inventory reported")),
        _ratio(ctx, "dso", "Days sales outstanding", g, None if rec is None else safe_div(rec * 365, _pos(rev)),
               kind="days", basis=b_rev, hib=False, hist=div_series(rec_a * 365, rev_a.where(rev_a > 0)),
               formula="Average receivables ÷ revenue × 365",
               note=bank or (None if rec is not None else "No receivables reported")),
        _ratio(ctx, "fcf_conv", "FCF conversion", g, None if bank else safe_div(fcf, _pos(ni)), kind="pct",
               basis=b_fcf, hib=True, hist=None if bank else div_series(fcf_a, ni_a.where(ni_a > 0)),
               formula="Free cash flow ÷ net income",
               note=bank or ("n/m: net loss" if ni is not None and ni <= 0 else None)),
    ]


def fcf_ttm(ctx: RatioContext) -> tuple[float | None, str]:
    """Free cash flow = operating cash flow + capex (capex is negative in yfinance)."""
    v, basis = ctx.ttm("fcf")
    if v is not None:
        return v, basis
    cfo, basis = ctx.ttm("cfo")
    capex, _ = ctx.ttm("capex")
    return (cfo + capex, basis) if cfo is not None and capex is not None else (None, basis)


def fcf_annual(ctx: RatioContext) -> pd.Series:
    """Annual free cash flow per fiscal year (Yahoo FCF, else CFO + capex), aligned to the income columns."""
    return row(ctx.cf, "fcf").fillna(row(ctx.cf, "cfo") + row(ctx.cf, "capex")).reindex(ctx.inc.columns)


def _tax_rate(provision: float | None, pretax: float | None) -> float:
    rate = safe_div(provision, _pos(pretax))
    return DEFAULT_TAX_RATE if rate is None else min(max(rate, 0.0), 0.5)


def _num(v: object) -> float | None:
    return None if is_missing(v) else float(v)  # type: ignore[arg-type]
