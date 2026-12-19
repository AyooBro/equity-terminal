"""Phase 6 layout fixes: ratio row grid, KPI wrapping, comps table, chart margins/legends (offline)."""
from datetime import date

import pandas as pd

from core import comps
from core.earnings import EpsQuarter
from core.models import Ratio
from core.ownership import InsiderSummary, OwnershipData
from ui import compare_charts, event_charts, tech_charts, theme
from ui.sections import comps_ui, earnings, ratios
from ui.widgets import kv


def test_ratio_css_uses_container_queries_and_label_min_width():
    css = theme.APP_CSS
    assert "container: rwrap / inline-size" in css and "container: rcard / inline-size" in css
    assert "minmax(96px,1.3fr)" in css          # the label column can no longer collapse to ~1 character
    assert "@media (max-width: 1299px)" not in css   # viewport breakpoint ignored the 300 px sidebar


def test_ratio_row_classes():
    full = Ratio("pe", "P/E (TTM)", "Valuation", 20.0, history=[10.0, 15.0, 20.0])
    na = Ratio("ev", "EV/EBITDA", "Valuation", None, note="n/m for banks/insurers")
    html_full, html_na = ratios._row(full, "A, B"), ratios._row(na, "A, B")
    for cls in ("r-lbl", "r-val", "r-spk", "r-pk"):
        assert cls in html_full
    assert 'class="rrow"' in html_full
    assert 'class="rrow r-1l"' in html_na        # N/A without history: no empty second line when stacked


def test_kv_sub_line():
    out = kv("Countdown", "in 68 days", sub="estimated")
    assert '<span class="kv-v">in 68 days</span><span class="kv-sub">estimated</span>' in out
    assert "kv-sub" not in kv("Countdown", "in 68 days")


def test_insider_summary_puts_buys_and_sells_on_separate_lines():
    s = InsiderSummary(months=12, start=date(2026, 1, 1), buy_count=2, buy_shares=62.9e6, buy_value=1.0e9,
                       sell_count=18, sell_shares=304e3, sell_value=4.97e6)
    out = earnings._summary_row(s, OwnershipData(split=None))
    assert out.count('class="kv-line"') == 2
    assert "2 buys" in out and "18 sells" in out


def test_comps_table_compact_and_scrollable():
    rows = [comps.CompRow("JPM", "JPMorgan Chase & Co.", 8e11, "USD", {"pe": 12.5}, is_target=True),
            comps.CompRow("BNY", "The Bank of New York Mellon Corporation", 9e10, "USD", {"pe": 15.6})]
    out = comps_ui.table_html(rows, comps.Stats())
    assert 'class="stmt-wrap xscroll"' in out and 'class="stmt cmp"' in out
    assert "The Bank of New York Mellon Corporation" in out     # full name (ellipsized by CSS, hover title)
    assert "cmp-name" in out


def test_radar_has_room_for_bottom_label():
    fig = compare_charts.radar({"A": {"valuation": 50.0, "growth": 60.0, "profitability": 100.0, "health": 20.0}})
    m = fig.layout.margin
    assert m.b >= 30 and m.l >= 50 and m.r >= 50


def test_indicator_right_margin_fits_price_labels():
    small = pd.DataFrame({"close": [12.0, 14.0], "bb_upper": [16.0, 16.5]})
    big = pd.DataFrame({"close": [700000.0, 750000.0], "bb_upper": [760000.0, 770000.0]})
    assert tech_charts.right_margin(small) >= 64
    assert tech_charts.right_margin(big) > tech_charts.right_margin(small)
    assert tech_charts.right_margin(pd.DataFrame({"close": []})) >= 64


def test_eps_legend_in_own_band():
    q = [EpsQuarter(date(2026, 1, 1), "Jan '26", 1.0, 1.1, 0.1, "beat")]
    fig = event_charts.eps_chart(q, title="t", currency="USD")
    assert fig.layout.legend.xanchor == "left" and fig.layout.legend.y < 1.0 and fig.layout.margin.t >= 70


def test_insider_monthly_two_line_ticks():
    idx = ["Jan '26", "Feb '26"]
    monthly = pd.DataFrame({"buy_shares": [100.0, 0.0], "sell_shares": [0.0, 50.0]}, index=idx)
    fig = event_charts.insider_monthly(monthly, title="t")
    assert list(fig.layout.xaxis.ticktext) == ["Jan<br>'26", "Feb<br>'26"]
    assert fig.layout.legend.xanchor == "left"


def test_comps_table_marks_peer_outliers_only():
    rows = [comps.CompRow("CRWD", "CrowdStrike", 9e10, "USD", {"pe": 2124.0}, is_target=True),
            comps.CompRow("NOW", "ServiceNow", 2e11, "USD", {"pe": 900.0, "ev_ebitda": 40.0})]
    out = comps_ui.table_html(rows, comps.Stats())
    assert out.count("†") == 1 and "excluded from the peer median" in out
    assert comps_ui.outlier_caps_text().startswith("P/E > 150x, Fwd P/E > 150x")
