"""Football-field valuation ranges (pure). All prices are per quoted share in the quote currency."""
from __future__ import annotations

from dataclasses import dataclass

from core.comps import Implied
from core.fmt import is_missing

FIELD_METHODS = ("pe", "ev_ebitda", "ps")   # comps methods shown on the football field
BANK_METHODS = ("pe", "pb", "ps")           # banks/insurers: EV methods are n/m, P/B is the anchor


@dataclass(frozen=True)
class Bar:
    """One football-field range (low–high, optional midpoint tick)."""

    label: str
    low: float
    high: float
    mid: float | None
    group: str                  # "DCF" | "Comps" | "Analysts" | "Market"
    note: str = ""


def _num(v: object) -> float | None:
    return None if is_missing(v) else float(v)  # type: ignore[arg-type]


def _bar(label: str, lo: float | None, hi: float | None, mid: float | None, group: str, note: str = "") -> Bar | None:
    if lo is None or hi is None:
        return None
    lo, hi = min(lo, hi), max(lo, hi)
    if hi <= 0:
        return None
    floor = " (low end floored at 0)" if lo < 0 else ""
    return Bar(label, max(lo, 0.0), hi, mid if mid is None or mid > 0 else None, group, note + floor)


def build(dcf_range: tuple[float | None, float | None, float | None] | None, implied: list[Implied],
          info: dict, low_52w: float | None, high_52w: float | None,
          dcf_note: str = "WACC ±1pp × terminal growth ±0.5pp", is_financial: bool = False) -> list[Bar]:
    """Ranges in display order: DCF, comps (P/E, EV/EBITDA, P/S), analyst targets, 52-week range."""
    bars: list[Bar | None] = []
    if dcf_range and all(v is not None and v > 0 for v in dcf_range):   # n/m DCF: no bar at all
        lo, mid, hi = dcf_range
        bars.append(_bar("DCF", lo, hi, mid, "DCF", dcf_note))
    by_key = {i.key: i for i in implied}
    for key in BANK_METHODS if is_financial else FIELD_METHODS:
        imp = by_key.get(key)
        if imp is not None and imp.ok:
            m = imp.multiples
            note = f"peer {imp.label} {m[0]:.1f}–{m[2]:.1f}x (median {m[1]:.1f}x, n={imp.n})" if m else ""
            bars.append(_bar(f"Comps · {imp.label}", imp.low, imp.high, imp.mid, "Comps", note))
    lo, hi, mean = (_num(info.get(k)) for k in ("targetLowPrice", "targetHighPrice", "targetMeanPrice"))
    n = info.get("numberOfAnalystOpinions")
    bars.append(_bar("Analyst targets", lo, hi, mean, "Analysts",
                     f"low–high, mean marked; {int(n)} analysts" if not is_missing(n) else "low–high, mean marked"))
    bars.append(_bar("52-week range", low_52w, high_52w, None, "Market", "traded low–high"))
    return [b for b in bars if b is not None]
