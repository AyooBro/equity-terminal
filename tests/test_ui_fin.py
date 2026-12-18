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
