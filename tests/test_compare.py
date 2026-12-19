"""Offline tests for core/compare.py (table best/worst, factor scores, rebased performance) and its charts."""
import numpy as np
import pandas as pd
import pytest

from core import compare

NY, LDN = "America/New_York", "Europe/London"


def _row(rows, key):
    return next(r for r in rows if r.key == key)


def _closes(values, dates, tz, hour):
    idx = pd.DatetimeIndex(dates).tz_localize(tz) + pd.Timedelta(hours=hour)
    return pd.Series(np.asarray(values, dtype=float), index=idx)


# ---------------------------------------------------------------- build_table
def test_best_worst_higher_and_lower_is_better():
    data = {"A": {"roe": 0.30, "pe": 25.0}, "B": {"roe": 0.10, "pe": 12.0}, "C": {"roe": 0.20, "pe": 40.0}}
    rows = compare.build_table(data)
    roe, pe = _row(rows, "roe"), _row(rows, "pe")
    assert (roe.best, roe.worst) == ("A", "B")
    assert (pe.best, pe.worst) == ("B", "C")          # lower P/E is better
    assert roe.title and pe.group == "Valuation"
    assert [r.key for r in rows] == [m.key for m in compare.METRICS]


def test_less_negative_drawdown_is_best():
    rows = compare.build_table({"A": {"mdd_1y": -0.35}, "B": {"mdd_1y": -0.10}})
    assert (_row(rows, "mdd_1y").best, _row(rows, "mdd_1y").worst) == ("B", "A")


def test_neutral_rows_never_highlighted():
    data = {"A": {"mcap": 3e12, "beta": 1.2, "div_yield": 0.01}, "B": {"mcap": 1e11, "beta": 0.8, "div_yield": 0.04}}
    rows = compare.build_table(data)
    for k in ("mcap", "beta", "div_yield"):
        assert _row(rows, k).best is None and _row(rows, k).worst is None


def test_ties_single_and_all_missing():
    rows = compare.build_table({"A": {"roe": 0.2, "pe": 15.0, "roa": None},
                                "B": {"roe": 0.2, "pe": None, "roa": None}})
    assert (_row(rows, "roe").best, _row(rows, "roe").worst) == (None, None)   # all equal
    assert (_row(rows, "pe").best, _row(rows, "pe").worst) == (None, None)     # single value
    assert _row(rows, "roa").values == {"A": None, "B": None}
    assert _row(rows, "roa").best is None
    # shared top value: no best, unique bottom still flagged worst
    rows = compare.build_table({"A": {"roe": 0.3}, "B": {"roe": 0.3}, "C": {"roe": 0.1}})
    assert (_row(rows, "roe").best, _row(rows, "roe").worst) == (None, "C")


# ---------------------------------------------------------------- metrics_for
def _info(**kw):
    base = {"trailingPE": 30.0, "forwardPE": 25.0, "priceToSalesTrailing12Months": 8.0, "priceToBook": 40.0,
            "enterpriseToEbitda": 22.0, "operatingMargins": 0.30, "profitMargins": 0.25, "returnOnEquity": 1.5,
            "returnOnAssets": 0.2, "revenueGrowth": 0.08, "earningsGrowth": 0.12, "currentRatio": 0.9,
            "debtToEquity": 150.0, "ebitda": 1e11, "totalDebt": 1e11, "totalCash": 5e10, "grossMargins": 0.45,
            "trailingAnnualDividendYield": 0.005, "beta": 1.25, "sector": "Technology"}
    base.update(kw)
    return base


def test_metrics_for_yahoo_shaped_info():
    close = pd.Series(np.linspace(100, 120, 260), index=pd.bdate_range("2025-01-01", periods=260, tz=NY))
    m = compare.metrics_for(_info(), close, 3.5e12)
    assert set(m) == {s.key for s in compare.METRICS}
    assert m["de"] == pytest.approx(1.5)                 # percent -> x
    assert m["nd_ebitda"] == pytest.approx(0.5)
    assert m["beta"] == 1.25 and m["mcap"] == 3.5e12
    start = close.index[-1] - pd.DateOffset(months=12)                  # calendar 1Y, as on the price chart
    assert m["ret_1y"] == pytest.approx(close.iloc[-1] / close[close.index >= start].iloc[0] - 1)
    assert m["mdd_1y"] == 0.0 and m["vol_1y"] is not None


def test_metrics_for_drops_non_positive_multiples_and_banks():
    m = compare.metrics_for(_info(trailingPE=-5.0, priceToBook=0.0, sector="Financial Services"), None, None)
    assert m["pe"] is None and m["pb"] is None
    assert m["ev_ebitda"] is None and m["current"] is None and m["nd_ebitda"] is None
    assert m["ret_1y"] is None and m["mcap"] is None


def test_metrics_for_empty_info_and_short_history():
    close = pd.Series(np.linspace(10, 11, 50), index=pd.bdate_range("2026-01-01", periods=50, tz=NY))
    m = compare.metrics_for({}, close, None)
    assert all(v is None for v in m.values())


# ---------------------------------------------------------------- scores
def test_anchor_score_linear_and_clipped():
    assert compare.anchor_score(25.0, 40.0, 10.0) == pytest.approx(50.0)     # P/E halfway
    assert compare.anchor_score(5.0, 40.0, 10.0) == 100.0                    # clipped at best
    assert compare.anchor_score(80.0, 40.0, 10.0) == 0.0                     # clipped at worst
    assert compare.anchor_score(0.25, -0.10, 0.25) == 100.0                  # exactly at best anchor
    assert compare.anchor_score(None, 0, 1) is None


def test_scores_mean_of_available_and_bank_like():
    data = {"A": {"pe": 25.0, "ev_ebitda": 6.0, "ps": None, "rev_growth": 0.075, "eps_growth": None,
                  "op_margin": 0.35, "net_margin": 0.0, "roe": None, "current": 2.0, "de": 0.0, "nd_ebitda": 4.0},
            "BANK": {"pe": 10.0, "ev_ebitda": None, "ps": None, "roe": 0.15, "de": None, "current": None,
                     "nd_ebitda": None}}
    sc = compare.scores(data)
    assert sc["A"]["valuation"] == pytest.approx(75.0)          # mean(50, 100)
    assert sc["A"]["growth"] == pytest.approx(50.0)
    assert sc["A"]["profitability"] == pytest.approx(50.0)      # mean(100, 0)
    assert sc["A"]["health"] == pytest.approx(200 / 3)
    assert sc["BANK"]["valuation"] == 100.0                     # EV metric drops out
    assert sc["BANK"]["growth"] is None and sc["BANK"]["health"] is None
    assert compare.strongest(sc["BANK"]) == ("valuation", 100.0)
    assert compare.strongest({"valuation": None}) is None


# ---------------------------------------------------------------- perf_frame
def _two_exchanges():
    # US closed Jan 19 (MLK); London closed Jan 20 (made-up holiday); London starts later.
    us_dates = ["2026-01-14", "2026-01-15", "2026-01-16", "2026-01-20", "2026-01-21", "2026-01-22"]
    uk_dates = ["2026-01-15", "2026-01-16", "2026-01-19", "2026-01-21", "2026-01-22"]
    us = _closes([50, 100, 110, 120, 121, 132], us_dates, NY, 16)
    uk = _closes([200, 210, 220, 230, 240], uk_dates, LDN, 16.5)
    return us, uk


def test_perf_frame_alignment_ffill_and_rebase():
    us, uk = _two_exchanges()
    f = compare.perf_frame({"US": us, "UK": uk}, None)
    assert list(f.columns) == ["US", "UK"]
    assert f.index.tz is None and f.index[0] == pd.Timestamp("2026-01-15")    # first date both have data
    assert f.iloc[0].tolist() == [100.0, 100.0]
    assert f.loc["2026-01-19", "US"] == pytest.approx(110.0)                    # US holiday carried forward
    assert f.loc["2026-01-20", "UK"] == pytest.approx(110.0)                    # UK holiday carried forward
    assert f.loc["2026-01-22"].tolist() == pytest.approx([132.0, 120.0])
    assert f.notna().all().all()
    rets = compare.perf_returns(f)
    assert rets["US"] == pytest.approx(0.32) and rets["UK"] == pytest.approx(0.20)


def test_perf_frame_uses_local_dates_not_utc():
    # Yahoo stamps non-US daily bars at local midnight: 00:00 Tokyo is 15:00 UTC the PREVIOUS day,
    # so a UTC-date alignment would put the Tokyo bars one day early and mis-pair them with New York.
    jp = _closes([10, 11], ["2026-01-15", "2026-01-16"], "Asia/Tokyo", 0)
    us = _closes([1, 2], ["2026-01-15", "2026-01-16"], NY, 0)
    f = compare.perf_frame({"JP": jp, "US": us}, None)
    assert list(f.index) == [pd.Timestamp("2026-01-15"), pd.Timestamp("2026-01-16")]
    assert f.loc["2026-01-16"].tolist() == pytest.approx([110.0, 200.0])


def test_perf_frame_months_slice():
    idx = pd.bdate_range("2024-01-01", "2026-06-30", tz=NY) + pd.Timedelta(hours=16)
    a = pd.Series(np.linspace(100, 200, len(idx)), index=idx)
    b = pd.Series(np.linspace(50, 60, len(idx)), index=idx)
    f = compare.perf_frame({"A": a, "B": b}, 6)
    assert f.index[0] >= pd.Timestamp("2025-12-30") and f.index[-1] == pd.Timestamp("2026-06-30")
    assert f.iloc[0].tolist() == [100.0, 100.0]
    full = compare.perf_frame({"A": a, "B": b}, None)
    assert full.index[0] == pd.Timestamp("2024-01-01")


def test_perf_frame_empty_and_no_overlap():
    assert compare.perf_frame({}, 12).empty
    a = _closes([1, 2], ["2020-01-02", "2020-01-03"], NY, 16)
    b = _closes([1, 2], ["2026-01-02", "2026-01-05"], NY, 16)
    assert compare.perf_frame({"A": a, "B": b}, 6).empty       # A ended long before the window


# ---------------------------------------------------------------- charts (no streamlit runtime needed)
def test_charts_use_neutral_colors():
    from ui import compare_charts, theme
    us, uk = _two_exchanges()
    fig = compare_charts.perf_chart(compare.perf_frame({"US": us, "UK": uk}, None), {"US": "USD", "UK": "GBp"})
    colors = {t.line.color for t in fig.data}
    assert colors <= set(theme.NEUTRAL_SERIES) and not colors & {theme.GREEN, theme.RED}
    assert fig.data[1].name == "UK (GBp)"
    rad = compare_charts.radar({"A": {"valuation": 50.0, "growth": None, "profitability": 80.0, "health": 20.0}})
    assert rad.data[0].r[1] == 0.0 and rad.data[0].text[1] == "N/A" and len(rad.data[0].r) == 5


def test_perf_frame_stale_series_not_carried_forward():
    idx = pd.bdate_range("2026-01-01", "2026-03-31", tz=NY)
    live = pd.Series(np.linspace(100, 130, len(idx)), index=idx)
    dead = live[live.index <= pd.Timestamp("2026-02-02", tz=NY)]          # stopped trading Feb 2
    f = compare.perf_frame({"LIVE": live, "DEAD": dead}, None)
    assert f.loc["2026-02-12", "DEAD"] == pytest.approx(f.loc["2026-02-02", "DEAD"])   # ≤ 10 days: carried
    assert f.loc["2026-02-13":, "DEAD"].isna().all()                       # > 10 days: gap, not a flat line
    assert f["LIVE"].notna().all()
    assert compare.perf_returns(f)["DEAD"] == pytest.approx(f.loc["2026-02-02", "DEAD"] / 100 - 1)


def test_perf_frame_drops_bad_closes_and_empty_series():
    idx = pd.bdate_range("2026-01-01", periods=5)
    bad = pd.Series([0.0, 10.0, 11.0, -1.0, 12.0], index=idx)               # zero / negative = bad data
    ok = pd.Series([5.0, 5.0, 6.0, 6.0, 7.0], index=idx)
    f = compare.perf_frame({"BAD": bad, "OK": ok, "NONE": pd.Series([np.nan] * 5, index=idx)}, None)
    assert list(f.columns) == ["BAD", "OK"] and f.index[0] == idx[1]
    assert f.iloc[0].tolist() == [100.0, 100.0] and (f > 0).all().all()


def test_build_table_nan_is_missing_and_metrics_for_odd_info():
    rows = compare.build_table({"A": {"roe": float("nan")}, "B": {"roe": 0.1}})
    assert _row(rows, "roe").values["A"] is None and _row(rows, "roe").best is None
    m = compare.metrics_for({"trailingPE": "Infinity", "debtToEquity": -5.0, "beta": "n/a"}, None, float("nan"))
    assert m["pe"] is None and m["de"] is None and m["beta"] is None and m["mcap"] is None


def test_price_metrics_needs_most_of_a_year():
    idx = pd.bdate_range("2025-01-01", periods=240, tz=NY)                 # 240 ≥ 0.9 × 252 → computed
    m = compare.price_metrics(pd.Series(np.linspace(10, 12, 240), index=idx))
    assert m["vol_1y"] is not None and m["mdd_1y"] == 0.0
    assert m["ret_1y"] is None                       # ~11 calendar months: not a 1-year return
    short = pd.Series(np.linspace(10, 12, 200), index=idx[:200])           # 200 < 227 → N/A
    assert all(v is None for v in compare.price_metrics(short).values())
    falling = pd.Series([100.0, 80.0, 90.0] * 100, index=pd.bdate_range("2025-01-01", periods=300, tz=NY))
    assert compare.price_metrics(falling)["mdd_1y"] == pytest.approx(-0.2)


def test_scores_identical_inputs_and_all_missing():
    sc = compare.scores({"A": {}, "B": {"pe": 40.0, "rev_growth": -0.5, "op_margin": -0.1, "de": 5.0}})
    assert all(v is None for v in sc["A"].values())
    assert sc["B"] == {"valuation": 0.0, "growth": 0.0, "profitability": 0.0, "health": 0.0}   # clipped at 0
    assert set(compare.FACTORS) == set(compare.SCORE_ANCHORS)
    for anchors in compare.SCORE_ANCHORS.values():
        assert all(k in compare.SPEC_BY_KEY for k in anchors)


# ---------------------------------------------------------------- UI helpers (pure, no streamlit runtime)
def _prof(sym, ccy):
    from core.models import CompanyProfile
    return CompanyProfile(symbol=sym, name=f"{sym} <Inc>", quote_type="EQUITY", currency=ccy)


def test_table_html_colors_arrows_and_hover():
    from ui import theme
    from ui.sections import compare as ui_cmp
    data = {"A": {"roe": 0.3, "mcap": 2e12, "pe": 20.0}, "B": {"roe": 0.1, "mcap": 5e10, "pe": None}}
    html = ui_cmp.table_html([_prof("A", "USD"), _prof("B", "GBp")], compare.build_table(data))
    assert f'color:{theme.GREEN}">{theme.UP_ARROW} 30.0%' in html
    assert f'color:{theme.RED}">{theme.DOWN_ARROW} 10.0%' in html
    assert html.count(theme.GREEN) == 1 and html.count(theme.RED) == 1     # pe has one value; mcap is neutral
    assert "2.0T USD" in html and "50.0B GBP" in html                       # GBp quote → major unit for caps
    assert "&lt;Inc&gt;" in html and "<Inc>" not in html                     # names escaped
    assert 'title="Yahoo returnOnEquity (TTM)"' in html and "N/A" in html
    assert "Best of the group" not in html                                   # row formula hover not shadowed


def test_parse_and_perf_takeaway():
    from ui.sections import compare as ui_cmp
    assert ui_cmp._parse("aapl, msft,brk.b,,AAPL") == ["AAPL", "MSFT", "BRK-B"]
    assert ui_cmp._parse(["a", "b", "c", "d", "e"]) == ["A", "B", "C", "D"]
    assert ui_cmp._parse(None) == []
    assert ui_cmp.perf_takeaway({"A": 0.12, "B": -0.03, "C": 0.0}) == "best A ▲ +12.0%, worst B ▼ -3.0%"
    assert "worst" not in ui_cmp.perf_takeaway({"A": 0.1, "B": 0.1})


def test_div_yield_prefers_percent_field_for_sub_unit_quotes():
    # SHEL.L-shaped info: trailing yield mixes a GBP dividend with a GBp price (100x too small).
    shel = {"trailingAnnualDividendYield": 0.00043, "dividendYield": 3.36, "currency": "GBp"}
    assert compare.metrics_for(shel, None, None)["div_yield"] == pytest.approx(0.0336)
    assert compare.metrics_for({"trailingAnnualDividendYield": 0.02}, None, None)["div_yield"] == 0.02
