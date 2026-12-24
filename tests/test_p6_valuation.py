"""Phase 6 review fixes: negative prices, DCF grid helper, n/m DCF ranges, cross-currency forward P/E,
'since listing' caption, short-history beta note, shadow insider rows (offline)."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from core import dcf, football, valuation
from core.comps import Implied
from core.fmt import fmt_big, fmt_price
from core.ownership import insider_transactions
from core.ratios import NM_XCCY
from core.ratios import valuation as val_ratios
from core.risk import FULL_BETA_WEEKS, beta_vs
from fin_fixtures import base_fin, by_key, closes, ctx_for

BASE = dcf.Assumptions(revenue0=1000.0, margin0=0.20, growth=(0.1234, 0.1111, 0.0987, 0.0855, 0.07),
                       target_margin=0.2049, tax_rate=0.2333, capex_pct=0.0512, da_pct=0.0466, nwc_pct=0.1049,
                       wacc=0.10173, terminal_growth=0.0249, net_debt=100.0, exit_multiple=11.26)


# ------------------------------------------------------------------ formatting
@pytest.mark.parametrize("v,ccy,exp", [
    (-0.53, "USD", "-$0.53"), (-1234.5, "USD", "-$1,234.50"), (-1.2, "GBp", "GBp -1.20"),
    (-1.2, "GBX", "GBp -1.20"), (-3.0, "CHF", "CHF -3.00"), (-3.0, "XYZ", "XYZ -3.00"), (-2.5, None, "-2.50"),
    (-0.001, "USD", "-$0.001"), (0.53, "USD", "$0.53"), (-1500.0, "JPY", "-¥1,500.00"),
])
def test_fmt_price_negative_sign_placement(v, ccy, exp):
    assert fmt_price(v, ccy) == exp


def test_fmt_big_negative_with_prefix():
    assert fmt_big(-2.5e9, prefix="$") == "-$2.50B"
    assert fmt_big(-1.2e6, prefix="GBp ") == "GBp -1.20M"
    assert fmt_big(-12e6) == "-12.00M" and fmt_big(9100, prefix="$") == "$9.10K"


# ------------------------------------------------------------------ DCF input grid
def test_round_to_input_grid_matches_widget_rounding():
    a = valuation.round_to_input_grid(BASE, tg_max=0.0375)
    assert a.wacc == 10.2 / 100 and a.terminal_growth == 2.5 / 100 and a.target_margin == 20.5 / 100
    assert a.growth == (12.3 / 100, 11.1 / 100, 9.9 / 100, 8.6 / 100, 7.0 / 100)
    assert a.tax_rate == 23.3 / 100 and a.capex_pct == 5.1 / 100 and a.da_pct == 4.7 / 100
    assert a.nwc_pct == 10.5 / 100 and a.exit_multiple == 11.3
    assert valuation.round_to_input_grid(a, 0.0375) == a                    # idempotent
    capped = valuation.round_to_input_grid(replace(BASE, terminal_growth=0.04), tg_max=0.0248)
    assert capped.terminal_growth == 2.4 / 100                                # clamped into the rounded bound
    assert valuation.round_to_input_grid(replace(BASE, exit_multiple=None), 0.03).exit_multiple is None


def test_pct_grid_bounds_rounded_inward():
    assert valuation.pct_grid(0.025, -0.02, 0.0248) == (-2.0, 2.4, 2.4)
    assert valuation.pct_grid(0.5, 0.0, 0.6) == (0.0, 60.0, 50.0)


def test_default_assumptions_uses_scenario_and_grid():
    setup = SimpleNamespace(base=BASE, rf=0.042)
    base = valuation.default_assumptions(setup)
    assert base == valuation.round_to_input_grid(BASE, dcf.max_terminal_growth(0.042))
    bull = valuation.default_assumptions(setup, "Bull")
    assert bull == valuation.round_to_input_grid(dcf.scenario(BASE, "Bull", 0.042), dcf.max_terminal_growth(0.042))
    assert valuation.default_assumptions(SimpleNamespace(base=None, rf=0.04)) is None
    assert valuation.fair_value(base, 2000.0, 20.0) != valuation.fair_value(BASE, 2000.0, 20.0)


# ------------------------------------------------------------------ n/m DCF never on the football field
def test_dcf_range_none_when_any_value_non_positive():
    deep = replace(BASE, net_debt=2400.0)    # equity barely positive at base, negative at higher WACC
    mid = valuation.fair_value(deep, 2000.0, 20.0)
    worst = valuation.fair_value(replace(deep, wacc=deep.wacc + 0.01, terminal_growth=deep.terminal_growth - 0.005),
                                 2000.0, 20.0)
    assert mid is not None and mid > 0 and worst < 0
    assert valuation.dcf_range(deep, 2000.0, 20.0) is None
    assert valuation.dcf_range(replace(BASE, net_debt=1e6), 2000.0, 20.0) is None   # negative mid


def test_football_skips_dcf_with_non_positive_point():
    imp = Implied(key="pe", label="P/E", low=10.0, mid=12.0, high=14.0, multiples=(8.0, 9.0, 10.0), n=4)
    for rng in ((-3.0, 5.0, 9.0), (1.0, -2.0, 9.0), (1.0, None, 9.0)):
        bars = football.build(rng, [imp], {}, None, None)
        assert [b.label for b in bars] == ["Comps · P/E"]


def test_bank_football_uses_pe_pb_ps():
    imps = [Implied(key=k, label=lbl, low=1.0, mid=2.0, high=3.0, multiples=(1.0, 2.0, 3.0), n=4)
            for k, lbl in (("pe", "P/E"), ("ev_ebitda", "EV/EBITDA"), ("ps", "P/S"), ("pb", "P/B"))]
    bars = football.build(None, imps, {}, None, None, is_financial=True)
    assert [b.label for b in bars] == ["Comps · P/E", "Comps · P/B", "Comps · P/S"]


# ------------------------------------------------------------------ negative-equity wording
def test_negative_equity_reason_from_cause():
    neg_ev = replace(BASE, target_margin=-0.3, margin0=-0.3, net_debt=-500.0)
    res = dcf.run(neg_ev)
    assert res.ev < 0 and res.equity < 0
    msg = next(w for w in res.warnings if w.startswith("Equity value is negative"))
    assert "enterprise value is negative" in msg and "debt exceeds" not in msg and "Net cash" in msg
    debt = replace(BASE, net_debt=1e6)
    msg = next(w for w in dcf.run(debt).warnings if w.startswith("Equity value is negative"))
    assert "net debt and other claims exceed the enterprise value" in msg


# ------------------------------------------------------------------ cross-currency forward P/E and PEG
def test_forward_pe_and_peg_nm_across_currencies():
    fx = closes({"2025-12-31": 1.2, "2026-12-17": 1.25})
    ctx = ctx_for(base_fin(currency="USD"), price=500.0, market_cap=500.0, quote_ccy="GBp", fx=fx,
                  closes_s=closes({"2025-12-31": 400.0}))
    r = by_key(val_ratios(ctx, {"forwardPE": 7.42, "pegRatio": 0.02}))
    assert r["fwd_pe"].value is None and r["fwd_pe"].note == NM_XCCY
    assert r["peg"].value is None and r["peg"].note == NM_XCCY
    same = by_key(val_ratios(ctx_for(base_fin(currency="GBP"), price=2000.0, market_cap=2000.0, quote_ccy="GBp"),
                             {"forwardPE": 7.42, "pegRatio": 1.1}))
    assert same["fwd_pe"].value == 7.42 and same["peg"].value == 1.1 and same["fwd_pe"].note is None


# ------------------------------------------------------------------ price caption span
def _daily(start: str, end: str) -> pd.DataFrame:
    idx = pd.bdate_range(start, end)
    return pd.DataFrame({"close": np.linspace(10, 5, len(idx))}, index=idx)


def test_period_label_since_listing():
    from ui.sections.price import period_label
    short = _daily("2026-05-14", "2026-12-18")
    assert period_label(short, "1Y") == "since listing (2026-05-14)"
    assert period_label(short, "6M") == "over 6M"
    assert period_label(short, "YTD") == "since listing (2026-05-14)"
    assert period_label(short, "Max") == "over Max"
    assert period_label(_daily("2020-01-02", "2026-12-18"), "1Y") == "over 1Y"
    assert period_label(pd.DataFrame(), "1Y") == "over 1Y"
    assert period_label(short, "1D") == "over 1D"


# ------------------------------------------------------------------ beta short-history note
def test_beta_short_history_note():
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2026-05-14", "2026-12-18")
    b = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, len(idx))), index=idx)
    a = pd.Series(100 * np.cumprod(1 + 2 * (b.pct_change().fillna(0).values)), index=idx)
    st = beta_vs(a, b)
    assert st.beta is not None and st.weeks < FULL_BETA_WEEKS and "short history" in (st.note or "")
    idx2 = pd.bdate_range("2025-12-01", "2026-12-18")
    b2 = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, len(idx2))), index=idx2)
    long = beta_vs(b2 * 1.0, b2)
    assert long.weeks >= FULL_BETA_WEEKS and long.note is None


# ------------------------------------------------------------------ insider shadow rows
def test_other_rows_shadowing_a_trade_are_dropped():
    df = pd.DataFrame({
        "Shares": [18201, 18201, 37694, 37694, 500, 900],
        "Value": [1.0e6, np.nan, 2.0e6, np.nan, np.nan, np.nan],
        "Text": ["Sale at price 55.00 per share.", "", "Sale at price 53.00 per share.", "", "", ""],
        "Insider": ["MALLICK", "MALLICK", "FELDMAN", "FELDMAN", "MALLICK", "OTHER GUY"],
        "Position": "Officer", "Ownership": "D",
        "Start Date": pd.to_datetime(["2026-11-18", "2026-11-18", "2026-11-17", "2026-11-17", "2026-11-18",
                                      "2026-11-17"]),
    })
    txs = insider_transactions(df)
    kinds = [(t.insider, t.kind, t.shares) for t in txs]
    assert ("MALLICK", "other", 18201) not in kinds and ("FELDMAN", "other", 37694) not in kinds
    assert ("MALLICK", "sell", 18201) in kinds and ("FELDMAN", "sell", 37694) in kinds
    assert ("MALLICK", "other", 500) in kinds and ("OTHER GUY", "other", 900) in kinds   # no matching trade
    assert len(txs) == 4
