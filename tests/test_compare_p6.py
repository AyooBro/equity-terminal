"""Compare: the chart caption's 1Y best/worst agrees with the table's '1Y return' row (one definition)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from core import compare


def _s(start: str, end: str, tz: str, hour: int, drift: float, seed: int) -> pd.Series:
    idx = pd.bdate_range(start, end).tz_localize(tz) + pd.Timedelta(hours=hour)
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.cumprod(1 + drift + rng.normal(0, 0.01, len(idx))), index=idx)


def test_caption_best_matches_table_best_for_1y():
    from ui.sections.compare import RANGES, perf_caption
    closes = {"NVDA": _s("2023-01-02", "2026-12-18", "America/New_York", 16, 0.0002, 1),
              "SPY": _s("2023-01-02", "2026-12-18", "America/New_York", 16, 0.0004, 2),
              "7203.T": _s("2023-01-02", "2026-12-17", "Asia/Tokyo", 15, 0.0001, 3),   # a day behind
              "RIVN": _s("2023-01-02", "2026-12-18", "America/New_York", 16, -0.001, 4)}
    rows = compare.build_table({s: compare.metrics_for({}, c, None) for s, c in closes.items()})
    ret_row = next(r for r in rows if r.key == "ret_1y")
    rets = compare.range_returns(closes, RANGES["1Y"])
    assert rets == ret_row.values
    best = max(rets, key=lambda s: rets[s])
    text = perf_caption(rets, "1Y", pd.Timestamp("2025-12-18"))
    assert ret_row.best == best and text.startswith(f"1Y return: best {best} ")
    assert "table's 1Y return" in text and "2025-12-18" in text


def test_caption_names_short_histories():
    from ui.sections.compare import perf_caption
    text = perf_caption({"A": 0.1, "B": None}, "5Y", pd.Timestamp("2022-01-03"))
    assert "B: less than 5Y of history" in text and "table" not in text
    assert perf_caption({"A": None}, "5Y", pd.Timestamp("2022-01-03")).startswith("No ticker has 5Y")


def test_beta_hover_says_yahoo_and_explains_na():
    src = compare.SPEC_BY_KEY["beta"].source
    assert src.startswith("Yahoo beta") and "N/A" in src
