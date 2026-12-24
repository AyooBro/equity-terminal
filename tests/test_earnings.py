"""Offline tests for core.earnings (fixtures shaped like yfinance 1.9 output, see scratch/explore_earnings.md)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from core.earnings import build_earnings, classify, summarize
from ui import event_charts, theme

NOW = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)


@dataclass
class Raw:   # same attributes as core.data_events.EarningsRaw (avoids importing streamlit/yfinance here)
    calendar: dict = field(default_factory=dict)
    dates: pd.DataFrame = field(default_factory=pd.DataFrame)
    history: pd.DataFrame = field(default_factory=pd.DataFrame)
    errors: list = field(default_factory=list)


def _dates(rows: list[tuple[str, float, float]]) -> pd.DataFrame:
    idx = pd.DatetimeIndex([pd.Timestamp(t) for t, _, _ in rows], name="Earnings Date").tz_convert("America/New_York")
    est = [e for _, e, _ in rows]
    rep = [r for _, _, r in rows]
    sur = [np.nan if np.isnan(r) else round((r - e) / abs(e) * 100, 2) for _, e, r in rows]
    return pd.DataFrame({"EPS Estimate": est, "Reported EPS": rep, "Surprise(%)": sur}, index=idx)


AAPL_DATES = _dates([
    ("2027-01-28 21:00Z", 2.92, np.nan),
    ("2026-11-02 21:00Z", 1.98, 2.10),
    ("2026-07-30 20:00Z", 1.89, 2.02),
    ("2026-05-01 20:00Z", 1.94, 1.90),
    ("2026-01-29 21:00Z", 2.67, 2.672),
])
AAPL_CAL = {"Dividend Date": date(2026, 11, 16), "Earnings Date": [date(2027, 1, 28)],
            "Is Earnings Date Estimate": True, "Earnings High": 3.18, "Earnings Low": 2.84,
            "Earnings Average": 2.91638, "Revenue High": 158132000000, "Revenue Low": 155078500000,
            "Revenue Average": 156576228620}


def test_classify_units_and_in_line():
    s, r = classify(2.10, 1.98)
    assert r == "beat" and s == pytest.approx(0.0606, abs=1e-4)
    assert classify(1.90, 1.94)[1] == "miss"
    assert classify(2.672, 2.67)[1] == "in line"
    assert classify(1.0, 0.0) == (None, "beat")             # zero estimate: no surprise fraction
    s, r = classify(-1.27, -1.55)                            # negative EPS uses |estimate|
    assert r == "beat" and s == pytest.approx(0.1806, abs=1e-4)
    assert classify(1.0, None) == (None, "n/a")


def test_history_from_dates_oldest_first_and_summary():
    ed = build_earnings(Raw(calendar=AAPL_CAL, dates=AAPL_DATES), tz="America/New_York", currency="USD", now=NOW)
    assert [q.result for q in ed.history] == ["in line", "miss", "beat", "beat"]
    assert ed.history[0].date < ed.history[-1].date
    assert ed.history[-1].label == "Nov '26"
    assert (ed.beats, ed.misses, ed.in_line) == (2, 1, 1)
    assert ed.summary.startswith("Beat 2 of last 4 quarters")
    assert ed.history_source == "earnings dates"


def test_next_from_calendar():
    nx = build_earnings(Raw(calendar=AAPL_CAL, dates=AAPL_DATES), tz="America/New_York", currency="USD", now=NOW).next
    assert nx.date == date(2027, 1, 28) and nx.days_until == 41 and nx.is_estimate is True
    assert nx.eps_avg == pytest.approx(2.91638) and nx.eps_low == 2.84 and nx.revenue_avg == 156576228620
    assert nx.source == "calendar" and nx.date_end is None


def test_calendar_range_two_dates():
    cal = dict(AAPL_CAL, **{"Earnings Date": [date(2027, 2, 3), date(2027, 1, 28)]})
    nx = build_earnings(Raw(calendar=cal), tz="America/New_York", currency="USD", now=NOW).next
    assert nx.date == date(2027, 1, 28) and nx.date_end == date(2027, 2, 3)


def test_tokyo_date_conversion_and_fallback_to_dates_frame():
    # 7203.T: 2026-11-04 23:00 NY = 2026-11-05 in Tokyo; calendar empty -> next comes from the future row
    d = _dates([("2027-02-05 05:00Z", 80.0, np.nan), ("2026-11-05 04:00Z", 70.0, 75.0)])
    ed = build_earnings(Raw(dates=d), tz="Asia/Tokyo", currency="JPY", now=NOW)
    assert ed.history[0].date == date(2026, 11, 5)
    assert ed.next.date == date(2027, 2, 5) and ed.next.source == "earnings dates"
    assert ed.next.eps_avg == 80.0 and ed.next.is_estimate is None


def test_duplicate_dates_keep_row_with_data_and_nan_reported_dropped():
    d = _dates([("2026-08-11 20:00Z", -0.5, np.nan), ("2026-08-11 20:00Z", -0.5, -0.4),
                ("2026-05-10 20:00Z", -1.55, -1.27)])
    d.loc[d.index[0], "Surprise(%)"] = 104.0   # BP.L-style inconsistent row: reported NaN but a surprise
    ed = build_earnings(Raw(dates=d), tz="America/New_York", currency="USD", now=NOW)
    assert len(ed.history) == 2 and ed.history[-1].actual == -0.4


def test_newest_eight_only():
    rows = [(f"{y}-{m:02d}-15 20:00Z", 1.0, 1.1) for y in (2024, 2025, 2026) for m in (2, 5, 8, 11)]
    ed = build_earnings(Raw(dates=_dates(rows)), tz="America/New_York", currency="USD", now=NOW)
    assert len(ed.history) == 8 and ed.history[-1].date == date(2026, 11, 15)


def test_fallback_to_earnings_history_fraction_units():
    h = pd.DataFrame({"epsActual": [2.84, 2.01], "epsEstimate": [2.6708, 1.94275], "epsDifference": [0.17, 0.07],
                      "surprisePercent": [0.0634, 0.0346], "methodology": ["gaap", "gaap"]},
                     index=pd.DatetimeIndex(["2025-12-31", "2026-03-31"], name="quarter"))
    ed = build_earnings(Raw(history=h), tz="America/New_York", currency="USD", now=NOW)
    assert ed.history_source == "earnings history"
    assert ed.history[0].surprise == pytest.approx(0.0634, abs=1e-3)   # fraction, not percent
    assert ed.next is None


def test_empty_bundles_never_raise():
    assert build_earnings(None, tz=None, currency=None).history == []
    ed = build_earnings(Raw(), tz="Europe/London", currency="USD", now=NOW)
    assert ed.next is None and ed.history == [] and ed.rated == 0
    assert summarize([])[4].startswith("No reported")


def test_stale_calendar_ignored_for_date():
    cal = {"Earnings Date": [date(2026, 10, 1)], "Earnings Average": 1.0}
    ed = build_earnings(Raw(calendar=cal, dates=AAPL_DATES), tz="America/New_York", currency="USD", now=NOW)
    assert ed.next.date == date(2027, 1, 28) and ed.next.eps_avg == 2.92   # not the old quarter's 1.0


def test_eps_chart_colors_and_labels():
    ed = build_earnings(Raw(dates=AAPL_DATES), tz="America/New_York", currency="USD", now=NOW)
    fig = event_charts.eps_chart(ed.history, title="t", currency="USD")
    est, act = fig.data[:2]
    assert est.marker.color == theme.GRAY
    # per-bar colors: the reported-EPS trace has no legend key; Beat / Miss / In line keys instead
    assert act.showlegend is False
    keys = [(t.name, t.marker.color) for t in fig.data[2:]]
    assert keys == [(f"Reported EPS: {theme.UP_ARROW} Beat", theme.GREEN),
                    (f"Reported EPS: {theme.DOWN_ARROW} Miss", theme.RED), ("Reported EPS: In line", theme.GRAY)]
    assert list(act.marker.color) == [theme.GRAY, theme.RED, theme.GREEN, theme.GREEN]
    assert act.text[1].startswith(theme.DOWN_ARROW) and act.text[2].startswith(theme.UP_ARROW)
    assert act.text[0] == "in line"
    assert fig.layout.yaxis.title.text == "EPS (USD)" and fig.layout.title.text == "t"


def test_stale_calendar_estimate_flag_reset_and_utc_date_replaced_by_local():
    cal = {"Earnings Date": [date(2026, 10, 1)], "Is Earnings Date Estimate": True, "Earnings Average": 1.0}
    ed = build_earnings(Raw(calendar=cal), tz="America/New_York", currency="USD", now=NOW)
    assert ed.next is None      # a past report's date and consensus say nothing about the next one
    # ASX pre-open report: 2027-02-18 08:00 Sydney = 2027-02-17 21:00 UTC; yfinance calendar gives the UTC date
    dates = _dates([("2027-02-17 21:00Z", 1.5, np.nan)])
    cal = {"Earnings Date": [date(2027, 2, 17)], "Is Earnings Date Estimate": False}
    ed = build_earnings(Raw(calendar=cal, dates=dates), tz="Australia/Sydney", currency="AUD", now=NOW)
    assert ed.next.date == date(2027, 2, 18) and ed.next.is_estimate is False and ed.next.source == "calendar"


def test_zero_estimate_label_keeps_arrow_and_x_title():
    from core.earnings import EpsQuarter
    q = EpsQuarter(date=date(2026, 11, 2), label="Nov '26", estimate=0.0, actual=0.1, surprise=None, result="beat")
    fig = event_charts.eps_chart([q], title="t", currency="USD", x_title="Fiscal quarter end")
    assert fig.data[1].text[0] == f"{theme.UP_ARROW} beat"
    assert fig.layout.xaxis.title.text == "Fiscal quarter end"
