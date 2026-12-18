"""DCF engine: unlevered free cash flow (FCFF), 5-year projection + terminal value (pure; no network).

FCFF_t = EBIT_t × (1 − tax) + D&A_t − capex_t − ΔNWC_t, with
  revenue_t = revenue_{t−1} × (1 + g_t)
  EBIT_t    = revenue_t × margin_t     (margin moves linearly from today's margin to the target by year 5)
  D&A, capex = % of revenue;  ΔNWC = nwc_pct × (revenue_t − revenue_{t−1})
Tax is charged only on positive EBIT (no tax credit for losses). Cash flows are discounted at
year end: PV = FCFF_t / (1 + WACC)^t. Terminal value (Gordon) = FCFF_T × (1 + g) / (WACC − g), where
FCFF_T is year-5 FCFF with capex raised to at least D&A (steady state: a business that keeps
growing cannot spend less than depreciation forever).
EV = ΣPV(FCFF) + PV(TV); equity = EV − net debt − minority/preferred + equity-method investments.
Per-share value = price × equity / market cap (same share basis as the quote, so ADRs,
class shares, sub-unit currencies and FX need no share count).
Inputs come from core/dcf_inputs.py; every function here is deterministic and unit-tested.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, Sequence

YEARS = 5
DEFAULT_ERP = 0.05                 # equity risk premium
DEFAULT_TERMINAL_GROWTH = 0.025
TG_BELOW_RF = 0.005                # terminal growth hard cap: risk-free − 0.5pp
MIN_WACC_SPREAD = 0.01             # WACC must exceed terminal growth by >= 1pp
TV_SHARE_WARN = 0.75               # warn when PV(TV) > 75% of EV
MARGIN_OF_SAFETY = 0.15            # |upside| <= 15% = fairly valued

CLAMPS: dict[str, tuple[float, float]] = {
    "beta": (0.6, 2.0),
    "tax_rate": (0.10, 0.35),
    "cost_of_debt": (0.02, 0.15),
    "growth": (-0.10, 0.30),       # year-1 revenue growth default
    "margin": (-0.30, 0.60),       # target operating margin default
    "capex_pct": (0.0, 0.40),
    "da_pct": (0.0, 0.40),
    "nwc_pct": (-0.30, 0.30),      # NWC per unit of incremental revenue
    "wacc": (0.04, 0.20),
}

# Scenario presets applied to the base assumptions (see `scenario`).
SCENARIOS: dict[str, dict[str, float]] = {
    "Bear": {"sign": -1.0, "wacc": 0.01, "tg": 0.005},
    "Base": {"sign": 0.0, "wacc": 0.0, "tg": 0.0},
    "Bull": {"sign": 1.0, "wacc": 0.01, "tg": 0.005},
}
SCENARIO_GROWTH_SHIFT = (0.03, 0.25)   # max(3pp, 25% of |year-1 growth|) added to every year
SCENARIO_MARGIN_SHIFT = (0.02, 0.15)   # max(2pp, 15% of |target margin|)


def clamp(value: float, key: str) -> float:
    """Clamp to CLAMPS[key]."""
    lo, hi = CLAMPS[key]
    return min(max(float(value), lo), hi)


@dataclass(frozen=True)
class Assumptions:
    """All model drivers. Rates are fractions; money is in the financial currency."""

    revenue0: float                 # base-year (TTM) revenue
    margin0: float                  # base-year operating margin (start of the margin path)
    growth: tuple[float, ...]       # revenue growth for years 1..5
    target_margin: float            # operating margin reached in year 5
    tax_rate: float
    capex_pct: float                # capex / revenue (positive number)
    da_pct: float                   # D&A / revenue
    nwc_pct: float                  # ΔNWC / Δrevenue
    wacc: float
    terminal_growth: float
    net_debt: float = 0.0           # total debt − cash & ST investments (negative = net cash)
    minority: float = 0.0           # minority interest + preferred stock, subtracted from EV
    non_operating: float = 0.0      # equity-method investments (income not in EBIT), added back
    exit_multiple: float | None = None   # EV/EBITDA for the terminal cross-check


@dataclass(frozen=True)
class Year:
    """One projected year (money in the financial currency)."""

    t: int
    revenue: float
    growth: float
    margin: float
    ebit: float
    tax: float
    nopat: float
    da: float
    capex: float
    d_nwc: float
    fcff: float
    discount: float                 # 1 / (1 + WACC)^t
    pv: float

    @property
    def ebitda(self) -> float:
        return self.ebit + self.da


@dataclass
class Result:
    """Model output. `error` set (and values None) when the inputs cannot produce a value."""

    years: list[Year] = field(default_factory=list)
    pv_fcff: float | None = None
    tv: float | None = None
    fcff_terminal: float | None = None     # year-5 FCFF after the capex >= D&A normalization
    pv_tv: float | None = None
    ev: float | None = None
    equity: float | None = None
    tv_share: float | None = None          # PV(TV) / EV
    implied_exit_multiple: float | None = None   # Gordon TV / year-5 EBITDA
    exit_ev: float | None = None           # EV using the exit multiple instead of Gordon
    exit_equity: float | None = None
    exit_implied_growth: float | None = None     # perpetual growth implied by the exit-multiple TV
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def taper(g1: float, terminal: float, years: int = YEARS) -> tuple[float, ...]:
    """Growth path from g1 in year 1 falling linearly toward terminal growth (reached in year n+1)."""
    return tuple(g1 + (terminal - g1) * i / years for i in range(years))


def margin_path(m0: float, target: float, years: int = YEARS) -> tuple[float, ...]:
    """Operating margin for years 1..n, linear from today's margin to the target in year n."""
    return tuple(m0 + (target - m0) * t / years for t in range(1, years + 1))


def project(a: Assumptions) -> list[Year]:
    """Explicit-period projection (len(a.growth) years)."""
    out: list[Year] = []
    prev = a.revenue0
    margins = margin_path(a.margin0, a.target_margin, len(a.growth))
    for t, (g, m) in enumerate(zip(a.growth, margins, strict=True), start=1):
        rev = prev * (1 + g)
        ebit = rev * m
        tax = max(ebit, 0.0) * a.tax_rate
        nopat = ebit - tax
        da, capex = rev * a.da_pct, rev * a.capex_pct
        d_nwc = (rev - prev) * a.nwc_pct
        fcff = nopat + da - capex - d_nwc
        disc = 1.0 / (1 + a.wacc) ** t
        out.append(Year(t, rev, g, m, ebit, tax, nopat, da, capex, d_nwc, fcff, disc, fcff * disc))
        prev = rev
    return out


def gordon_tv(fcff_last: float, wacc: float, g: float) -> float:
    """Terminal value at the end of the last explicit year: FCFF × (1 + g) / (WACC − g)."""
    return fcff_last * (1 + g) / (wacc - g)


def terminal_fcff(a: Assumptions, last: Year) -> float:
    """Year-5 FCFF normalized for the perpetuity: capex no lower than D&A."""
    shortfall = max(a.da_pct - a.capex_pct, 0.0) * last.revenue
    return last.fcff - shortfall


def growth_from_tv(tv: float, fcff_last: float, wacc: float) -> float | None:
    """Perpetual growth that makes the Gordon TV equal `tv` (inverse of gordon_tv)."""
    den = tv + fcff_last
    return None if den == 0 else (tv * wacc - fcff_last) / den


def run(a: Assumptions) -> Result:
    """Run the full DCF. Never raises for bad numbers: returns Result.error instead."""
    if a.revenue0 is None or a.revenue0 <= 0:
        return Result(error="No positive base revenue to project from.")
    if a.wacc - a.terminal_growth < MIN_WACC_SPREAD - 1e-12:
        return Result(error=f"WACC must exceed terminal growth by at least {MIN_WACC_SPREAD:.0%}.")
    years = project(a)
    last = years[-1]
    pv_fcff = sum(y.pv for y in years)
    fcff_t = terminal_fcff(a, last)
    tv = gordon_tv(fcff_t, a.wacc, a.terminal_growth)
    pv_tv = tv * last.discount
    ev = pv_fcff + pv_tv
    equity = ev - a.net_debt - a.minority + a.non_operating
    res = Result(years=years, pv_fcff=pv_fcff, tv=tv, fcff_terminal=fcff_t, pv_tv=pv_tv, ev=ev, equity=equity)
    if ev > 0 and pv_tv > 0:
        res.tv_share = pv_tv / ev
        if res.tv_share > TV_SHARE_WARN:
            res.warnings.append(f"Terminal value is {res.tv_share:.0%} of enterprise value (> {TV_SHARE_WARN:.0%}): "
                                "the result rests mostly on the long-run assumptions.")
    if fcff_t != last.fcff:
        res.warnings.append("Terminal year uses capex = D&A (projected capex is below depreciation, which a "
                            "growing business cannot sustain forever).")
    if fcff_t <= 0:
        res.warnings.append("Year-5 free cash flow is negative, so the terminal value is negative: "
                            "the DCF is not meaningful for this profile without better margins.")
    if last.ebitda > 0:
        res.implied_exit_multiple = tv / last.ebitda
        if a.exit_multiple and a.exit_multiple > 0:
            exit_tv = last.ebitda * a.exit_multiple
            res.exit_ev = pv_fcff + exit_tv * last.discount
            res.exit_equity = res.exit_ev - a.net_debt - a.minority + a.non_operating
            res.exit_implied_growth = growth_from_tv(exit_tv, fcff_t, a.wacc)
    if equity <= 0:
        res.warnings.append("Equity value is negative (debt exceeds the value of the cash flows).")
    return res


def per_share(equity: float | None, market_cap: float | None, price: float | None) -> float | None:
    """Fair value per quoted share = price × equity / market cap (both in the same currency)."""
    if equity is None or not market_cap or market_cap <= 0 or price is None or price <= 0:
        return None
    return price * equity / market_cap


def upside(fair: float | None, price: float | None) -> float | None:
    """fair / price − 1."""
    if fair is None or price is None or price <= 0:
        return None
    return round(fair / price - 1, 9)   # rounded so a 15.0% edge is not decided by float noise


def verdict(fair: float | None, price: float | None, band: float = MARGIN_OF_SAFETY) -> str | None:
    """'undervalued' / 'fairly valued' / 'overvalued' with a ±band margin of safety; None if N/A."""
    u = upside(fair, price)
    if u is None or fair is None or fair <= 0:
        return None
    if u > band:
        return "undervalued"
    if u < -band:
        return "overvalued"
    return "fairly valued"


# ------------------------------------------------------------------ WACC
@dataclass(frozen=True)
class WaccBuild:
    """CAPM cost of equity + after-tax cost of debt, weighted by market values."""

    rf: float
    beta: float
    erp: float
    cost_of_equity: float
    cost_of_debt: float             # pre-tax
    tax_rate: float
    equity_weight: float
    debt_weight: float
    wacc: float


def build_wacc(rf: float, beta: float, erp: float, cost_of_debt: float, tax_rate: float,
               equity_value: float, debt_value: float) -> WaccBuild:
    """WACC = E/(D+E) × (rf + β × ERP) + D/(D+E) × Kd × (1 − t). Zero debt -> cost of equity."""
    ke = rf + beta * erp
    e, d = max(equity_value, 0.0), max(debt_value, 0.0)
    total = e + d
    we = 1.0 if total == 0 else e / total
    wd = 1.0 - we
    w = we * ke + wd * cost_of_debt * (1 - tax_rate)
    return WaccBuild(rf, beta, erp, ke, cost_of_debt, tax_rate, we, wd, w)


def max_terminal_growth(rf: float) -> float:
    """Hard cap on terminal growth: risk-free − 0.5pp."""
    return rf - TG_BELOW_RF


# ------------------------------------------------------------------ scenarios & sensitivity
def scenario(base: Assumptions, name: str, rf: float) -> Assumptions:
    """Bear/Bull: shift growth, target margin, WACC and terminal growth around the base case."""
    p = SCENARIOS.get(name, SCENARIOS["Base"])
    s = p["sign"]
    if s == 0:
        return base
    g_shift = max(SCENARIO_GROWTH_SHIFT[0], SCENARIO_GROWTH_SHIFT[1] * abs(base.growth[0]))
    m_shift = max(SCENARIO_MARGIN_SHIFT[0], SCENARIO_MARGIN_SHIFT[1] * abs(base.target_margin))
    tg = min(base.terminal_growth + s * p["tg"], max_terminal_growth(rf))
    wacc = max(base.wacc - s * p["wacc"], tg + MIN_WACC_SPREAD)
    return replace(base, growth=tuple(g + s * g_shift for g in base.growth),
                   target_margin=base.target_margin + s * m_shift, wacc=wacc, terminal_growth=tg)


def grid(base: Assumptions, rows: Sequence[float], cols: Sequence[float],
         apply: Callable[[Assumptions, float, float], Assumptions]) -> list[list[float | None]]:
    """Equity value for every (row, col) pair; None where the model cannot run."""
    out = []
    for r in rows:
        line = []
        for c in cols:
            res = run(apply(base, r, c))
            line.append(res.equity if res.error is None else None)
        out.append(line)
    return out


def wacc_tg_grid(base: Assumptions, waccs: Sequence[float], tgs: Sequence[float]) -> list[list[float | None]]:
    """Rows = WACC, columns = terminal growth."""
    return grid(base, waccs, tgs, lambda a, w, g: replace(a, wacc=w, terminal_growth=g))


def growth_margin_grid(base: Assumptions, shifts: Sequence[float],
                       margins: Sequence[float]) -> list[list[float | None]]:
    """Rows = shift added to every year's revenue growth, columns = target operating margin."""
    return grid(base, shifts, margins,
                lambda a, s, m: replace(a, growth=tuple(g + s for g in a.growth), target_margin=m))


def steps(center: float, step: float, n: int = 2) -> list[float]:
    """[center − n·step, …, center, …, center + n·step] (rounded to avoid float noise)."""
    return [round(center + step * i, 6) for i in range(-n, n + 1)]
