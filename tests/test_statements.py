"""Offline tests for core/statements.py and the pure UI helpers built on it."""
import numpy as np
import pandas as pd
import pytest

from core.statements import (
    avg_series,
    cagr,
    change_vs_abs,
    clean_statement,
    div_series,
    growth,
    latest,
    period_labels,
    revenue,
    row,
    safe_div,
    ttm_flow,
    with_yoy,
    year_ago_index,
    yoy_series,
)
from fin_fixtures import FY, Q, Q_INCOME, annual, income_rows, raw
from ui.fin_charts import money_unit, yoy_changes
from ui.stmt_table import statement_html

TS = pd.Timestamp


# ---------------------------------------------------------------- clean_statement

def test_clean_drops_stub_and_sorts_oldest_first():
    df = clean_statement(raw(income_rows(), FY, stub={"Total Revenue": 600.0}))
    assert list(df.columns) == [TS(d) for d in reversed(FY)]          # stub 2021 dropped
    assert all(dt == np.float64 for dt in df.dtypes)
    assert df.loc["Total Revenue"].tolist() == [700, 800, 900, 1000]


def test_clean_keeps_half_filled_column():
    rows = {"A": [1, 2], "B": [1, 2], "C": [1, 2], "D": [1, None]}
    df = clean_statement(raw(rows, ["2025-12-31", "2024-12-31"], stub={"A": 1, "B": 1}))
    assert len(df.columns) == 3          # stub has 2/4 rows = 50% -> kept (>= threshold)


@pytest.mark.parametrize("bad", [None, pd.DataFrame(), "x", pd.DataFrame({"a": [np.nan]}, index=["r"])])
def test_clean_bad_input_empty(bad):
    assert clean_statement(bad).empty


def test_clean_drops_non_date_columns_and_duplicate_rows():
    df = pd.DataFrame([[1.0, 2.0, 3.0], [9.0, 9.0, 9.0]], index=["Total Revenue", "Total Revenue"],
                      columns=[TS("2025-12-31"), "garbage", TS("2024-12-31")])
    out = clean_statement(df)
    assert list(out.columns) == [TS("2024-12-31"), TS("2025-12-31")]
    assert out.shape == (1, 2) and out.loc["Total Revenue"].tolist() == [3.0, 1.0]


def test_clean_coerces_object_numbers():
    df = pd.DataFrame({TS("2025-12-31"): ["1.5", None]}, index=["A", "B"], dtype=object)
    out = clean_statement(df)
    assert out.loc["A"].iloc[0] == 1.5 and out.dtypes.iloc[0] == np.float64


# ---------------------------------------------------------------- row / revenue

def test_row_fallback_skips_all_nan_name():
    df = annual({"Net Income Common Stockholders": [None] * 4, "Net Income": [5, 4, 3, 2]})
    assert row(df, "net_income").tolist() == [2, 3, 4, 5]


def test_row_missing_is_all_nan_on_columns():
    df = annual({"Total Revenue": [1, 2, 3, 4]})
    s = row(df, "ebitda")
    assert s.isna().all() and list(s.index) == list(df.columns)
    assert row(pd.DataFrame(), "revenue").empty


def test_revenue_fallback_when_total_negative_or_below_gross_profit():
    rows = {"Total Revenue": [-5, 100, 90, 80], "Operating Revenue": [120, 110, 95, 85],
            "Gross Profit": [60, 150, 40, 30]}
    s, patched = revenue(annual(rows))
    assert patched is True
    # oldest -> newest: 80 ok, 90 ok, 100 < GP 150 -> 110, -5 -> 120
    assert s.tolist() == [80, 90, 110, 120]


def test_revenue_no_fallback_when_operating_revenue_also_bad_or_absent():
    s, patched = revenue(annual({"Total Revenue": [-5, 100, 90, 80], "Operating Revenue": [-1, 1, 1, 1]}))
    assert patched is False and s.iloc[-1] == -5
    s, patched = revenue(annual({"Total Revenue": [-5, 100, 90, 80]}))
    assert patched is False and s.tolist() == [80, 90, 100, -5]


def test_revenue_clean_data_not_patched():
    s, patched = revenue(annual(income_rows()))
    assert patched is False and s.tolist() == [700, 800, 900, 1000]


# ---------------------------------------------------------------- small helpers

def test_latest_and_safe_div():
    assert latest(pd.Series([1.0, 2.0, np.nan])) == 2.0
    assert latest(pd.Series([np.nan])) is None and latest(None) is None
    assert safe_div(1, 4) == 0.25
    assert safe_div(1, 0) is None and safe_div(None, 2) is None and safe_div(1, np.nan) is None


def test_div_series_zero_denominator_nan():
    out = div_series(pd.Series([1.0, 2.0]), pd.Series([0.0, 4.0]))
    assert np.isnan(out.iloc[0]) and out.iloc[1] == 0.5


def test_avg_series_first_uses_own_value():
    assert avg_series(pd.Series([10.0, 20.0, 40.0])).tolist() == [10.0, 15.0, 30.0]


@pytest.mark.parametrize("cur, prev, exp", [(110, 100, 0.1), (1, 0, None), (1, -5, None), (None, 1, None)])
def test_growth(cur, prev, exp):
    assert growth(cur, prev) == pytest.approx(exp) if exp is not None else growth(cur, prev) is None


@pytest.mark.parametrize("vals, years, exp", [
    ([100, 110, 121], 2, 0.1),
    ([np.nan, 100, 110, 121], 2, 0.1),          # leading stub NaN ignored
    ([100, 121], 2, None),                        # needs years + 1 points
    ([0, 110, 121], 2, None),                     # start <= 0
    ([100, 110, -1], 2, None),                    # end <= 0
    ([100, 110, 121], 0, None),
    ([50, 100, 110, 121], 2, 0.1),                # uses last value and the one `years` earlier
])
def test_cagr_edges(vals, years, exp):
    got = cagr(pd.Series(vals, dtype=float), years)
    assert (got is None) if exp is None else got == pytest.approx(exp)


def test_cagr_gap_year_not_stretched():
    # FY22=100, FY23 missing, FY24=110, FY25=121: the value 2 years before FY25 is missing
    assert cagr(pd.Series([100, np.nan, 110, 121], dtype=float), 2) is None


def test_cagr_none_series():
    assert cagr(None, 3) is None


def test_yoy_series_prior_nonpositive_nan():
    out = yoy_series(pd.Series([-10.0, 10.0, 15.0]))
    assert np.isnan(out.iloc[0]) and np.isnan(out.iloc[1]) and out.iloc[2] == pytest.approx(0.5)


def test_period_labels():
    cols = [TS("2025-12-31"), TS("2026-03-31"), TS("2026-09-27")]
    assert period_labels(cols) == ["FY2025", "FY2026", "FY2026"]
    assert period_labels(cols, quarterly=True) == ["2025-Q4", "2026-Q1", "2026-Q3"]


# ---------------------------------------------------------------- ttm_flow

def test_ttm_flow_sums_last_four():
    q = clean_statement(raw(Q_INCOME, Q))
    assert ttm_flow(q, "net_income") == 40 + 38 + 36 + 39


def test_ttm_flow_requires_latest_quarter():
    rows = dict(Q_INCOME, **{"Net Income Common Stockholders": [None, 38, 36, 39, 35]})
    q = clean_statement(raw(rows, Q))
    assert ttm_flow(q, "net_income") is None


def test_ttm_flow_gap_or_short_returns_none():
    dates = ["2026-09-30", "2026-06-30", "2025-12-31", "2025-09-30"]   # Q1 2026 missing
    q = clean_statement(raw({"Total Revenue": [1, 2, 3, 4]}, dates))
    assert ttm_flow(q, "revenue") is None
    q3 = clean_statement(raw({"Total Revenue": [1, 2, 3]}, Q[:3]))
    assert ttm_flow(q3, "revenue") is None


# ---------------------------------------------------------------- YoY tables

def test_change_vs_abs_sign_rules():
    assert change_vs_abs(-5, -10) == pytest.approx(0.5)      # loss narrowed
    assert change_vs_abs(-15, -10) == pytest.approx(-0.5)
    assert change_vs_abs(5, -10) is None                     # sign flip
    assert change_vs_abs(-5, 10) is None
    assert change_vs_abs(0, 10) == pytest.approx(-1.0)        # zero is not a flip
    assert change_vs_abs(5, 0) is None and change_vs_abs(None, 1) is None


def test_year_ago_index_matches_by_date():
    cols = [TS(d) for d in ["2025-03-31", "2025-06-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]]
    assert year_ago_index(cols) == [None, None, None, 0, 1, None]


def test_with_yoy_missing_quarter_and_sign_flip():
    dates = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-06-30", "2025-03-31"]
    rows = {"Net Income": [10, 12, -4, 7, -8, -8], "Total Revenue": [130, 120, 110, 100, 100, 100],
            "Empty Row": [None, None, None, None, None, 1]}
    df = clean_statement(raw(rows, dates))
    out = with_yoy(df, max_periods=3)
    names = [r[0] for r in out]
    assert names == ["Total Revenue", "Net Income"]           # reversed; Empty Row has no shown data
    _, v, y = out[0]
    assert v == [110, 120, 130]
    assert y[0] == pytest.approx(0.1) and y[1] == pytest.approx(0.2)
    assert y[2] is None                                       # 2025-09-30 missing: no positional fallback
    _, v, y = out[1]
    assert v == [-4, 12, 10]
    assert y[0] == pytest.approx(0.5)                         # -8 -> -4: loss halved
    assert y[1] is None                                       # -8 -> 12: sign flip
    assert y[2] is None


# ---------------------------------------------------------------- ui pure helpers

@pytest.mark.parametrize("vals, exp", [
    ([1.2e9, None, 5e8], (1e9, "billions")),
    ([-2e12, 1.0], (1e12, "trillions")),
    ([999.0], (1.0, "units")),
    ([1000.0, np.nan], (1e3, "thousands")),
    ([3e6], (1e6, "millions")),
    ([], (1.0, "units")),
    ([None, np.nan], (1.0, "units")),
])
def test_money_unit(vals, exp):
    assert money_unit(vals) == exp


def test_yoy_changes():
    out = yoy_changes([100, 110, None, 50, -10, 20])
    assert out[0] is None and out[1] == pytest.approx(0.1)
    assert out[2] is None and out[3] is None                 # missing side
    assert out[4] == pytest.approx(-1.2)                     # 50 -> -10: prior > 0, plain change
    assert out[5] is None                                    # prior <= 0
    assert len(out) == 6


def test_statement_html_table():
    df = clean_statement(raw(income_rows(), FY))
    html = statement_html(df, quarterly=False, max_periods=3)
    assert html.startswith("<div") and "<table" in html
    assert "FY2025" in html and "FY2023" in html and "FY2022" not in html
    assert '<tr class="key"><td>Total Revenue</td>' in html
    assert "+11.1%" in html                                  # 900 -> 1000


def test_statement_html_quarterly_and_empty():
    df = clean_statement(raw(Q_INCOME, Q))
    html = statement_html(df, quarterly=True)
    assert "2026-Q3" in html and "2025-Q3" in html
    assert "No data" in statement_html(pd.DataFrame(), quarterly=False)
