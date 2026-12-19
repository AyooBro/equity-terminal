"""Offline tests for Phase 2 UI helpers (pure functions; no Streamlit runtime needed)."""
from core.models import Ratio
from ui import theme
from ui.fin_charts import growth_bars
from ui.sections.ratios import _badge_html, _summary, fmt_ratio
from ui.stmt_table import _yoy_cell


def test_loss_bars_are_red_and_labelled_without_up_arrow():
    fig = growth_bars(["FY1", "FY2", "FY3"], [-300.0, -200.0, 50.0], title="t", currency="USD")
    bar = fig.data[0]
    assert list(bar.marker.color) == [theme.RED, theme.RED, theme.GREEN]
    assert bar.text[1] == "loss · narrower" and theme.UP_ARROW not in bar.text[1]


def test_growth_bars_color_by_direction():
    fig = growth_bars(["a", "b", "c", "d"], [100.0, 120.0, 110.0, None], title="t", currency="USD")
    assert list(fig.data[0].marker.color)[:3] == [theme.GRAY, theme.GREEN, theme.RED]
    assert fig.data[0].text[3] == "N/A"


def test_statement_yoy_neutral_rows_have_no_arrow_or_sign_color():
    cost = _yoy_cell("Selling General And Administration", 0.12)
    assert theme.MUTED in cost and theme.UP_ARROW not in cost and theme.GREEN not in cost
    rev = _yoy_cell("Total Revenue", -0.05)
    assert theme.RED in rev and theme.DOWN_ARROW in rev
    assert "–" in _yoy_cell("Total Revenue", None)


def test_statement_yoy_flat_and_near_zero_base_are_neutral():
    flat = _yoy_cell("Total Revenue", 0.0001)          # prints as 0.0%: no ▲, no green
    assert theme.MUTED in flat and theme.UP_ARROW not in flat and theme.GREEN not in flat and "0.0%" in flat
    huge = _yoy_cell("Net Income", 164.9)               # +16,490% on a near-zero base
    assert "n/m" in huge and theme.GREEN not in huge and theme.UP_ARROW not in huge


def test_fmt_ratio_kinds():
    assert fmt_ratio(24.13, "x") == "24.1x" and fmt_ratio(1.234, "x") == "1.23x"
    assert fmt_ratio(0.1234, "pct") == "12.3%" and fmt_ratio(31.6, "days") == "32 d"
    assert fmt_ratio(None, "x") == "N/A"


def _r(key, group, verdict, value=1.0):
    return Ratio(key=key, label=key, group=group, value=value, verdict=verdict)


def test_summary_uses_net_counts_so_a_group_is_never_both():
    rs = [_r("a", "Profitability", "better"), _r("b", "Profitability", "worse"), _r("c", "Profitability", "better"),
          _r("d", "Growth", "worse"), _r("pe", "Valuation", "worse"), _r("e", "Efficiency", "in line")]
    text = _summary("XYZ", rs)
    assert "Net strengths: profitability." in text and "Net weaknesses: growth." in text
    assert "richer multiples" in text and "2 of 6" in text and "trails on 3" in text


def test_badge_hidden_when_own_value_missing_and_mrq_basis_explained():
    r = Ratio(key="op_margin", label="Op", group="Profitability", value=None, peer_median=0.3, peer_count=5)
    assert _badge_html(r, "A, B") == ""
    g = Ratio(key="rev_growth", label="Rev", group="Growth", value=0.15, kind="pct", peer_median=0.08,
              peer_count=4, peer_basis="yahoo", compare_value=0.05, verdict="worse", higher_is_better=True)
    html = _badge_html(g, "A, B")
    assert "peers MRQ 8.0%" in html and "this MRQ 5.0%" in html and "worse" in html


def test_sign_flip_bar_labels():
    fig = growth_bars(["a", "b", "c"], [100.0, -50.0, 20.0], title="t", currency="USD")
    t = list(fig.data[0].text)
    assert t[1] == "turned negative" and t[2] == f"{theme.UP_ARROW} turned positive"
    assert list(fig.data[0].marker.color) == [theme.GRAY, theme.RED, theme.GREEN]
    assert list(fig.data[0].textfont.color)[1:] == [theme.RED, theme.GREEN]   # arrows sit on sign colors


def test_quarterly_statement_uses_qoq_with_date_matching():
    import pandas as pd

    from core.statements import with_yoy
    from ui.stmt_table import statement_html
    cols = pd.to_datetime(["2025-03-31", "2025-06-30", "2025-12-31", "2026-03-31"])   # Sep-2025 missing
    df = pd.DataFrame([[100.0, 110.0, 120.0, 132.0]], index=["Total Revenue"], columns=cols)
    (_, vals, chg), = with_yoy(df, window=(60, 120))
    assert chg[0] is None and abs(chg[1] - 0.10) < 1e-9 and chg[2] is None and abs(chg[3] - 0.10) < 1e-9
    assert "QoQ" in statement_html(df, quarterly=True) and "YoY" in statement_html(df, quarterly=False)


def test_near_zero_base_growth_is_neutral_nm():
    fig = growth_bars(["FY1", "TTM"], [0.05e9, 8.3e9], title="t", currency="USD")   # BP.L-style +16494%
    bar = fig.data[0]
    assert bar.text[1] == "n/m" and list(bar.marker.color)[1] == theme.GRAY
    assert theme.UP_ARROW not in bar.text[1]


def test_flat_change_is_neutral_without_arrow():
    fig = growth_bars(["FY1", "FY2"], [100.0, 100.01], title="t", currency="USD")    # rounds to 0.0%
    bar = fig.data[0]
    assert bar.text[1] == "0.0%" and list(bar.marker.color)[1] == theme.GRAY
    assert list(bar.textfont.color)[1] == theme.MUTED


def test_period_change_statuses():
    from core.trends import GROWTH_PCT_CAP, period_change
    assert period_change(100.0, 110.0)[1] == "ok"
    assert period_change(100.0, 100.0)[1] == "flat"
    assert period_change(1.0, 1.0 * (GROWTH_PCT_CAP + 2))[1] == "nm"
    assert period_change(4.37, 29.76)[1] == "ok"                 # NVDA FY2024 net income +581% stays real
    assert period_change(0.0, 5.0) == (None, "nm") and period_change(None, 5.0) == (None, "na")


def test_growth_caption_near_zero_and_flat():
    from ui.sections.financials import _growth_caption
    cap = _growth_caption("Net income", ["FY2025", "TTM"], [0.05e9, 8.3e9], "USD")
    assert "%" not in cap.split("(")[0] and "n/m" in cap and "16" not in cap
    assert "was flat (0.0%)" in _growth_caption("Revenue", ["FY1", "FY2"], [100.0, 100.01], "USD")


def test_cash_bridge_short_labels_and_hover():
    from ui.fin_charts import bar_label, cash_bridge
    assert [bar_label(v) for v in (182.9e9, -52.5e9, -196e6, 9.31e9, 12.7e12)] == ["183B", "-52.5B", "-196M",
                                                                                    "9.3B", "12.7T"]
    fig = cash_bridge([("CFO", 182.9e9), ("Other", -196e6)], start=("Start", 30.2e9), end=("End", 212.9e9),
                      title="t", currency="USD")
    assert list(fig.data[0].text) == ["30.2B", "183B", "", "213B"]   # tiny step: hover only
    assert fig.data[0].customdata[1] == "182.90B USD" and fig.layout.margin.r >= 20


def test_debt_note_is_type_specific():
    from ui.sections.financials import _debt_note
    assert "insurers" in _debt_note("Insurance - Diversified") and "Banks'" not in _debt_note("Insurance - Life")
    assert "Banks'" in _debt_note("Banks - Diversified")
    assert "banks and insurers" in _debt_note(None)


def test_cash_bridge_hides_tiny_step_labels():
    from ui.fin_charts import cash_bridge
    fig = cash_bridge([("CFO", 182.9e9), ("CFF", -52.5e9), ("Other", -196e6)], start=("Start", 30.2e9),
                      end=("End", 160.4e9), title="t", currency="USD")
    assert list(fig.data[0].text) == ["30.2B", "183B", "-52.5B", "", "160B"]
    assert fig.data[0].customdata[3] == "-196.00M USD"                 # value still in the hover


def test_cash_bridge_keeps_labels_on_tiny_main_flows():
    from ui.fin_charts import cash_bridge
    fig = cash_bridge([("CFO", 46.8e9), ("CFI", -44.5e9), ("CFF", 1.2e9), ("Other", 0.5e9)],
                      start=("Start", 48.4e9), end=("End", 52.4e9), title="t", currency="USD")
    assert list(fig.data[0].text)[3:5] == ["1.2B", ""]                  # CFF kept, FX/other plug hidden
