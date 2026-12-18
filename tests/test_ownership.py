"""Offline tests for core.ownership (fixtures shaped like yfinance 1.9 output, see scratch/explore_ownership.md)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from core.ownership import (build_ownership, classify_text, holders, insider_transactions, is_us_listing,
                            monthly_activity, ownership_split, summarize)
from ui import event_charts, theme

NOW = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)


@dataclass
class Raw:   # same attributes as core.data_events.OwnershipRaw
    major: pd.DataFrame = field(default_factory=pd.DataFrame)
    institutional: pd.DataFrame = field(default_factory=pd.DataFrame)
    mutualfund: pd.DataFrame = field(default_factory=pd.DataFrame)
    insider_tx: pd.DataFrame = field(default_factory=pd.DataFrame)
    insider_purchases: pd.DataFrame = field(default_factory=pd.DataFrame)
    errors: list = field(default_factory=list)


MAJOR = pd.DataFrame({"Value": [0.01686, 0.66544, 0.67685, 7809.0]},
                     index=["insidersPercentHeld", "institutionsPercentHeld", "institutionsFloatPercentHeld",
                            "institutionsCount"])


def _holders(rows: list[tuple[str, int, float, float]], price: float) -> pd.DataFrame:
    return pd.DataFrame({"Date Reported": pd.to_datetime(["2026-09-30"] * len(rows)),
                         "Holder": [r[0] for r in rows], "pctHeld": [r[2] for r in rows],
                         "Shares": [r[1] for r in rows], "Value": [int(r[1] * price) for r in rows],
                         "pctChange": [r[3] for r in rows]})


def _tx(rows: list[tuple[str, str, int, float]], value_last: bool = False) -> pd.DataFrame:
    df = pd.DataFrame({"Shares": [r[2] for r in rows], "Value": [r[3] for r in rows], "URL": "",
                       "Text": [r[1] for r in rows], "Insider": "COOK TIMOTHY D", "Position": "Officer",
                       "Transaction": "", "Start Date": pd.to_datetime([r[0] for r in rows]), "Ownership": "D"})
    if value_last:   # 7203.T / CRWV order
        df = df[[c for c in df.columns if c != "Value"] + ["Value"]]
    return df


TX = _tx([
    ("2026-12-16", "Sale at price 326.64 per share.", 114, 37237.0),
    ("2026-12-15", "", 30104, np.nan),
    ("2026-11-20", "Bought at price 300.00 per share.", 1000, 300000.0),
    ("2026-10-02", "Sale at price 250.10 - 255.00 per share.", 5000, 1260000.0),
    ("2026-10-02", "Sale at price 250.10 - 255.00 per share.", 5000, 1260000.0),   # exact duplicate
    ("2026-03-01", "Stock Award(Grant) at price 0.00 per share.", 2000, 0.0),
    ("2026-02-01", "Purchase at price 200.00 per share.", 400, 80000.0),
    ("2025-11-01", "Sold at price 190.00 per share.", 999, 189810.0),
])


@pytest.mark.parametrize("text,kind", [
    ("Sale at price 326.64 per share.", "sell"), ("Sold at price 1 per share.", "sell"),
    ("Sale at price 1.10 - 1.20 per share.", "sell"), ("Bought at price 7.43 per share.", "buy"),
    ("Purchase at price 1 - 2 per share.", "buy"), ("Buy Back at price 5.1 per share.", "buyback"),
    ("Stock Award(Grant) at price 0 per share.", "award"), ("Stock Gift at price 0 per share.", "gift"),
    ("Conversion of Exercise of derivative security at price 1 - 2 per share.", "exercise"),
    ("Exercise of Option at price 3 per share.", "exercise"), ("", "other"), (None, "other"),
    ("Something odd", "other"),
])
def test_classify_text(text, kind):
    assert classify_text(text) == kind


def test_split_fractions_and_other():
    sp = ownership_split(MAJOR)
    assert sp.insiders == pytest.approx(0.01686) and sp.institutions_count == 7809
    assert sp.other == pytest.approx(1 - 0.01686 - 0.66544)
    over = pd.DataFrame({"Value": [0.2, 0.9]}, index=["insidersPercentHeld", "institutionsPercentHeld"])
    assert ownership_split(over).other == 0.0
    assert ownership_split(pd.DataFrame()) is None


def test_holders_sorted_and_gbp_converted_to_major():
    df = _holders([("Small", 150820, 0.0, 0.0), ("Pacer", 13914450, 0.0008, -0.042)], price=545.9)
    rows = holders(df, factor=0.01)
    assert [h.name for h in rows] == ["Pacer", "Small"]
    assert rows[0].value == pytest.approx(13914450 * 5.459, rel=1e-6)
    assert rows[0].date_reported == date(2026, 9, 30)


def test_insider_parse_dedupe_direction_and_column_order():
    for df in (TX, _tx([("2026-12-16", "Sale at price 1 per share.", 10, 10.0)], value_last=True)):
        txs = insider_transactions(df)
        assert txs[0].kind == "sell" and txs[0].direction == -1 and txs[0].value is not None
    txs = insider_transactions(TX)
    assert len(txs) == 7                                    # duplicate dropped
    assert txs[1].kind == "other" and txs[1].direction == 0 and txs[1].value is None
    assert all(t.shares > 0 for t in txs)


def test_summaries_6m_12m():
    txs = insider_transactions(TX)
    s6 = summarize(txs, 6, date(2026, 12, 18))
    assert (s6.buy_count, s6.sell_count) == (1, 2)
    assert s6.buy_shares == 1000 and s6.sell_shares == 5114 and s6.net_shares == -4114
    s12 = summarize(txs, 12, date(2026, 12, 18))
    assert (s12.buy_count, s12.sell_count) == (2, 2) and s12.buy_value == 380000.0


def test_monthly_series_last_12_months():
    m = monthly_activity(insider_transactions(TX), date(2026, 12, 18))
    assert len(m) == 12 and m.index[-1] == "Dec '26" and m.index[0] == "Jan '26"
    assert m.loc["Dec '26", "sell_shares"] == 114 and m.loc["Nov '26", "buy_shares"] == 1000
    assert m.loc["Oct '26", "net_shares"] == -5000 and m.loc["Mar '26", "buy_shares"] == 0   # award excluded
    fig = event_charts.insider_monthly(m, title="t")
    buys, sells = fig.data
    assert buys.marker.color == theme.GREEN and sells.marker.color == theme.RED
    assert theme.UP_ARROW in buys.name and theme.DOWN_ARROW in sells.name
    assert min(sells.y) < 0 and fig.layout.yaxis.title.text == "Shares (thousands)"


def test_build_us_vs_non_us_flags():
    raw = Raw(major=MAJOR, institutional=_holders([("Blackrock", 1157077341, 0.0796, -0.0051)] * 6, 337.76),
              insider_tx=TX)
    od = build_ownership(raw, symbol="AAPL", currency="USD", now=NOW)
    assert od.us_listing and od.value_reliable and od.value_currency == "USD" and od.notes == []
    bp = build_ownership(Raw(major=MAJOR, institutional=_holders([("Pacer", 13914450, 0.0008, 0.0)], 545.9),
                             insider_tx=TX), symbol="BP.L", currency="GBp", now=NOW)
    assert not bp.us_listing and not bp.value_reliable and bp.holder_currency == "GBP"
    assert any("13F" in n for n in bp.notes) and any("approximate" in n for n in bp.notes)


def test_stale_insider_note_and_empty_never_raise():
    old = _tx([("2022-03-01", "Buy Back at price 2000 per share.", 100, 2e5)])
    od = build_ownership(Raw(insider_tx=old), symbol="7203.T", currency="JPY", now=NOW)
    assert any("stale" in n for n in od.notes) and od.summary_12m.buy_count == 0
    empty = build_ownership(Raw(), symbol="SPY", currency="USD", now=NOW)
    assert empty.split is None and empty.institutional == [] and empty.transactions == []
    assert build_ownership(None, symbol="X", currency=None).split is None
    assert is_us_listing("AAPL", "USD") and not is_us_listing("SHOP.TO", "CAD")


def test_ownership_charts_neutral_colors():
    sp = ownership_split(MAJOR)
    fig = event_charts.ownership_donut(sp, title="t")
    assert list(fig.data[0].marker.colors) == [theme.AMBER, theme.BLUE, theme.GRAY]
    bar = event_charts.holders_bar(holders(_holders([("A", 10, 0.05, 0.0), ("B", 20, 0.1, 0.0)], 1.0)),
                                   title="t", currency="USD")
    assert bar.data[0].marker.color == theme.BLUE and list(bar.data[0].y) == ["A", "B"]   # largest on top
    assert bar.layout.xaxis.title.text == "% of shares outstanding"


def test_summary_window_matches_monthly_chart():
    txs = insider_transactions(_tx([("2025-12-20", "Sale at price 1 per share.", 500, 500.0)]))
    s12 = summarize(txs, 12, date(2026, 12, 18))
    m = monthly_activity(txs, date(2026, 12, 18))
    assert s12.sell_count == 0 and m["sell_shares"].sum() == 0 and s12.start == date(2026, 1, 1)


def test_split_other_none_when_a_part_missing_and_zero_pct_holders_range():
    sp = ownership_split(pd.DataFrame({"Value": [0.6]}, index=["institutionsPercentHeld"]))
    assert sp.insiders is None and sp.other is None
    fig = event_charts.ownership_donut(sp, title="t")
    assert list(fig.data[0].labels) == ["Institutions"]
    bar = event_charts.holders_bar(holders(_holders([("A", 10, 0.0, 0.0), ("B", 20, 0.0, 0.0)], 1.0)),
                                   title="t", currency="USD")
    assert bar.layout.xaxis.range[1] > 0
