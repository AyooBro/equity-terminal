"""Pence/sub-unit price formatting and the DCF input bounds (Phase 3 review fixes)."""
from core.fmt import fmt_price


def test_subunit_prices_never_show_major_symbol():
    assert fmt_price(544.39, "GBp") == "GBp 544.39"
    assert fmt_price(544.39, "GBX") == "GBp 544.39"
    assert fmt_price(12.5, "GBP") == "£12.50"
    assert fmt_price(100.0, "USD") == "$100.00"


def test_terminal_growth_input_never_out_of_bounds():
    """rf 2.98% -> cap 2.48%: the rounded default (2.5) must be clamped into the rounded bounds."""
    from streamlit.testing.v1 import AppTest

    def app(rf: float) -> None:
        import streamlit as st

        from core import dcf
        from ui.sections.dcf_ui import _pct_input
        cap = dcf.max_terminal_growth(rf)
        v = _pct_input(st.container(), "tg", "tg", 0.025, -0.02, cap, "")
        st.write(f"ok {v}")

    for rf in (0.0298, 0.0301, 0.0251, 0.0499):
        at = AppTest.from_function(app, args=(rf,)).run(timeout=30)
        assert not at.exception, (rf, at.exception)
        assert float(at.number_input[0].value) <= (rf - 0.005) * 100 + 1e-9
