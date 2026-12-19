"""Inputs for the ratio engine, prepared once per ticker (pure; no network).

Currency handling: statements are in `financialCurrency`; prices in the quote currency,
which may be a sub-unit (GBp = 1/100 GBP). Yahoo's marketCap is in the quote's MAJOR
unit (verified: BP.L marketCap is GBP while the price is in pence). Everything is
converted to the financial currency with an FX series (fin units per 1 quote major unit).

Share basis: ADRs and class shares quote a different share than the statements count
(TSM ADR = 5 ordinary shares; BRK-B vs class-A-equivalent shares). Valuation therefore
uses market cap / statement totals, and historical market caps are rescaled by
`share_factor` (Yahoo market cap / (price x statement shares)) when it is far from 1.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from core.fmt import is_missing
from core.models import Financials
from core.statements import latest, revenue, row, ttm_flow, ttm_sum

SUBUNITS: dict[str, tuple[str, float]] = {"GBp": ("GBP", 0.01), "GBX": ("GBP", 0.01),
                                          "ILA": ("ILS", 0.01), "ZAc": ("ZAR", 0.01)}
SHARE_FACTOR_BAND = (0.8, 1.25)    # inside the band: same share basis, no rescale
YEAR_AGO_WINDOW_DAYS = (300, 430)  # acceptable gap for the "one year earlier" balance sheet


def quote_major(currency: str | None) -> tuple[str | None, float]:
    """('GBP', 0.01) for 'GBp'; (currency, 1.0) otherwise."""
    if not currency:
        return None, 1.0
    return SUBUNITS.get(currency, (currency.upper(), 1.0))


def asof(series: pd.Series | None, when: pd.Timestamp) -> float | None:
    """Last value on or before `when` (naive dates), searching back at most 10 days."""
    if series is None or len(series) == 0:
        return None
    s = series.loc[:pd.Timestamp(when).normalize() + pd.Timedelta(hours=23)]
    if s.empty or (pd.Timestamp(when) - s.index[-1]).days > 10:
        return None
    v = s.iloc[-1]
    return None if is_missing(v) else float(v)


@dataclass
class RatioContext:
    """Everything the ratio formulas need, in the financial currency."""

    fin_ccy: str | None
    quote_ccy: str | None
    is_financial: bool
    inc: pd.DataFrame                      # annual, oldest -> newest
    bal: pd.DataFrame
    cf: pd.DataFrame
    ttm_inc: pd.DataFrame                  # Yahoo trailing (1 column) or empty
    ttm_cf: pd.DataFrame
    q_inc: pd.DataFrame
    q_cf: pd.DataFrame
    bal_all: pd.DataFrame                  # annual + quarterly balance columns, oldest -> newest
    fx_now: float | None                   # fin per 1 quote major unit (1.0 if same currency)
    mcap: float | None                     # current market cap, fin currency
    price_fin: float | None                # current price per quoted share, fin currency
    share_factor: float = 1.0
    mcap_hist: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))   # per annual column
    revenue_annual: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    revenue_patched: bool = False
    notes: list[str] = field(default_factory=list)

    # ------------------------------------------------------------ flows
    def ttm(self, key: str) -> tuple[float | None, str]:
        """Trailing-12-month value of an income / cash-flow item and its basis label."""
        if key in _INCOME_KEYS:
            ttm_df, q_df, a_df = self.ttm_inc, self.q_inc, self.inc
        else:
            ttm_df, q_df, a_df = self.ttm_cf, self.q_cf, self.cf
        if key == "revenue":
            if not ttm_df.empty:
                v = latest(revenue(ttm_df)[0])
                if v is not None:
                    return v, "TTM"
            if not q_df.empty:
                v = ttm_sum(revenue(q_df)[0], q_df.columns[-1])
                if v is not None:
                    return v, "TTM"
            r = self.revenue_annual
            v = None if r.empty or is_missing(r.iloc[-1]) else float(r.iloc[-1])
            return v, self.fy_label()
        if not ttm_df.empty:
            v = latest(row(ttm_df, key))
            if v is not None:
                return v, "TTM"
        v = ttm_flow(q_df, key)
        if v is not None:
            return v, "TTM"
        return _last_col(a_df, key), self.fy_label()

    def fy_label(self) -> str:
        """'FY2025' for the latest fiscal year column ('N/A' without statements)."""
        cols = self.inc.columns if not self.inc.empty else self.cf.columns
        return f"FY{pd.Timestamp(cols[-1]).year}" if len(cols) else "N/A"

    # ------------------------------------------------------------ balance sheet
    def bs_latest(self, key: str) -> float | None:
        """Latest reported value of a balance-sheet line item (annual and quarterly columns merged)."""
        return latest(row(self.bal_all, key))

    def bs_avg(self, key: str) -> float | None:
        """Average of the latest balance and the one ~1 year earlier (latest alone if none)."""
        s = row(self.bal_all, key).dropna()
        if s.empty:
            return None
        last_dt, last_v = s.index[-1], float(s.iloc[-1])
        lo, hi = YEAR_AGO_WINDOW_DAYS
        prior = s[[(lo <= (last_dt - d).days <= hi) for d in s.index]]
        return (last_v + float(prior.iloc[-1])) / 2 if len(prior) else last_v

    def bs_date(self) -> pd.Timestamp | None:
        """Date of the latest balance sheet (None without one)."""
        return pd.Timestamp(self.bal_all.columns[-1]) if not self.bal_all.empty else None

    @property
    def labels(self) -> list[str]:
        """'FY2022', 'FY2023', … for the annual income-statement columns, oldest first."""
        return [f"FY{pd.Timestamp(c).year}" for c in self.inc.columns]


_INCOME_KEYS = {"revenue", "cogs", "gross_profit", "operating_income", "ebit", "ebitda", "net_income",
                "eps_diluted", "shares_diluted", "interest_expense", "pretax_income", "tax_provision",
                "tax_rate", "d_and_a"}


def _last_col(df: pd.DataFrame, key: str) -> float | None:
    """Value in the most recent column only (no silent fallback to an older year)."""
    if df is None or df.empty:
        return None
    s = row(df, key)
    v = s.iloc[-1] if len(s) else None
    return None if is_missing(v) else float(v)


def _merge_balance(annual: pd.DataFrame, quarterly: pd.DataFrame) -> pd.DataFrame:
    if annual.empty:
        return quarterly
    if quarterly.empty:
        return annual
    q_extra = quarterly.loc[:, [c for c in quarterly.columns if c not in annual.columns]]
    merged = pd.concat([annual, q_extra], axis=1)
    return merged.sort_index(axis=1)


def build_context(fin: Financials, *, price: float | None, market_cap: float | None,
                  quote_ccy: str | None, is_financial: bool, closes: pd.Series | None = None,
                  fx: pd.Series | None = None) -> RatioContext:
    """Assemble a RatioContext. `closes`: split-adjusted (not dividend-adjusted) daily closes in
    the quote currency; `fx`: daily fin-per-quote-major series (None/empty = same currency)."""
    fin_ccy = fin.currency or quote_major(quote_ccy)[0]
    major, sub = quote_major(quote_ccy)
    notes: list[str] = []
    same_ccy = major is None or fin_ccy is None or major == fin_ccy.upper()
    fx_now = 1.0 if same_ccy else (float(fx.dropna().iloc[-1]) if fx is not None and len(fx.dropna()) else None)
    if fx_now is None:
        notes.append(f"No {major}->{fin_ccy} FX rate: price-based ratios unavailable.")
    inc, bal, cf = fin.get("income"), fin.get("balance"), fin.get("cashflow")
    bal_all = _merge_balance(bal, fin.get("balance", quarterly=True))
    rev, patched = revenue(inc)
    if patched:
        notes.append("Yahoo's Total Revenue looked wrong for some years; used Operating Revenue instead.")

    mcap = None if market_cap is None or fx_now is None else float(market_cap) * fx_now
    price_fin = None if price is None or fx_now is None else float(price) * sub * fx_now
    shares_now = latest(row(bal_all, "Ordinary Shares Number")) or latest(row(inc, "shares_diluted"))
    factor = 1.0
    if mcap and price_fin and shares_now:
        raw = mcap / (price_fin * shares_now)
        if not (SHARE_FACTOR_BAND[0] <= raw <= SHARE_FACTOR_BAND[1]):
            factor = raw
    if mcap is None and price_fin and shares_now:
        mcap = price_fin * shares_now
    ctx = RatioContext(fin_ccy=fin_ccy, quote_ccy=quote_ccy, is_financial=is_financial, inc=inc, bal=bal, cf=cf,
                       ttm_inc=fin.ttm.get("income", pd.DataFrame()), ttm_cf=fin.ttm.get("cashflow", pd.DataFrame()),
                       q_inc=fin.get("income", quarterly=True), q_cf=fin.get("cashflow", quarterly=True),
                       bal_all=bal_all, fx_now=fx_now, mcap=mcap, price_fin=price_fin, share_factor=factor,
                       revenue_annual=rev, revenue_patched=patched, notes=notes)
    ctx.mcap_hist = _mcap_history(ctx, closes, fx, sub, same_ccy)
    return ctx


def _mcap_history(ctx: RatioContext, closes: pd.Series | None, fx: pd.Series | None,
                  sub: float, same_ccy: bool) -> pd.Series:
    """Market cap at each fiscal-year end: close x sub-unit x FX x period-end shares x share_factor."""
    if ctx.inc.empty or closes is None or len(closes) == 0:
        return pd.Series(dtype=float)
    shares = row(ctx.bal, "Ordinary Shares Number")
    diluted = row(ctx.inc, "shares_diluted")
    out = {}
    for col in ctx.inc.columns:
        px = asof(closes, col)
        rate = 1.0 if same_ccy else asof(fx, col)
        sh = shares.get(col) if col in shares.index and not is_missing(shares.get(col)) else diluted.get(col)
        if px is None or rate is None or is_missing(sh):
            out[col] = None
            continue
        out[col] = px * sub * rate * float(sh) * ctx.share_factor
    return pd.Series(out, dtype=float)
