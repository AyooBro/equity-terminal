"""core/comps: peer statistics, quartiles, implied prices per method and their exclusions (offline)."""
from dataclasses import replace

import pytest

from core import comps
from core.comps import SubjectMetrics, implied_all, implied_price, peer_stats, quartiles, table_rows
from tests.fin_fixtures import peers_with, snap

# price 20 on a 2,000 market cap: 100 quoted shares, so implied price = implied equity / 100
SUBJ = SubjectMetrics(price=20.0, mcap=2000.0, net_income=150.0, revenue=1000.0, ebitda=260.0, book=1000.0,
                      net_claims=300.0, fwd_pe=10.0)
FIVE = [10.0, 12.0, 14.0, 16.0, 18.0]          # inclusive quartiles: 12 / 14 / 16


# ------------------------------------------------------------------ statistics
def test_peer_stats_median_mean_count():
    peers = [snap("A", pe=10.0, op_margin=-0.05), snap("B", pe=20.0, op_margin=0.10),
             snap("C", pe=60.0, op_margin=0.30), snap("D", pe=None, op_margin=0.20)]
    st = peer_stats(peers)
    assert st.median["pe"] == 20.0 and st.mean["pe"] == pytest.approx(30.0) and st.count["pe"] == 3
    assert st.median["op_margin"] == pytest.approx(0.15) and st.mean["op_margin"] == pytest.approx(0.1375)
    assert set(st.median) == {k for k, _, _ in comps.COLUMNS}


def test_peer_stats_need_three_values():
    st = peer_stats([snap("A", pe=10.0, ps=2.0), snap("B", pe=20.0), snap("C", ps=float("nan"))])
    assert st.median["pe"] is None and st.mean["pe"] is None and st.count["pe"] == 2
    assert st.median["ps"] is None and st.count["ps"] == 1          # NaN is not a value
    assert peer_stats([]).median["ev_ebitda"] is None


def test_quartiles_inclusive():
    assert quartiles(FIVE) == pytest.approx((12.0, 14.0, 16.0))
    assert quartiles([10.0, 20.0, 30.0]) == pytest.approx((15.0, 20.0, 25.0))
    q1, q2, q3 = quartiles([5.0, 1.0, 9.0, 3.0])
    assert q1 <= q2 <= q3 and q2 == pytest.approx(4.0)


def test_table_rows_target_first_then_by_market_cap():
    peers = [snap("SMALL", cap=1e9, pe=10.0), snap("NOCAP", cap=None), snap("BIG", cap=9e9, pe=30.0)]
    rows = table_rows("TGT", "Target Inc", 5e9, "USD", {"pe": 13.0}, peers)
    assert [r.symbol for r in rows] == ["TGT", "BIG", "SMALL", "NOCAP"]
    assert rows[0].is_target and not any(r.is_target for r in rows[1:])
    assert set(rows[1].values) == {k for k, _, _ in comps.COLUMNS} and rows[1].values["pe"] == 30.0


# ------------------------------------------------------------------ implied prices
def test_pe_implied_price():
    imp = implied_price("pe", SUBJ, peers_with("pe", FIVE))
    assert imp.ok and imp.n == 5 and imp.note is None
    assert imp.multiples == pytest.approx((12.0, 14.0, 16.0))
    # 20 × m × 150 / 2000
    assert (imp.low, imp.mid, imp.high) == pytest.approx((18.0, 21.0, 24.0))
    assert imp.label == "P/E" and imp.applied_to == "TTM net income"


@pytest.mark.parametrize("key, base", [("ps", 1000.0), ("pb", 1000.0)])
def test_equity_multiple_methods(key, base):
    imp = implied_price(key, SUBJ, peers_with(key, [1.0, 2.0, 3.0]))
    assert (imp.low, imp.mid, imp.high) == pytest.approx(tuple(20 * m * base / 2000 for m in (1.5, 2.0, 2.5)))


@pytest.mark.parametrize("key, metric", [("ev_ebitda", 260.0), ("ev_sales", 1000.0)])
def test_ev_methods_subtract_net_claims(key, metric):
    imp = implied_price(key, SUBJ, peers_with(key, FIVE))
    expected = tuple(20 * (m * metric - 300.0) / 2000 for m in (12.0, 14.0, 16.0))
    assert (imp.low, imp.mid, imp.high) == pytest.approx(expected)
    no_claims = implied_price(key, replace(SUBJ, net_claims=0.0), peers_with(key, FIVE))
    assert no_claims.mid - imp.mid == pytest.approx(20 * 300.0 / 2000)


def test_ev_method_net_cash_adds_value():
    imp = implied_price("ev_sales", replace(SUBJ, net_claims=-500.0), peers_with("ev_sales", [1.0, 2.0, 3.0]))
    assert imp.mid == pytest.approx(20 * (2000 + 500) / 2000)


def test_forward_pe_method():
    imp = implied_price("fwd_pe", SUBJ, peers_with("fwd_pe", FIVE))
    # price × peer multiple / own forward P/E
    assert (imp.low, imp.mid, imp.high) == pytest.approx((24.0, 28.0, 32.0))
    assert imp.label == "Forward P/E"


@pytest.mark.parametrize("fwd", [None, 0.0, -8.0])
def test_forward_pe_excluded_without_positive_own_multiple(fwd):
    imp = implied_price("fwd_pe", replace(SUBJ, fwd_pe=fwd), peers_with("fwd_pe", FIVE))
    assert not imp.ok and "forward P/E" in imp.note


@pytest.mark.parametrize("ni", [-50.0, 0.0, None])
def test_pe_excluded_for_net_loss(ni):
    imp = implied_price("pe", replace(SUBJ, net_income=ni), peers_with("pe", FIVE))
    assert not imp.ok and imp.low is None and imp.high is None and "net loss" in imp.note


@pytest.mark.parametrize("ebitda", [-10.0, 0.0, None])
def test_ev_ebitda_excluded_for_negative_ebitda(ebitda):
    imp = implied_price("ev_ebitda", replace(SUBJ, ebitda=ebitda), peers_with("ev_ebitda", FIVE))
    assert not imp.ok and "EBITDA" in imp.note


@pytest.mark.parametrize("key", comps.EV_METHODS)
def test_ev_methods_not_meaningful_for_banks(key):
    bank = replace(SUBJ, is_financial=True)
    imp = implied_price(key, bank, peers_with(key, FIVE))
    assert not imp.ok and "banks" in imp.note
    assert implied_price("pe", bank, peers_with("pe", FIVE)).ok      # equity methods still work
    assert implied_price("pb", bank, peers_with("pb", FIVE)).ok


@pytest.mark.parametrize("book", [-100.0, 0.0])
def test_pb_excluded_for_negative_book(book):
    imp = implied_price("pb", replace(SUBJ, book=book), peers_with("pb", FIVE))
    assert not imp.ok and "negative book" in imp.note


def test_sales_methods_excluded_without_revenue():
    for key in ("ps", "ev_sales"):
        imp = implied_price(key, replace(SUBJ, revenue=None), peers_with(key, FIVE))
        assert not imp.ok and "no revenue" in imp.note


def test_ev_method_excluded_without_debt_data():
    imp = implied_price("ev_ebitda", replace(SUBJ, net_claims=None), peers_with("ev_ebitda", FIVE))
    assert not imp.ok and "debt/cash" in imp.note


def test_fewer_than_three_positive_peers_excluded():
    imp = implied_price("pe", SUBJ, peers_with("pe", [10.0, 12.0, -5.0, None]))
    assert not imp.ok and imp.n == 2 and "only 2 peer(s)" in imp.note


def test_non_positive_peers_left_out_with_note():
    imp = implied_price("pe", SUBJ, peers_with("pe", [10.0, 20.0, 30.0, -4.0, 0.0]))
    assert imp.ok and imp.n == 3 and imp.multiples == pytest.approx((15.0, 20.0, 25.0))
    assert imp.note == "2 peer(s) without a positive P/E left out"


@pytest.mark.parametrize("over", [dict(mcap=None), dict(mcap=0.0), dict(price=None), dict(price=0.0)])
def test_missing_market_cap_or_price_excluded(over):
    imp = implied_price("pe", replace(SUBJ, **over), peers_with("pe", FIVE))
    assert not imp.ok and "market cap" in imp.note


def test_negative_implied_equity_flagged():
    imp = implied_price("ev_sales", replace(SUBJ, net_claims=5000.0), peers_with("ev_sales", [1.0, 2.0, 3.0]))
    assert imp.mid < 0 and "negative" in imp.note
    assert imp.ok                                      # still returned; football field drops it


def test_exclusion_checked_before_peer_count():
    imp = implied_price("pe", replace(SUBJ, net_income=-1.0), peers_with("pe", [10.0]))
    assert "net loss" in imp.note and imp.n == 1


def test_implied_all_covers_every_multiple_in_order():
    peers = [snap(f"P{i}", pe=v, fwd_pe=v, ev_ebitda=v, ev_sales=v / 10, ps=v / 10, pb=v / 5)
             for i, v in enumerate(FIVE)]
    out = implied_all(SUBJ, peers)
    assert [i.key for i in out] == list(comps.MULTIPLES)
    assert all(i.ok and i.low <= i.mid <= i.high for i in out)


# ---- review fixes (Phase 3)
def test_clean_value_drops_yahoo_placeholders():
    assert comps.clean_value("ps", 0.0003) is None          # SKHY-style currency mix-up
    assert comps.clean_value("ps", 1.5) == 1.5
    assert comps.clean_value("net_margin", 0.0) is None     # placeholder zero margin
    assert comps.clean_value("net_margin", -0.1) == -0.1
    assert comps.clean_value("rev_growth", 0.0) == 0.0      # a real zero growth stays


def test_tiny_peer_multiples_excluded_from_stats():
    peers = [snap("A", ps=2.0), snap("B", ps=3.0), snap("C", ps=4.0), snap("D", ps=0.0001)]
    st = peer_stats(peers)
    assert st.count["ps"] == 3 and st.median["ps"] == 3.0


def test_forward_pe_excluded_across_currencies():
    s = replace(SUBJ, cross_currency=True)
    imp = implied_price("fwd_pe", s, peers_with("fwd_pe", [10.0, 12.0, 14.0]))
    assert not imp.ok and "currency" in imp.note


# ---- review fixes (Phase 6): implausible peer multiples (MSFT auto peers incl. CRWD P/E 2,124x)
def test_outlier_multiples_left_out_of_stats_but_kept_in_table():
    peers = [snap("A", pe=20.0, ev_ebitda=15.0), snap("B", pe=30.0, ev_ebitda=20.0),
             snap("C", pe=40.0, ev_ebitda=25.0), snap("CRWD", pe=2124.0, ev_ebitda=1272.0)]
    st = peer_stats(peers)
    assert st.median["pe"] == 30.0 and st.count["pe"] == 3 and st.mean["pe"] == pytest.approx(30.0)
    assert st.median["ev_ebitda"] == 20.0 and st.outliers == {"pe": ["CRWD 2,124x"], "ev_ebitda": ["CRWD 1,272x"]}
    rows = table_rows("MSFT", "Microsoft", 3e12, "USD", {}, peers)
    assert next(r for r in rows if r.symbol == "CRWD").values["pe"] == 2124.0     # still shown


@pytest.mark.parametrize("key, cap", [("pe", 150.0), ("fwd_pe", 150.0), ("ev_ebitda", 100.0),
                                      ("ev_sales", 50.0), ("ps", 50.0), ("pb", 100.0)])
def test_outlier_caps_per_multiple(key, cap):
    assert comps.peer_values(peers_with(key, [cap, cap + 0.1]), key) == [cap]    # at the cap is kept


def test_outlier_excluded_from_implied_price_with_note():
    imp = implied_price("pe", SUBJ, peers_with("pe", [10.0, 12.0, 14.0, 16.0, 18.0, 2124.0, 400.0]))
    assert imp.ok and imp.n == 5 and imp.multiples == pytest.approx((12.0, 14.0, 16.0))
    assert imp.note == "excluded (outlier, P/E > 150x): P6 2,124x, P7 400x"


def test_outlier_note_combines_with_non_positive_note():
    imp = implied_price("ev_sales", SUBJ, peers_with("ev_sales", [1.0, 2.0, 3.0, -1.0, 80.0]))
    assert imp.ok and imp.n == 3
    assert imp.note == "excluded (outlier, EV/Sales > 50x): P5 80x; 1 peer(s) without a positive EV/Sales left out"


def test_three_peer_rule_applies_after_outlier_exclusion():
    imp = implied_price("ev_ebitda", SUBJ, peers_with("ev_ebitda", [15.0, 20.0, 1272.0, 137.0]))
    assert not imp.ok and imp.n == 2
    assert imp.note.startswith("excluded: only 2 peer(s) with a plausible positive EV/EBITDA (need 3)")
    assert "excluded (outlier, EV/EBITDA > 100x): P3 1,272x, P4 137x" in imp.note
    assert peer_stats(peers_with("ev_ebitda", [15.0, 20.0, 1272.0, 137.0])).median["ev_ebitda"] is None
