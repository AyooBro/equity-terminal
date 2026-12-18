"""Offline tests for core/ratio_context.py, core/ratios.py, core/ratios_extra.py and core/trends.py."""
import pandas as pd
import pytest

from core.ratio_context import asof, quote_major
from core.ratios import NM_BANK, efficiency, health, profitability, valuation
from core.ratios_extra import compute_ratios, dividends_group, growth
from core.trends import trend_frame
from fin_fixtures import BALANCE, CASHFLOW, Q_INCOME, base_fin, by_key, closes, ctx_for, income_rows, make_fin

TS = pd.Timestamp
NOW = TS("2026-12-18")


# ---------------------------------------------------------------- currency helpers

@pytest.mark.parametrize("ccy, exp", [("GBp", ("GBP", 0.01)), ("GBX", ("GBP", 0.01)), ("ILA", ("ILS", 0.01)),
                                      ("usd", ("USD", 1.0)), (None, (None, 1.0))])
def test_quote_major(ccy, exp):
    assert quote_major(ccy) == exp


def test_asof_looks_back_at_most_10_days():
    s = closes({"2025-12-24": 5.0, "2026-01-05": 6.0})
    assert asof(s, TS("2025-12-31")) == 5.0
    assert asof(s, TS("2026-01-20")) is None          # 15 days stale
    assert asof(s, TS("2025-12-01")) is None and asof(None, TS("2025-12-31")) is None


def test_gbp_subunit_with_fx():
    # BP.L style: statements in USD, quote in pence, marketCap already in GBP (major unit)
    fin = base_fin(currency="USD")
    fx = closes({"2025-12-31": 1.2, "2026-12-17": 1.25})
    px = closes({"2025-12-31": 400.0})                  # pence
    ctx = ctx_for(fin, price=500.0, market_cap=500.0, quote_ccy="GBp", fx=fx, closes_s=px)
    assert ctx.fx_now == 1.25
    assert ctx.price_fin == pytest.approx(500 * 0.01 * 1.25)
    assert ctx.mcap == pytest.approx(500 * 1.25)       # NOT multiplied by 0.01
    assert ctx.share_factor == 1.0                     # 625 / (6.25 x 100 shares) = 1
    assert ctx.mcap_hist[TS("2025-12-31")] == pytest.approx(400 * 0.01 * 1.2 * 100)   # FX as of FY end


def test_gbp_subunit_same_currency_no_fx_needed():
    ctx = ctx_for(base_fin(currency="GBP"), price=2000.0, market_cap=2000.0, quote_ccy="GBp")
    assert ctx.fx_now == 1.0 and ctx.price_fin == pytest.approx(20.0) and ctx.share_factor == 1.0


def test_missing_fx_disables_price_ratios():
    ctx = ctx_for(base_fin(currency="TWD"), price=100.0, market_cap=1e6, quote_ccy="USD", fx=None)
    assert ctx.fx_now is None and ctx.mcap is None and ctx.price_fin is None
    assert any("FX" in n for n in ctx.notes)
    pe = by_key(valuation(ctx, {}))["pe"]
    assert pe.value is None and pe.note


def test_adr_share_factor_rescales_history():
    fin = base_fin()
    px = closes({"2024-12-31": 10.0, "2025-12-31": 12.0})
    # quoted share = 5 statement shares: mcap 2000 vs price 100 x 100 shares -> factor 0.2
    ctx = ctx_for(fin, price=100.0, market_cap=2000.0, closes_s=px)
    assert ctx.share_factor == pytest.approx(0.2)
    assert ctx.mcap_hist[TS("2025-12-31")] == pytest.approx(12 * 100 * 0.2)
    assert ctx.mcap_hist[TS("2024-12-31")] == pytest.approx(10 * 100 * 0.2)
    assert pd.isna(ctx.mcap_hist[TS("2023-12-31")])     # no close near that date


def test_share_factor_inside_band_not_applied():
    ctx = ctx_for(base_fin(), price=20.0, market_cap=2200.0, closes_s=closes({"2025-12-31": 10.0}))
    assert ctx.share_factor == 1.0                     # 1.1 is inside 0.8-1.25
    assert ctx.mcap_hist[TS("2025-12-31")] == pytest.approx(1000.0)


def test_mcap_derived_when_yahoo_missing():
    ctx = ctx_for(base_fin(), price=20.0, market_cap=None)
    assert ctx.mcap == pytest.approx(2000.0)


# ---------------------------------------------------------------- TTM chain

def test_ttm_prefers_trailing_frame():
    fin = base_fin(q_income=Q_INCOME, ttm_income={"Total Revenue": 1111, "Net Income Common Stockholders": 177})
    ctx = ctx_for(fin)
    assert ctx.ttm("net_income") == (177.0, "TTM")
    assert ctx.ttm("revenue") == (1111.0, "TTM")


def test_ttm_quarter_sum_then_latest_fy():
    ctx = ctx_for(base_fin(q_income=Q_INCOME))
    assert ctx.ttm("net_income") == (40 + 38 + 36 + 39, "TTM")
    assert ctx.ttm("operating_income") == (54 + 52 + 50 + 51, "TTM")
    assert ctx.ttm("ebitda") == (260.0, "FY2025")             # not in quarterlies -> FY column


def test_ttm_latest_quarter_missing_falls_to_fy():
    q = dict(Q_INCOME, **{"Net Income Common Stockholders": [None, 38, 36, 39, 35]})
    ctx = ctx_for(base_fin(q_income=q))
    assert ctx.ttm("net_income") == (150.0, "FY2025")


def test_ttm_never_uses_stale_older_fy():
    inc = income_rows()
    inc["EBITDA"] = [None, 240, 220, 200]                       # missing in latest FY only
    ctx = ctx_for(base_fin(income=inc))
    assert ctx.ttm("ebitda") == (None, "FY2025")
    assert ctx.ttm("dividends_paid") == (-50.0, "FY2025")       # cash-flow key uses cash-flow frames


def test_ttm_revenue_uses_quarter_sum_like_other_flows():
    ctx = ctx_for(base_fin(q_income=Q_INCOME))
    assert ctx.ttm("revenue") == (270 + 260 + 250 + 255, "TTM")


# ---------------------------------------------------------------- balance sheet

def test_bs_avg_uses_year_earlier_quarter():
    qb = {"Stockholders Equity": [1200, 1150, 1100, 1000, 980], "Total Assets": [1, 1, 1, 1, 1]}
    ctx = ctx_for(base_fin(q_balance=qb))
    assert ctx.bs_latest("equity") == 1200
    assert ctx.bs_date() == TS("2026-09-30")
    assert ctx.bs_avg("equity") == pytest.approx((1200 + 980) / 2)   # 2025-09-30, 365 days earlier


def test_bs_avg_latest_alone_without_year_ago():
    fin = make_fin(income=income_rows(), balance={"Stockholders Equity": [1000]})
    assert ctx_for(fin).bs_avg("equity") == 1000.0
    assert ctx_for(fin).bs_avg("inventory") is None


# ---------------------------------------------------------------- core ratios

def test_headline_ratios_basic():
    ctx = ctx_for(base_fin())
    r = by_key(valuation(ctx, {"forwardPE": -3, "pegRatio": 1.5}) + profitability(ctx) + health(ctx)
               + efficiency(ctx))
    assert r["pe"].value == pytest.approx(2000 / 150) and r["pe"].basis == "FY2025"
    assert r["ps"].value == pytest.approx(2.0) and r["pb"].value == pytest.approx(2.0)
    assert r["fwd_pe"].value is None and "negative" in r["fwd_pe"].note
    assert r["peg"].value == 1.5
    assert r["ev_ebitda"].value == pytest.approx((2000 + 500 - 200) / 260)
    assert r["roe"].value == pytest.approx(150 / 950)
    assert r["roic"].value == pytest.approx(210 * 0.75 / 1450)
    assert r["gross_margin"].value == pytest.approx(0.4)
    assert r["current"].value == 2.0 and r["quick"].value == pytest.approx((200 + 150) / 300)   # (cash&STI + AR) / CL
    assert r["de"].value == 0.5 and r["int_cov"].value == 21.0
    assert r["nd_ebitda"].value == pytest.approx(300 / 260)
    assert r["asset_turnover"].value == pytest.approx(1000 / 1900)
    assert r["dso"].value == pytest.approx(145 * 365 / 1000)
    assert r["fcf_conv"].value == pytest.approx(180 / 150)
    assert r["pe"].history_labels == ["FY2022", "FY2023", "FY2024", "FY2025"]


def test_negative_equity_nm():
    bal = dict(BALANCE, **{"Stockholders Equity": [-100, -50, 800, 700]})
    ctx = ctx_for(base_fin(balance=bal))
    r = by_key(valuation(ctx, {}) + profitability(ctx) + health(ctx))
    for k in ("pb", "roe", "de"):
        assert r[k].value is None and r[k].note == "n/m: negative equity", k


def test_net_loss_pe_none():
    inc = income_rows()
    inc["Net Income Common Stockholders"] = [-20, 135, 120, 105]
    ctx = ctx_for(base_fin(income=inc))
    r = by_key(valuation(ctx, {}) + efficiency(ctx))
    assert r["pe"].value is None and r["pe"].note == "n/m: net loss"
    assert r["fcf_conv"].value is None and r["fcf_conv"].note == "n/m: net loss"
    assert r["pe"].history[-1] is None and r["pe"].history[0] is None   # no closes -> empty mcap_hist


def test_bank_nm_notes():
    ctx = ctx_for(base_fin(), is_financial=True)
    r = by_key(compute_ratios(ctx, {}, None, 20.0, NOW))
    for k in ("ev_ebitda", "ev_sales", "gross_margin", "roic", "current", "quick", "nd_ebitda", "int_cov",
              "asset_turnover", "inv_turnover", "dso", "fcf_conv", "fcf_growth"):
        assert r[k].value is None, k
        assert r[k].note == NM_BANK, k
    assert r["de"].value == 0.5 and "Deposit-funded" in r["de"].note
    assert r["pe"].value is not None and r["roe"].value is not None


def test_no_market_cap_notes_on_price_ratios():
    ctx = ctx_for(base_fin(), price=None, market_cap=None)
    r = by_key(valuation(ctx, {}))
    assert r["pe"].value is None and r["pe"].note == "Market cap unavailable"
    assert r["fwd_pe"].note is None                    # Yahoo-based, unaffected


def test_ebitda_fallback_ebit_plus_da():
    inc = income_rows()
    del inc["EBITDA"]
    inc["Reconciled Depreciation"] = [30, 30, 30, 30]
    ctx = ctx_for(base_fin(income=inc))
    assert by_key(health(ctx))["nd_ebitda"].value == pytest.approx(300 / 240)


# ---------------------------------------------------------------- growth & dividends

def test_growth_ratios():
    r = by_key(growth(ctx_for(base_fin())))
    assert r["rev_growth"].value == pytest.approx(1000 / 900 - 1)
    assert r["rev_growth"].basis == "FY2025 YoY" and r["rev_growth"].peer_basis == "yahoo"
    assert "3y CAGR +12.6%" in r["rev_growth"].note and "5y CAGR N/A" in r["rev_growth"].note
    assert r["fcf_growth"].value == pytest.approx(180 / 160 - 1)


def test_growth_prior_nonpositive_note():
    inc = income_rows()
    inc["Diluted EPS"] = [1.0, -0.5, 1.2, 1.05]
    r = by_key(growth(ctx_for(base_fin(income=inc))))
    assert r["eps_growth"].value is None and "prior year ≤ 0" in r["eps_growth"].note


def _quarterly_divs(per_year: dict[int, float]) -> pd.Series:
    out = {}
    for y, total in per_year.items():
        for m in (3, 6, 9, 12):
            out[TS(f"{y}-{m:02d}-15", tz="America/New_York")] = total / 4
    return pd.Series(out).sort_index()


def test_dividends_none_paid():
    cf = {k: v for k, v in CASHFLOW.items() if k != "Cash Dividends Paid"}
    ctx = ctx_for(base_fin(cashflow=cf))
    r = by_key(dividends_group(ctx, pd.Series(dtype=float), 20.0, NOW))
    assert r["div_yield"].value == 0.0 and r["payout"].value == 0.0
    assert r["div_growth"].value is None and r["div_growth"].note == "No dividend history"
    assert all(x.peer_basis == "none" for x in r.values())


def test_dividends_yield_and_5y_growth():
    divs = _quarterly_divs({2020: 1.0, 2021: 1.1, 2022: 1.21, 2023: 1.331, 2024: 1.4641, 2025: 1.61051, 2026: 2.0})
    r = by_key(dividends_group(ctx_for(base_fin()), divs, 20.0, NOW))
    assert r["div_yield"].value == pytest.approx(2.0 / 20.0)      # 4 payments in the last 365 days
    assert r["div_growth"].value == pytest.approx(0.10)
    assert r["div_growth"].history_labels == [str(y) for y in range(2020, 2026)]
    # per-share payout: TTM DPS / TTM diluted EPS (cash-flow quarters can hold 5 payments)
    assert r["payout"].value == pytest.approx(2.0 / 1.5) and r["div_yield"].peer_basis == "same"


def test_dividend_growth_needs_both_endpoint_years():
    divs = _quarterly_divs({2021: 1.0, 2022: 1.1, 2023: 1.2, 2024: 1.3, 2025: 1.4, 2026: 1.5})
    r = by_key(dividends_group(ctx_for(base_fin()), divs, 20.0, NOW))
    assert r["div_growth"].value is None and r["div_growth"].note == "Needs dividends in 2020 and 2025"


def test_dividends_fetch_failed_uses_cash_paid():
    r = by_key(dividends_group(ctx_for(base_fin()), None, 20.0, NOW))
    assert r["div_yield"].value == pytest.approx(50 / 2000)
    assert r["div_yield"].note == "Dividend history unavailable"
    assert r["payout"].value == pytest.approx(50 / 150)   # no DPS -> cash dividends / net income


# ---------------------------------------------------------------- trends

def test_trend_frame_adds_ttm_when_newer():
    fin = base_fin(q_income=Q_INCOME, ttm_income={"Total Revenue": 1035, "Net Income Common Stockholders": 153,
                                                  "Gross Profit": 414})
    df = trend_frame(ctx_for(fin))
    assert list(df.index) == ["FY2022", "FY2023", "FY2024", "FY2025", "TTM"]
    assert df.loc["TTM", "revenue"] == 1035 and df.loc["TTM", "gross_margin"] == pytest.approx(0.4)
    assert df.loc["FY2025", "fcf_margin"] == pytest.approx(0.18)


def test_trend_frame_ttm_from_quarters_consistent():
    df = trend_frame(ctx_for(base_fin(q_income=Q_INCOME)))
    assert df.loc["TTM", "revenue"] == 270 + 260 + 250 + 255
    assert df.loc["TTM", "net_margin"] == pytest.approx(153 / 1035)


def test_trend_frame_no_ttm_when_not_newer():
    q_dates = ["2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31"]
    q = {k: v[:4] for k, v in Q_INCOME.items()}
    df = trend_frame(ctx_for(base_fin(q_income=q, q_dates=q_dates)))
    assert "TTM" not in df.index and len(df) == 4
    assert "TTM" not in trend_frame(ctx_for(base_fin())).index
    assert list(trend_frame(ctx_for(base_fin()), max_years=2).index) == ["FY2024", "FY2025"]


def test_trend_frame_empty_income():
    df = trend_frame(ctx_for(make_fin(balance=BALANCE)))
    assert df.empty and "revenue" in df.columns
