"""core/football, core/valuation glue, and smoke tests for ui/val_charts figure builders (offline)."""
from dataclasses import replace

import plotly.graph_objects as go
import pytest

from core import dcf, football, valuation
from core.comps import Implied, implied_all
from core.football import Bar
from core.models import Ratio
from tests.fin_fixtures import base_fin, ctx_for, peers_with, snap
from ui import theme, val_charts

BASE = dcf.Assumptions(revenue0=1000.0, margin0=0.20, growth=(0.10,) * 5, target_margin=0.20, tax_rate=0.25,
                       capex_pct=0.05, da_pct=0.05, nwc_pct=0.10, wacc=0.10, terminal_growth=0.02,
                       net_debt=100.0, minority=0.0, exit_multiple=10.0)
INFO = {"targetLowPrice": 15.0, "targetHighPrice": 30.0, "targetMeanPrice": 24.0, "numberOfAnalystOpinions": 12}


def imp(key, label, low, mid, high, mult=(10.0, 12.0, 14.0), n=5):
    return Implied(key=key, label=label, low=low, mid=mid, high=high, multiples=mult, n=n)


IMPLIED = [imp("pe", "P/E", 18.0, 21.0, 24.0), imp("fwd_pe", "Forward P/E", 24.0, 28.0, 32.0),
           imp("ev_ebitda", "EV/EBITDA", 12.0, 15.0, 18.0), imp("ev_sales", "EV/Sales", 5.0, 6.0, 7.0),
           imp("ps", "P/S", 9.0, 10.0, 11.0), imp("pb", "P/B", 1.0, 2.0, 3.0)]


def ratio(key, value):
    return Ratio(key=key, label=key, group="g", value=value)


# ------------------------------------------------------------------ football field
def test_football_order_and_methods():
    bars = football.build((16.0, 20.0, 26.0), IMPLIED, INFO, 12.0, 28.0)
    assert [b.label for b in bars] == ["DCF", "Comps · P/E", "Comps · EV/EBITDA", "Comps · P/S",
                                       "Analyst targets", "52-week range"]
    assert [b.group for b in bars] == ["DCF", "Comps", "Comps", "Comps", "Analysts", "Market"]
    pe = bars[1]
    assert (pe.low, pe.mid, pe.high) == (18.0, 21.0, 24.0)
    assert "median 12.0x" in pe.note and "n=5" in pe.note
    assert bars[-1].mid is None and (bars[-1].low, bars[-1].high) == (12.0, 28.0)


def test_football_analyst_bar():
    a = football.build(None, [], INFO, None, None)
    assert len(a) == 1 and a[0].label == "Analyst targets"
    assert (a[0].low, a[0].mid, a[0].high) == (15.0, 24.0, 30.0) and "12 analysts" in a[0].note
    no_n = football.build(None, [], {k: v for k, v in INFO.items() if k != "numberOfAnalystOpinions"}, None, None)
    assert no_n[0].note == "low–high, mean marked"
    assert football.build(None, [], {"targetMeanPrice": 24.0}, None, None) == []
    assert football.build(None, [], {"targetLowPrice": float("nan"), "targetHighPrice": 30.0}, None, None) == []


def test_football_drops_non_positive_and_floors_low():
    bars = football.build((-10.0, -5.0, 0.0), [], {}, None, None)
    assert bars == []                                              # high <= 0 dropped
    assert football.build((-4.0, -1.0, 12.0), [], {}, None, None) == []   # n/m DCF range: no bar at all
    bars = football.build(None, [], {"targetLowPrice": -4.0, "targetHighPrice": 12.0}, None, None)
    t_bar = bars[0]
    assert t_bar.low == 0.0 and t_bar.high == 12.0 and t_bar.mid is None
    assert t_bar.note.endswith("(low end floored at 0)")


def test_football_swaps_inverted_range_and_skips_failed_methods():
    bars = football.build((30.0, 20.0, 10.0), [Implied(key="pe", label="P/E", note="excluded: net loss")],
                          {}, 28.0, 12.0)
    assert [(b.label, b.low, b.high) for b in bars] == [("DCF", 10.0, 30.0), ("52-week range", 12.0, 28.0)]
    assert football.build(None, [], {}, None, None) == []
    assert football.build((None, None, None), [], {}, None, 10.0) == []


def test_football_drops_comps_bar_with_negative_high():
    neg = imp("ev_ebitda", "EV/EBITDA", -9.0, -6.0, -3.0)
    assert [b.label for b in football.build(None, [neg], {}, None, None)] == []


# ------------------------------------------------------------------ valuation glue
def test_subject_values_keys_and_sources():
    ratios = [ratio("pe", 13.3), ratio("ev_ebitda", 8.9), ratio("op_margin", 0.2), ratio("roe", 0.15)]
    vals = valuation.subject_values(ratios, {"revenueGrowth": 0.12, "trailingPE": 99.0})
    assert set(vals) == {"pe", "fwd_pe", "ev_ebitda", "ev_sales", "ps", "pb", "op_margin", "net_margin",
                         "rev_growth"}
    assert vals["pe"] == 13.3 and vals["ev_ebitda"] == 8.9 and vals["op_margin"] == 0.2
    assert vals["fwd_pe"] is None and vals["ps"] is None
    assert vals["rev_growth"] == 0.12                              # Yahoo MRQ basis
    assert valuation.subject_values([], {})["rev_growth"] is None


def test_subject_metrics_from_statements():
    s = valuation.subject_metrics(ctx_for(base_fin()), {"forwardPE": 11.5}, 20.0, False)
    assert (s.price, s.mcap, s.net_income, s.revenue, s.ebitda, s.book) == (20.0, 2000.0, 150.0, 1000.0, 260.0,
                                                                              1000.0)
    assert s.net_claims == pytest.approx(500 - 200) and s.fwd_pe == 11.5 and not s.is_financial
    s2 = valuation.subject_metrics(ctx_for(base_fin()), {"forwardPE": float("nan")}, 20.0, True)
    assert s2.fwd_pe is None and s2.is_financial
    peers = [snap(f"P{n}", pe=12.0 + n, ev_ebitda=9.0 + n, ps=2.0 + n) for n in range(3)]
    ok = {i.key for i in implied_all(s, peers) if i.ok}
    assert ok == {"pe", "ev_ebitda", "ps"}


def test_exit_multiple_peer_median_first():
    m, src = valuation.exit_multiple(peers_with("ev_ebitda", [10.0, 12.0, 14.0]), [ratio("ev_ebitda", 20.0)])
    assert m == 12.0 and src == "Peer median EV/EBITDA 12.0x (n=3)"


@pytest.mark.parametrize("vals, expected", [([40.0, 50.0, 60.0], 30.0), ([1.0, 2.0, 3.0], 4.0)])
def test_exit_multiple_peer_median_clamped(vals, expected):
    m, src = valuation.exit_multiple(peers_with("ev_ebitda", vals), [])
    assert m == expected and f"clamped to {expected:.0f}x" in src


@pytest.mark.parametrize("own, expected", [(15.0, 15.0), (50.0, 30.0), (2.5, 4.0)])
def test_exit_multiple_falls_back_to_own(own, expected):
    m, src = valuation.exit_multiple(peers_with("ev_ebitda", [10.0, 12.0]), [ratio("ev_ebitda", own)])
    assert m == expected and src.startswith(f"Company's current EV/EBITDA {own:.1f}x (too few peers)")
    assert ("clamped" in src) == (own != expected)


@pytest.mark.parametrize("ratios", [[], [ratio("ev_ebitda", None)], [ratio("ev_ebitda", -3.0)],
                                    [ratio("ev_ebitda", 0.0)]])
def test_exit_multiple_none_available(ratios):
    m, src = valuation.exit_multiple([], ratios)
    assert m is None and src.startswith("No EV/EBITDA")


def test_dcf_range_ordering():
    rng = valuation.dcf_range(BASE, 2000.0, 20.0)
    lo, mid, hi = rng
    assert lo < mid < hi
    assert mid == pytest.approx(valuation.fair_value(BASE, 2000.0, 20.0))
    assert mid == pytest.approx(20.0 * dcf.run(BASE).equity / 2000.0)
    worst = valuation.fair_value(replace(BASE, wacc=0.11, terminal_growth=0.015), 2000.0, 20.0)
    best = valuation.fair_value(replace(BASE, wacc=0.09, terminal_growth=0.025), 2000.0, 20.0)
    assert (lo, hi) == pytest.approx((worst, best))


def test_dcf_range_at_minimum_spread_skips_invalid_cells():
    a = replace(BASE, wacc=0.03, terminal_growth=0.02)       # exactly 1pp spread: lower-WACC cells cannot run
    lo, mid, hi = valuation.dcf_range(a, 2000.0, 20.0)
    assert lo <= mid <= hi


@pytest.mark.parametrize("a, mcap, price", [(replace(BASE, wacc=0.025), 2000.0, 20.0),
                                            (replace(BASE, revenue0=0.0), 2000.0, 20.0),
                                            (BASE, None, 20.0), (BASE, 2000.0, None), (BASE, 0.0, 20.0)])
def test_dcf_range_none_when_model_fails(a, mcap, price):
    assert valuation.dcf_range(a, mcap, price) is None
    assert valuation.fair_value(a, mcap, price) is None


# ------------------------------------------------------------------ val_charts smoke tests
def test_bridge_normal_and_missing():
    items = [("PV of FCFF", 500.0, "relative"), ("PV of TV", 1500.0, "relative"), ("EV", 0.0, "total"),
             ("Net debt", -300.0, "relative"), ("Minority", None, "relative"), ("Equity", 0.0, "total")]
    assert isinstance(val_charts.bridge(items, title="t", currency="USD"), go.Figure)
    assert isinstance(val_charts.bridge([("EV", None, "total")], title="t", currency=None), go.Figure)


def test_fcf_bars_with_negative_and_missing():
    fig = val_charts.fcf_bars(["FY1", "FY2"], [None, -40.0], ["1E", "2E"], [-20.0, 30.0], [-18.0, 25.0],
                              title="t", currency="USD")
    assert isinstance(fig, go.Figure)
    data_bars = [t for t in fig.data if t.type == "bar" and t.showlegend is False]
    keys = [t.name for t in fig.data if t.showlegend is not False]
    assert len(data_bars) == 2 and keys == ["Actual FCFF", "Projected FCFF", "Present value"]   # dummy legend keys
    assert isinstance(val_charts.fcf_bars([], [], [], [], [], title="t", currency=None), go.Figure)


def test_sens_heatmap_normal_and_all_none():
    prices = [[10.0, 20.0, 30.0], [None, -5.0, 25.0], [15.0, 21.0, 2000.0]]
    fig = val_charts.sens_heatmap(prices, ["9%", "10%", "11%"], ["2%", "2.5%", "3%"], price=20.0, currency="USD",
                                  title="t", x_title="g", y_title="w", base=(1, 1))
    assert isinstance(fig, go.Figure)
    assert fig.data[0].text[1][0] == "n/m" and fig.data[0].text[1][1] == "n/m"
    empty = val_charts.sens_heatmap([[None] * 3] * 3, ["a", "b", "c"], ["x", "y", "z"], price=20.0,
                                    currency="USD", title="t", x_title="g", y_title="w")
    assert all(c is None for r in empty.data[0].z for c in r)
    no_price = val_charts.sens_heatmap(prices, ["a", "b", "c"], ["x", "y", "z"], price=None, currency=None,
                                       title="t", x_title="g", y_title="w")
    assert isinstance(no_price, go.Figure)


def test_comps_bar_normal_and_empty():
    fig = val_charts.comps_bar(["TGT", "A", "B"], [12.0, None, 15.0], target="TGT", median=14.0, kind="x",
                               title="t")
    assert isinstance(fig, go.Figure) and list(fig.data[0].y) == ["TGT", "B"]
    pct = val_charts.comps_bar(["TGT", "A"], [0.1, -0.05], target="TGT", median=None, kind="pct", title="t")
    assert list(pct.data[0].x) == pytest.approx([-5.0, 10.0])
    assert isinstance(val_charts.comps_bar([], [], target="TGT", median=None, kind="x", title="t"), go.Figure)
    assert isinstance(val_charts.comps_bar(["A", "B"], [None, None], target="TGT", median=None, kind="x",
                                           title="t"), go.Figure)


def test_football_field_normal_and_edge():
    bars = football.build((16.0, 20.0, 26.0), IMPLIED, INFO, 12.0, 28.0)
    fig = val_charts.football_field(bars, price=20.0, currency="USD", title="t")
    assert isinstance(fig, go.Figure) and fig.layout.height == 90 + 46 * len(bars)
    lone = [Bar("52-week range", 0.0, 10.0, None, "Market")]
    assert isinstance(val_charts.football_field(lone, price=None, currency=None, title="t"), go.Figure)
    assert isinstance(val_charts.football_field([], price=20.0, currency="USD", title="t"), go.Figure)
    assert isinstance(val_charts.football_field([], price=None, currency=None, title="t"), go.Figure)


def test_fcf_bars_short_year_labels_and_legend_band():
    fig = val_charts.fcf_bars(["FY2023", "FY2024"], [10.0, 12.0], ["2025E", "2026E"], [13.0, 14.0], [12.0, 11.0],
                              title="t", currency="USD")
    assert list(fig.data[0].x) == ["FY23", "FY24"] and list(fig.data[1].x) == ["25E", "26E"]
    assert fig.layout.margin.t >= 70 and fig.layout.legend.yanchor == "bottom"


def test_comps_bar_labels_are_backed_annotations_over_the_median_line():
    fig = val_charts.comps_bar(["TGT", "A", "B"], [12.0, 13.0, 15.0], target="TGT", median=13.0, kind="x",
                               title="t")
    labels = [a for a in fig.layout.annotations if a.text.endswith("x") and not a.text.startswith("median")]
    assert [a.text for a in labels] == ["12.0x", "13.0x", "15.0x"]
    assert all(a.bgcolor == theme.PANEL for a in labels)
    assert fig.layout.shapes[0].line.dash == "dash"                 # median line drawn; labels sit on top
    assert fig.layout.xaxis.range[1] > 15.0                      # headroom for the last label


def test_football_field_left_margin_fits_longest_label():
    bars = [Bar("Comps · EV/EBITDA", 10.0, 20.0, 15.0, "Comps"), Bar("DCF", 12.0, 18.0, 15.0, "DCF")]
    fig = val_charts.football_field(bars, price=14.0, currency="USD", title="t")
    assert fig.layout.margin.l >= 7 * len("Comps · EV/EBITDA")


def test_comps_bar_clips_outliers_and_marks_peers():
    fig = val_charts.comps_bar(["MSFT", "CRWD", "ORCL"], [35.0, 2126.0, 40.0], target="MSFT", median=37.0,
                               kind="x", title="P/E", cap=150.0)
    xs = list(fig.data[0].x)
    assert max(xs) < 150.0 and max(xs) > 40.0                    # CRWD drawn just past the largest real bar
    texts = [a.text for a in fig.layout.annotations]
    assert "2,126.0x †" in texts                                 # real value + outlier mark
    assert list(fig.data[0].marker.pattern.shape) == ["", "", "/"]
    no_cap = val_charts.comps_bar(["A", "B"], [10.0, 2000.0], target="A", median=None, kind="x", title="t")
    assert list(no_cap.data[0].x) == [10.0, 2000.0]
