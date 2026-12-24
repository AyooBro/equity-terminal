"""Review edge cases for the summary: numbers vs inputs, wording edge cases, negative-equity DCF, UI markers."""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from core import summary_data
from core.fundamentals import Fundamentals
from core.models import CompanyProfile
from core.summary import THRESHOLDS, rule_based
from tests.test_summary import GROWER, _loss_maker, _sec, _texts, offline  # noqa: F401 - offline is a fixture


def test_numbers_match_inputs_and_currency():
    s = rule_based(GROWER)
    val = _texts(s, "Valuation (vs peers and vs DCF)")
    assert "Base-case DCF fair value $130.00 vs price $100.00: +30.0%, undervalued; range $110.00–$150.00" in val
    assert "P/E 30.0x (peer median 25.0x)" in val and "their median $105.00 is +5.0% vs price" in val
    imp = next(b for b in _sec(s, "Valuation (vs peers and vs DCF)") if "imply" in b.text)
    assert imp.tone == "neutral"                                         # +5% is inside the margin of safety
    assert "Market cap 50.00B USD; price $100.00." in _texts(s, "Business snapshot")
    gbp = copy.deepcopy(GROWER)
    gbp["snapshot"].update(currency="GBp", cap_ccy="GBP", price=545.9)
    gbp["valuation"]["dcf"].update(fair=1596.0, low=1179.0, high=2500.0)
    text = _texts(rule_based(gbp), "Valuation (vs peers and vs DCF)")
    assert "GBp 1,596.00 vs price GBp 545.90" in text


def test_growth_peer_without_verdict_is_not_called_in_line():
    m = copy.deepcopy(GROWER)
    m["growth"]["rev_mrq_vs"] = None
    t = _sec(rule_based(m), "Growth")[2].text
    assert "in line" not in t and "peer median +8.0%" in t
    m["growth"]["rev_mrq_vs"] = "in line"
    assert "in line with the peer median" in _sec(rule_based(m), "Growth")[2].text


def test_negative_equity_dcf_note_and_eps_slump_risk():
    m = copy.deepcopy(GROWER)
    m["valuation"]["dcf"] = {"note": "negative equity value: default DCF not meaningful", "wacc": 0.11}
    m["growth"]["eps_fy"] = THRESHOLDS["eps_slump"]
    s = rule_based(m)
    assert "not meaningful" in _texts(s, "Valuation (vs peers and vs DCF)")
    slump = next(b for b in _sec(s, "Key risks") if "Earnings per share fell" in b.text)
    assert slump.tone == "neg" and "25.0%" in slump.text


def test_past_or_today_earnings_date_wording():
    m = copy.deepcopy(GROWER)
    m["events"]["earnings"]["days_until"] = -2
    first = _sec(rule_based(m), "What to watch")[0].text
    assert first == "Next earnings: 2027-01-20."
    m["events"]["earnings"]["days_until"] = 0
    assert "(today)" in _sec(rule_based(m), "What to watch")[0].text


def test_cards_html_markers_and_escaping():
    from ui import theme
    from ui.sections.summary import _md_safe, cards_html
    html = cards_html(rule_based(_loss_maker()))
    assert f'color:{theme.RED}">{theme.DOWN_ARROW}' in html and f'color:{theme.FAINT}">•' in html
    assert f'color:{theme.GREEN}">•' not in html and f'color:{theme.RED}">•' not in html   # sign colors need arrows
    assert _md_safe("from $10 to $12, ~5x") == "from \\$10 to \\$12, \\~5x"
    assert _md_safe("\\$5") == "\\$5"                                    # already escaped: not doubled


@pytest.mark.usefixtures("offline")
def test_gather_negative_equity_dcf(monkeypatch):
    from core import dcf as dcf_mod
    p = CompanyProfile(symbol="NEG", name="Neg Co", quote_type="EQUITY", price=10.0, market_cap=1e9)
    ctx = SimpleNamespace(mcap=1e9)
    base = dcf_mod.Assumptions(revenue0=1e9, margin0=-0.2, growth=(0.1,) * 5, target_margin=-0.1, tax_rate=0.21,
                               capex_pct=0.05, da_pct=0.03, nwc_pct=0.1, wacc=0.1, terminal_growth=0.025,
                               net_debt=-2e8)
    monkeypatch.setattr(summary_data.valuation, "exit_multiple", lambda *_a: (None, ""))
    monkeypatch.setattr(summary_data, "build_setup", lambda *_a: SimpleNamespace(base=base, rf=0.04, error=None))
    monkeypatch.setattr(dcf_mod, "run", lambda _a: SimpleNamespace(error=None, equity=-5e8, ev=-7e8, tv_share=None,
                                                                       meaningful=False))
    gaps: list[str] = []
    d = summary_data._dcf(p, Fundamentals(None, ctx=ctx, ratios=[]), gaps)
    assert d == {"note": "negative equity value: default DCF not meaningful", "wacc": 0.1, "ev_negative": True,
                 "net_cash": True} and gaps == []


def test_short_desc_truncates_on_a_word():
    long = "Word " * 80
    out = summary_data._short_desc(long)
    assert len(out) <= summary_data.DESC_MAX_CHARS and out.endswith("…") and "Wor…" not in out
