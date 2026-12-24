"""DCF math: known inputs -> hand-computed outputs, plus edge cases."""
from dataclasses import replace

import pytest

from core import dcf, dcf_grid

# Constant 10% growth, 20% margin, WACC 10%: every year's PV is identical, so the answer is closed-form.
#   FCFF_t = R_t × (0.20 × 0.75 + 0.05 − 0.05) − 0.10 × (R_t − R_{t−1}) = R_t × (0.15 − 0.1 × 0.1/1.1)
#   PV_t   = 1000 × 0.1409090909 = 140.9090909 for every t
BASE = dcf.Assumptions(revenue0=1000.0, margin0=0.20, growth=(0.10,) * 5, target_margin=0.20, tax_rate=0.25,
                       capex_pct=0.05, da_pct=0.05, nwc_pct=0.10, wacc=0.10, terminal_growth=0.02,
                       net_debt=100.0, minority=0.0, exit_multiple=10.0)
PV_EACH = 1000 * (0.15 - 0.1 * 0.1 / 1.1)
PV_T = 1000 * (0.15 - 0.1 * 0.02 / 1.02)     # terminal year: working capital grows at 2%, not 10%


def test_projection_year1():
    y1 = dcf.project(BASE)[0]
    assert y1.revenue == pytest.approx(1100)
    assert y1.ebit == pytest.approx(220)
    assert y1.tax == pytest.approx(55)
    assert y1.d_nwc == pytest.approx(10)
    assert y1.fcff == pytest.approx(155)
    assert y1.pv == pytest.approx(155 / 1.1)


def test_full_dcf_closed_form():
    r = dcf.run(BASE)
    assert r.error is None
    assert r.pv_fcff == pytest.approx(5 * PV_EACH)
    assert r.pv_tv == pytest.approx(PV_T * 1.02 / 0.08)
    assert r.tv == pytest.approx(PV_T * 1.1 ** 5 * 1.02 / 0.08)
    assert r.ev == pytest.approx(5 * PV_EACH + PV_T * 12.75)
    assert r.equity == pytest.approx(r.ev - 100)
    assert r.tv_share == pytest.approx(PV_T * 12.75 / (5 * PV_EACH + PV_T * 12.75))
    assert not any("Terminal value is" in w for w in r.warnings)   # 71.8% < 75%


def test_exit_multiple_cross_check():
    r = dcf.run(BASE)
    last = r.years[-1]
    ebitda5 = last.revenue * 0.25
    assert last.ebitda == pytest.approx(ebitda5)
    assert r.implied_exit_multiple == pytest.approx(r.tv / ebitda5)
    exit_tv = ebitda5 * 10
    assert r.exit_ev == pytest.approx(r.pv_fcff + exit_tv / 1.1 ** 5)
    assert r.exit_equity == pytest.approx(r.exit_ev - 100)
    # implied growth reproduces the exit TV through the Gordon formula
    g = r.exit_implied_growth
    assert dcf.gordon_tv(r.fcff_terminal, 0.10, g) == pytest.approx(exit_tv)


def test_margin_path_and_taper():
    assert dcf.margin_path(0.10, 0.20) == pytest.approx((0.12, 0.14, 0.16, 0.18, 0.20))
    assert dcf.taper(0.12, 0.02) == pytest.approx((0.12, 0.10, 0.08, 0.06, 0.04))


def test_negative_ebit_pays_no_tax():
    a = replace(BASE, margin0=-0.10, target_margin=-0.10)
    y = dcf.project(a)[0]
    assert y.tax == 0
    assert y.nopat == pytest.approx(y.ebit)
    r = dcf.run(a)
    assert any("negative" in w for w in r.warnings)


def test_wacc_must_exceed_growth():
    assert dcf.run(replace(BASE, wacc=0.025, terminal_growth=0.02)).error
    assert dcf.run(replace(BASE, wacc=0.02, terminal_growth=0.03)).error
    assert dcf.run(replace(BASE, wacc=0.03, terminal_growth=0.02)).error is None


def test_no_revenue():
    assert dcf.run(replace(BASE, revenue0=0.0)).error
    assert dcf.run(replace(BASE, revenue0=-5.0)).error


def test_high_tv_share_warns():
    r = dcf.run(replace(BASE, wacc=0.06, terminal_growth=0.035))
    assert r.tv_share > 0.75
    assert any("Terminal value is" in w for w in r.warnings)


def test_negative_equity_warns():
    r = dcf.run(replace(BASE, net_debt=1e6))
    assert r.equity < 0
    assert any("Equity value is negative" in w for w in r.warnings)


def test_per_share_upside_verdict():
    assert dcf.per_share(2000, 1000, 50) == pytest.approx(100)
    assert dcf.per_share(2000, 0, 50) is None
    assert dcf.per_share(None, 1000, 50) is None
    assert dcf.upside(120, 100) == pytest.approx(0.2)
    assert dcf.verdict(120, 100) == "undervalued"
    assert dcf.verdict(110, 100) == "fairly valued"
    assert dcf.verdict(85, 100) == "fairly valued"
    assert dcf.verdict(80, 100) == "overvalued"
    assert dcf.verdict(-5, 100) is None
    assert dcf.verdict(None, 100) is None


def test_wacc_build():
    w = dcf.build_wacc(rf=0.04, beta=1.2, erp=0.05, cost_of_debt=0.06, tax_rate=0.25,
                       equity_value=800, debt_value=200)
    assert w.cost_of_equity == pytest.approx(0.10)
    assert w.equity_weight == pytest.approx(0.8)
    assert w.wacc == pytest.approx(0.8 * 0.10 + 0.2 * 0.06 * 0.75)
    no_debt = dcf.build_wacc(0.04, 1.0, 0.05, 0.06, 0.25, 500, 0)
    assert no_debt.wacc == pytest.approx(0.09)
    assert no_debt.debt_weight == 0


def test_clamp():
    assert dcf.clamp(3.1, "beta") == 2.0
    assert dcf.clamp(0.2, "beta") == 0.6
    assert dcf.clamp(1.1, "beta") == 1.1


def test_scenarios():
    bear = dcf.scenario(BASE, "Bear", rf=0.045)
    bull = dcf.scenario(BASE, "Bull", rf=0.045)
    assert dcf.scenario(BASE, "Base", rf=0.045) == BASE
    assert bear.growth[0] == pytest.approx(0.07) and bull.growth[0] == pytest.approx(0.13)
    assert bear.target_margin == pytest.approx(0.17) and bull.target_margin == pytest.approx(0.23)
    assert bear.wacc == pytest.approx(0.11) and bull.wacc == pytest.approx(0.09)
    assert bull.terminal_growth == pytest.approx(0.025)
    assert dcf.run(bear).equity < dcf.run(BASE).equity < dcf.run(bull).equity


def test_scenario_caps_terminal_growth_below_rf():
    bull = dcf.scenario(replace(BASE, terminal_growth=0.03), "Bull", rf=0.035)
    assert bull.terminal_growth == pytest.approx(0.03)   # rf − 0.5pp
    assert bull.wacc - bull.terminal_growth >= dcf.MIN_WACC_SPREAD - 1e-9


def test_sensitivity_grids():
    waccs, tgs = dcf_grid.steps(0.10, 0.01), dcf_grid.steps(0.02, 0.005)
    assert waccs == [0.08, 0.09, 0.10, 0.11, 0.12]
    g = dcf_grid.wacc_tg_grid(BASE, waccs, tgs)
    assert len(g) == 5 and len(g[0]) == 5
    assert g[2][2] == pytest.approx(dcf.run(BASE).equity)
    assert g[0][4] > g[2][2] > g[4][0]          # lower WACC / higher g -> more value
    gm = dcf_grid.growth_margin_grid(BASE, [-0.02, 0.0, 0.02], [0.15, 0.20, 0.25])
    assert gm[1][1] == pytest.approx(dcf.run(BASE).equity)
    assert gm[2][2] > gm[1][1] > gm[0][0]


def test_grid_cell_none_when_invalid():
    g = dcf_grid.wacc_tg_grid(BASE, [0.03], [0.025])
    assert g == [[None]]


def test_terminal_capex_at_least_da():
    a = replace(BASE, capex_pct=0.03, da_pct=0.06)
    r = dcf.run(a)
    last = r.years[-1]
    d_nwc = 0.1 * last.revenue * 0.02 / 1.02
    assert r.fcff_terminal == pytest.approx(last.fcff + last.d_nwc - d_nwc - 0.03 * last.revenue)
    assert r.tv == pytest.approx(r.fcff_terminal * 1.02 / 0.08)
    assert any("capex = D&A" in w for w in r.warnings)
    assert dcf.run(BASE).fcff_terminal == pytest.approx(PV_T * 1.1 ** 5)


def test_equity_method_investments_added_back():
    r0, r1 = dcf.run(BASE), dcf.run(replace(BASE, non_operating=50.0))
    assert r1.equity == pytest.approx(r0.equity + 50.0)
    assert r1.exit_equity == pytest.approx(r0.exit_equity + 50.0)
    assert r1.ev == pytest.approx(r0.ev)
