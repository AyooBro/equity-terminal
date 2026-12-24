"""DCF sensitivity grids (pure): equity value over WACC × terminal growth and growth shift × target margin.

Split from core/dcf.py (which holds the FCFF model itself); every cell is one `dcf.run`.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, Sequence

from core.dcf import Assumptions, run


def grid(base: Assumptions, rows: Sequence[float], cols: Sequence[float],
         apply: Callable[[Assumptions, float, float], Assumptions]) -> list[list[float | None]]:
    """Equity value for every (row, col) pair; None where the model cannot run or its result is
    not meaningful (negative terminal cash flow)."""
    out = []
    for r in rows:
        line = []
        for c in cols:
            res = run(apply(base, r, c))
            line.append(None if res.error or (res.equity > 0 and not res.meaningful) else res.equity)
        out.append(line)
    return out


def wacc_tg_grid(base: Assumptions, waccs: Sequence[float], tgs: Sequence[float]) -> list[list[float | None]]:
    """Rows = WACC, columns = terminal growth."""
    return grid(base, waccs, tgs, lambda a, w, g: replace(a, wacc=w, terminal_growth=g))


def growth_margin_grid(base: Assumptions, shifts: Sequence[float],
                       margins: Sequence[float]) -> list[list[float | None]]:
    """Rows = shift added to every year's revenue growth, columns = target operating margin."""
    return grid(base, shifts, margins,
                lambda a, s, m: replace(a, growth=tuple(g + s for g in a.growth), target_margin=m))


def steps(center: float, step: float, n: int = 2) -> list[float]:
    """[center − n·step, …, center, …, center + n·step] (rounded to avoid float noise)."""
    return [round(center + step * i, 6) for i in range(-n, n + 1)]
