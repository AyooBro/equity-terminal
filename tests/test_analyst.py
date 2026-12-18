"""Offline tests for core/analyst.py and ui/analyst_charts.py (yfinance-shaped fixtures)."""
from datetime import datetime

import pandas as pd
import pytest

from core.analyst import (
    build_analyst,
    change_counts,
    consensus_label,
    consensus_score,
    implied_upside,
    parse_changes,
    parse_recommendations,
    select_changes,
)
from core.data_events import AnalystRaw
from ui import analyst_charts, theme

RECS = pd.DataFrame({
    "period": ["0m", "-1m", "-2m", "-3m"],
    "strongBuy": [6, 6, 6, 6], "buy": [20, 20, 18, 19], "hold": [12, 12, 13, 13],
    "sell": [3, 3, 3, 3], "strongSell": [3, 3, 3, 3]})

UPGRADES = pd.DataFrame(
    {"Firm": ["Citigroup", "China Renaissance", "Bernstein", "Jefferies", "Old Firm"],
     "ToGrade": ["Buy", "Buy", "Buy", "Underperform", "Hold"],
     "FromGrade": ["Buy", "Hold", "", "Hold", ""],
     "Action": ["main", "up", "init", "down", "reit"],
     "priceTargetAction": ["Raises", "Announces", "", "Lowers", ""],
     "currentPriceTarget": [400.0, 425.0, 0.0, 200.0, 150.0],
     "priorPriceTarget": [365.0, 0.0, 0.0, 250.0, 0.0]},
    index=pd.DatetimeIndex(["2026-12-14 20:31:08", "2026-11-11 13:02:36", "2026-11-04 09:04:41",
                            "2026-10-01 10:00:00", "2025-01-02 10:00:00"], name="GradeDate"))

TARGETS = {"current": 270.0, "high": 350.0, "low": 200.0, "mean": 297.0, "median": 300.0}
NOW = datetime(2026, 12, 18, 12, 0)


def _raw(**kw):
    base = dict(recommendations=RECS.copy(), upgrades=UPGRADES.copy(), targets=dict(TARGETS))
    base.update(kw)
    return AnalystRaw(**base)


@pytest.mark.parametrize("score,label", [(1.0, "Strong buy"), (1.5, "Strong buy"), (2.2, "Buy"), (3.5, "Hold"),
                                         (4.1, "Sell"), (4.6, "Strong sell"), (None, None)])
def test_consensus_label(score, label):
    assert consensus_label(score) == label


def test_consensus_score_weighted_mean():
    counts = {"strongBuy": 6, "buy": 20, "hold": 12, "sell": 3, "strongSell": 3}
    assert consensus_score(counts) == pytest.approx((6 + 40 + 36 + 12 + 15) / 44)
    assert consensus_score({g: 0 for g in counts}) is None


def test_parse_recommendations_order_and_labels():
    shuffled = RECS.iloc[[2, 0, 3, 1]].reset_index(drop=True)
    months = parse_recommendations(shuffled)
    assert [m.label for m in months] == ["Now", "1 mo ago", "2 mo ago", "3 mo ago"]
    assert months[0].total == 44 and months[0].buys == 26 and months[0].sells == 6
    assert parse_recommendations(pd.DataFrame()) == []        # ETF / index: (0, 0) frame


def test_build_view_us_ticker():
    info = {"numberOfAnalystOpinions": 41, "recommendationMean": 2.2, "recommendationKey": "buy"}
    v = build_analyst(_raw(), 270.0, "USD", info, now=NOW)
    assert v.label == "Buy" and v.n_ratings == 44
    assert v.score == pytest.approx(109 / 44)
    assert v.upside["mean"] == pytest.approx(297 / 270 - 1)
    assert v.upside["low"] < 0
    assert v.n_opinions == 41 and v.yahoo_mean == 2.2 and v.yahoo_key == "buy"
    assert v.has_history and len(v.changes) == 5
    assert v.counts == {"up": 1, "down": 1, "init": 1, "main": 1}   # 2025 'reit' outside the 90 days
    up = v.changes[1]
    assert up.action_label == "Upgrade" and up.prior_target is None and up.target == 425.0
    init = v.changes[2]
    assert init.target is None and init.from_grade is None
    assert v.changes[0].target_change == pytest.approx(400 / 365 - 1)


def test_build_view_non_us_keeps_quote_currency():
    targets = {"current": 545.9, "high": 797.0, "low": 502.33026, "mean": 620.0, "median": 610.0}
    v = build_analyst(_raw(upgrades=pd.DataFrame(), targets=targets), 545.9, "GBp", {}, now=NOW)
    assert v.targets["low"] == pytest.approx(502.33026)      # pence, unconverted
    assert v.upside["mean"] == pytest.approx(620 / 545.9 - 1)
    assert not v.has_history and v.changes == [] and v.counts == {}
    assert v.has_coverage


def test_build_view_fund_or_missing():
    empty = AnalystRaw()
    v = build_analyst(empty, 500.0, "USD", {}, now=NOW)
    assert not v.has_coverage and v.label is None and v.n_ratings is None
    v2 = build_analyst(None, None, None, None, now=NOW)
    assert not v2.has_coverage and v2.upside["mean"] is None


def test_targets_fall_back_to_info_and_price():
    info = {"targetMeanPrice": 330.0, "targetLowPrice": 312.0, "targetHighPrice": 380.0, "currentPrice": 305.0,
            "recommendationKey": "none"}
    v = build_analyst(_raw(targets={}), None, "USD", info, now=NOW)
    assert v.targets["mean"] == 330.0 and v.targets["median"] is None
    assert v.price == 305.0 and v.upside["low"] > 0              # targets need not bracket the price
    assert v.yahoo_key is None


def test_implied_upside_guards():
    assert implied_upside(None, 10) is None
    assert implied_upside(10, 0) is None
    assert implied_upside(11, 10) == pytest.approx(0.1)


def test_parse_changes_tz_aware_and_counts_window():
    df = UPGRADES.copy()
    df.index = df.index.tz_localize("UTC")
    ch = parse_changes(df)
    assert ch[0].date == datetime(2026, 12, 14, 20, 31, 8)
    assert change_counts(ch, now=NOW, days=30) == {"up": 0, "down": 0, "init": 0, "main": 1}


def test_parse_changes_date_sources():
    col = parse_changes(UPGRADES.reset_index())              # GradeDate as a column
    assert [c.date for c in col] == [c.date for c in parse_changes(UPGRADES)]
    assert col[0].date == datetime(2026, 12, 14, 20, 31, 8)
    no_dates = UPGRADES.reset_index(drop=True)                # RangeIndex: no epoch dates
    assert parse_changes(no_dates) == []


def test_charts_keep_legend_clear_of_title_and_price_label_inside():
    fig = analyst_charts.distribution_chart(parse_recommendations(RECS), title="t")
    assert fig.layout.legend.yref == "container" and fig.layout.legend.yanchor == "top"
    assert fig.layout.legend.y < 1.0 and fig.layout.margin.t >= 84
    tgt = analyst_charts.target_chart(dict(TARGETS), 337.88, "USD", title="t")   # price in right half
    ann = next(a for a in tgt.layout.annotations if a.text.startswith("Price"))
    assert ann.yanchor == "top" and ann.xanchor == "right" and ann.y <= 1.0
    # Low/high labels are boxed annotations pointing inward, so the price line cannot cross the text
    ends = [a for a in tgt.layout.annotations if a.text.startswith(("Low", "High"))]
    assert [a.xanchor for a in ends] == ["left", "right"] and all(a.bgcolor for a in ends)
    assert "text" not in (tgt.data[1].mode or "")
    names = [t.name for t in tgt.data]
    mean = next(t for t in tgt.data if (t.name or "").startswith("Mean"))
    median = next(t for t in tgt.data if (t.name or "").startswith("Median"))
    assert median.marker.symbol == "circle-open" and mean.marker.size < median.marker.size   # both visible
    assert names.index(median.name) < names.index(mean.name)       # mean drawn on top


def test_distribution_chart_colors_and_order():
    months = parse_recommendations(RECS)
    fig = analyst_charts.distribution_chart(months, title="t")
    names = [t.name for t in fig.data]
    assert names == ["Strong buy", "Buy", "Hold", "Sell", "Strong sell"]
    assert fig.data[0].marker.color == theme.GREEN and fig.data[4].marker.color == theme.RED
    assert fig.data[2].marker.color == theme.GRAY
    assert list(fig.layout.yaxis.categoryarray)[-1] == "Now"      # Now drawn on top
    assert fig.layout.xaxis.title.text == "Number of analysts"


def test_target_chart_handles_partial_targets():
    fig = analyst_charts.target_chart({"low": None, "high": None, "mean": 620.0, "median": None}, 545.9, "GBp",
                                      title="t")
    assert fig.layout.xaxis.title.text == "Price (GBp)"
    assert any("GBp 545.90" in (a.text or "") for a in fig.layout.annotations)
    full = analyst_charts.target_chart({"low": 200.0, "high": 350.0, "mean": 297.0, "median": 300.0}, 270.0, "USD",
                                       title="t")
    assert full.data[0].base[0] == 200.0 and full.data[0].x[0] == 150.0


def test_select_changes_keeps_window_upgrades_and_downgrades():
    ch = parse_changes(UPGRADES)
    picked = select_changes(ch, now=NOW, limit=1)
    # latest action + the 90-day upgrade (Nov 11) and downgrade (Oct 1); not the Nov 4 initiation
    assert [c.firm for c in picked] == ["Citigroup", "China Renaissance", "Jefferies"]
    assert select_changes(ch, now=NOW, limit=10) == ch
    assert select_changes([], now=NOW) == []
