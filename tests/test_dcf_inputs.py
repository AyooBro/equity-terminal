"""core/dcf_inputs.build_setup: defaults from statements, clamps, provenance strings, error paths (offline)."""
import pytest

from core import dcf
from core.dcf_inputs import BETA_FALLBACK, DEFAULT_TAX, KD_SPREAD_FALLBACK, RF_FALLBACK, build_setup
from tests.fin_fixtures import BALANCE, CASHFLOW, base_fin, ctx_for, income_rows

SOURCE_KEYS = {"tax_rate", "growth", "terminal_growth", "target_margin", "capex_pct", "da_pct", "nwc_pct",
               "beta", "cost_of_debt", "wacc", "erp"}


def full_fin(**over):
    """Base fixture plus D&A and working-capital rows so historical FCFF is computable."""
    inc = income_rows()
    inc["Reconciled Depreciation"] = [30.0, 28.0, 26.0, 24.0]
    cf = dict(CASHFLOW)
    cf["Change In Working Capital"] = [-10.0, -10.0, -10.0, -10.0]
    kw = dict(income=inc, cashflow=cf)
    kw.update(over)
    return base_fin(**kw)


def setup_for(fin=None, info=None, rf=0.045, **ctx_kw):
    return build_setup(ctx_for(fin or base_fin(), **ctx_kw), {"beta": 1.2} if info is None else info, rf)


# ------------------------------------------------------------------ defaults
def test_defaults_from_fiscal_statements():
    s = setup_for()
    assert s.error is None and s.basis == "FY2025" and s.rf == 0.045
    b = s.base
    assert b.revenue0 == pytest.approx(1000) and b.margin0 == pytest.approx(0.20)
    assert b.tax_rate == pytest.approx(0.25)                       # 50 / 200
    g1 = (1000 / 700) ** (1 / 3) - 1                                # 3-yr CAGR FY2022 -> FY2025
    assert b.growth == pytest.approx(dcf.taper(g1, 0.025))
    assert b.target_margin == pytest.approx(0.20)
    assert b.capex_pct == pytest.approx((40 / 800 + 40 / 900 + 40 / 1000) / 3)   # FY basis: last FY counted once
    assert b.da_pct == 0.0                                          # no D&A rows in the base fixture
    assert b.nwc_pct == pytest.approx(((600 - 200) - 300) / 1000)
    assert b.terminal_growth == pytest.approx(dcf.DEFAULT_TERMINAL_GROWTH)
    assert b.net_debt == pytest.approx(300) and b.minority == 0.0
    assert s.debt == 500 and s.cash == 200
    assert s.year_labels == ["2026E", "2027E", "2028E", "2029E", "2030E"]
    assert s.hist_labels == ["FY2022", "FY2023", "FY2024", "FY2025"]


def test_wacc_build_up():
    s = setup_for()
    w = s.wacc
    assert w.rf == 0.045 and w.beta == pytest.approx(1.2) and w.erp == dcf.DEFAULT_ERP
    assert w.cost_of_equity == pytest.approx(0.045 + 1.2 * 0.05)
    assert w.cost_of_debt == pytest.approx(10 / 500)
    assert w.equity_weight == pytest.approx(2000 / 2500)
    assert w.wacc == pytest.approx(0.8 * 0.105 + 0.2 * 0.02 * 0.75)
    assert s.base.wacc == pytest.approx(w.wacc)


def test_every_default_has_a_provenance_string():
    s = setup_for()
    assert SOURCE_KEYS <= set(s.sources)
    assert all(isinstance(v, str) and v for v in s.sources.values())
    assert "exit_multiple" not in s.sources
    assert "Effective FY2025 rate 25.0%" in s.sources["tax_rate"]
    assert "3-yr revenue CAGR" in s.sources["growth"] and "FY2022→FY2025" in s.sources["growth"]
    assert "Yahoo 5-yr monthly beta 1.20" == s.sources["beta"]
    assert "Interest expense ÷ average total debt" in s.sources["cost_of_debt"]
    assert "clamped" not in " ".join(s.sources.values())


def test_exit_multiple_passed_through_with_source():
    s = build_setup(ctx_for(base_fin()), {}, 0.045, exit_multiple=11.0, exit_source="Peer median EV/EBITDA 11.0x")
    assert s.base.exit_multiple == 11.0
    assert s.sources["exit_multiple"] == "Peer median EV/EBITDA 11.0x"
    s2 = build_setup(ctx_for(base_fin()), {}, 0.045, exit_multiple=9.0)
    assert s2.sources["exit_multiple"] == "EV/EBITDA"


def test_fcff_steps_and_history():
    s = setup_for(full_fin())
    labels = [st.label for st in s.fcff_steps]
    assert labels[0].startswith("Operating income (EBIT), FY2025") and labels[-1].startswith("= Free cash flow")
    vals = [st.value for st in s.fcff_steps]
    assert vals == pytest.approx([200, -50, 30, -40, -10, 130])     # 200 − 50 + 30 − 40 − 10
    # FY FCFF = op − tax + D&A − capex + ΔWC, every year taxed at its own effective rate (25%)
    assert s.hist_fcff == pytest.approx([105 + 24 - 40 - 10, 120 + 26 - 40 - 10, 135 + 28 - 40 - 10, 130])
    assert s.base.da_pct == pytest.approx((26 / 800 + 28 / 900 + 30 / 1000) / 3)


def test_missing_reinvestment_rows_count_as_zero_with_note():
    s = setup_for()
    by = {st.label: st for st in s.fcff_steps}
    assert by["+ Depreciation & amortization"].value is None
    assert by["+ Depreciation & amortization"].note == "not reported: 0"
    assert s.fcff_steps[-1].value == pytest.approx(200 - 50 - 40)


def test_ttm_basis_preferred_over_fiscal_year():
    fin = full_fin(ttm_income={"Total Revenue": 1100, "Operating Income": 230, "Pretax Income": 220,
                               "Tax Provision": 44, "Interest Expense": 12},
                   ttm_cashflow={"Capital Expenditure": -50, "Change In Working Capital": -10,
                                 "Depreciation And Amortization": 30})
    s = setup_for(fin)
    assert s.basis == "TTM" and s.base.revenue0 == 1100
    assert s.base.margin0 == pytest.approx(230 / 1100) and s.base.tax_rate == pytest.approx(0.20)
    assert "and TTM" in s.sources["target_margin"]


def test_loss_maker_uses_statutory_tax_and_pays_no_tax():
    inc = income_rows()
    inc["Operating Income"] = [-100.0, -80.0, -60.0, -40.0]
    inc["Pretax Income"] = [-110.0, -90.0, -70.0, -50.0]
    s = setup_for(base_fin(income=inc))
    assert s.error is None
    assert s.base.tax_rate == DEFAULT_TAX and "21% US statutory" in s.sources["tax_rate"]
    assert s.fcff_steps[1].value == 0          # − taxes: only on positive EBIT
    assert s.base.margin0 == pytest.approx(-0.10)


# ------------------------------------------------------------------ clamps
@pytest.mark.parametrize("provision, expected", [(80.0, 0.35), (5.0, 0.10)])
def test_tax_rate_clamped(provision, expected):
    inc = income_rows()
    inc["Tax Provision"] = [provision] * 4
    s = setup_for(base_fin(income=inc))
    assert s.base.tax_rate == pytest.approx(expected)
    assert "clamped to" in s.sources["tax_rate"]


def test_growth_clamped_to_30pct():
    inc = income_rows()
    inc["Total Revenue"] = inc["Operating Revenue"] = [1000.0, 300.0, 200.0, 100.0]
    s = setup_for(base_fin(income=inc))
    assert s.base.growth[0] == pytest.approx(0.30)
    assert "clamped to 30%" in s.sources["growth"]


def test_too_little_revenue_history_uses_default_growth():
    inc = {k: v[:1] for k, v in income_rows().items()}
    s = setup_for(base_fin(income=inc))
    assert s.base.growth[0] == pytest.approx(dcf.DEFAULT_TERMINAL_GROWTH + 0.02)
    assert s.sources["growth"].startswith("Not enough revenue history")


def test_target_margin_clamped():
    inc = income_rows()
    inc["Operating Income"] = [800.0, 720.0, 640.0, 560.0]   # 80% margins
    s = setup_for(base_fin(income=inc))
    assert s.base.target_margin == pytest.approx(0.60)
    assert "clamped to 60%" in s.sources["target_margin"]


def test_capex_and_nwc_clamped():
    cf = dict(CASHFLOW)
    cf["Capital Expenditure"] = [-900.0, -900.0, -900.0, -900.0]
    bal = dict(BALANCE)
    bal["Current Assets"] = [5000.0, 5000.0, 5000.0, 5000.0]
    s = setup_for(base_fin(cashflow=cf, balance=bal))
    assert s.base.capex_pct == pytest.approx(0.40)
    assert s.base.nwc_pct == pytest.approx(0.30) and "clamped to 30%" in s.sources["nwc_pct"]


def test_no_current_accounts_sets_nwc_to_zero():
    bal = {k: v for k, v in BALANCE.items() if k not in ("Current Assets", "Current Liabilities")}
    s = setup_for(base_fin(balance=bal))
    assert s.base.nwc_pct == 0.0 and s.sources["nwc_pct"].startswith("No current assets")


def test_beta_missing_defaults_to_market():
    for info in ({}, {"beta": None}, {"beta": float("nan")}):
        s = setup_for(info=info)
        assert s.wacc.beta == BETA_FALLBACK == 1.0
        assert "no beta" in s.sources["beta"]


@pytest.mark.parametrize("raw, expected", [(-0.4, 0.6), (0.2, 0.6), (3.1, 2.0)])
def test_beta_clamped(raw, expected):
    s = setup_for(info={"beta": raw})
    assert s.wacc.beta == pytest.approx(expected)
    assert "clamped to" in s.sources["beta"] and f"{raw:.2f}" in s.sources["beta"]


def test_no_interest_expense_uses_rf_plus_spread():
    inc = {k: v for k, v in income_rows().items() if k != "Interest Expense"}
    s = setup_for(base_fin(income=inc), rf=0.04)
    assert s.wacc.cost_of_debt == pytest.approx(0.04 + KD_SPREAD_FALLBACK)
    assert s.sources["cost_of_debt"].startswith("No interest expense reported")


def test_cost_of_debt_clamped():
    inc = income_rows()
    inc["Interest Expense"] = [200.0] * 4                      # 40% of debt
    s = setup_for(base_fin(income=inc))
    assert s.wacc.cost_of_debt == pytest.approx(0.15) and "clamped to 15%" in s.sources["cost_of_debt"]


def test_wacc_clamped_to_20pct_with_explanation():
    s = setup_for(info={"beta": 2.0}, rf=0.20)
    assert s.wacc.wacc > 0.20 and s.base.wacc == pytest.approx(0.20)
    assert "adjusted to 20.0%" in s.sources["wacc"]
    assert s.base.wacc - s.base.terminal_growth >= dcf.MIN_WACC_SPREAD


# ------------------------------------------------------------------ risk-free / terminal growth
@pytest.mark.parametrize("rf", [None, 0.0, -0.01])
def test_rf_unavailable_falls_back_with_note(rf):
    s = setup_for(rf=rf)
    assert s.rf == RF_FALLBACK and s.wacc.rf == RF_FALLBACK
    assert any("risk-free rate assumed 4.25%" in n for n in s.notes)


def test_terminal_growth_capped_below_rf():
    s = setup_for(rf=0.02)
    assert s.base.terminal_growth == pytest.approx(0.02 - dcf.TG_BELOW_RF)
    assert s.base.growth[-1] > s.base.terminal_growth           # taper approaches but does not reach it
    assert "capped at risk-free" in s.sources["terminal_growth"] and "1.50%" in s.sources["terminal_growth"]
    assert setup_for(rf=0.06).base.terminal_growth == pytest.approx(dcf.DEFAULT_TERMINAL_GROWTH)


def test_base_case_runs():
    res = dcf.run(setup_for(full_fin()).base)
    assert res.error is None and res.equity > 0


# ------------------------------------------------------------------ error paths
def test_no_revenue_is_an_error():
    inc = {k: v for k, v in income_rows().items() if k not in ("Total Revenue", "Operating Revenue")}
    s = setup_for(base_fin(income=inc), rf=None)
    assert s.base is None and s.wacc is None
    assert "revenue" in s.error.lower()
    assert s.rf == RF_FALLBACK and s.notes                     # rf note kept on the error path


def test_no_operating_income_is_an_error():
    inc = {k: v for k, v in income_rows().items() if k not in ("Operating Income", "EBIT")}
    s = setup_for(base_fin(income=inc))
    assert s.base is None and "operating income" in s.error.lower()


def test_ebit_used_when_operating_income_missing():
    inc = {k: v for k, v in income_rows().items() if k != "Operating Income"}
    s = setup_for(base_fin(income=inc))
    assert s.error is None and s.base.margin0 == pytest.approx(210 / 1000)


def test_no_market_cap_is_an_error():
    s = setup_for(price=None, market_cap=None)
    assert s.base is None and "market cap" in s.error.lower()


def test_ttm_only_income_does_not_crash():
    from tests.fin_fixtures import make_fin
    fin = make_fin(ttm_income={"Total Revenue": 1000.0, "Operating Income": 100.0}, balance=BALANCE)
    s = build_setup(ctx_for(fin), {}, 0.04)
    assert s.error is not None or s.base is not None


def test_margin_average_does_not_double_count_latest_fy():
    s = setup_for()
    assert "FY2025 and FY2025" not in s.sources["target_margin"]
