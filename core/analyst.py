"""Analyst consensus: recommendation distribution, price targets, recent rating changes (pure).

Input is `core.data_events.AnalystRaw` (recommendations / upgrades_downgrades / analyst_price_targets
as yfinance returns them) plus the quote price and currency from the CompanyProfile and, optionally,
the raw `info` dict (numberOfAnalystOpinions, recommendationMean, recommendationKey).

- Consensus score = weighted mean of the current month's counts with 1 = strong buy ... 5 = strong sell;
  label: <=1.5 Strong buy, <=2.5 Buy, <=3.5 Hold, <=4.5 Sell, else Strong sell.
- Targets are in the QUOTE currency (GBp for BP.L) and are never converted. Upside = target / price - 1.
- Rating changes (upgrades_downgrades) exist for US listings only; '' and 0.0 mean missing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

from core.fmt import is_missing

GRADES = ("strongBuy", "buy", "hold", "sell", "strongSell")
GRADE_LABELS = {"strongBuy": "Strong buy", "buy": "Buy", "hold": "Hold", "sell": "Sell", "strongSell": "Strong sell"}
GRADE_WEIGHTS = {"strongBuy": 1, "buy": 2, "hold": 3, "sell": 4, "strongSell": 5}
TARGET_KEYS = ("low", "mean", "median", "high")
ACTION_LABELS = {"up": "Upgrade", "down": "Downgrade", "init": "Initiated", "main": "Maintained",
                 "reit": "Reiterated"}
CHANGE_WINDOW_DAYS = 90
MAX_CHANGES = 10
MAX_PRIOR_MONTHS = 3


@dataclass
class RecMonth:
    """Rating counts for one month ('0m' = current)."""

    period: str
    label: str                       # "Now", "1 mo ago", ...
    counts: dict[str, int]

    @property
    def total(self) -> int:
        """Number of ratings this month."""
        return sum(self.counts.values())

    @property
    def buys(self) -> int:
        """Strong buy + buy ratings."""
        return self.counts.get("strongBuy", 0) + self.counts.get("buy", 0)

    @property
    def sells(self) -> int:
        """Sell + strong sell ratings."""
        return self.counts.get("sell", 0) + self.counts.get("strongSell", 0)

    @property
    def buy_share(self) -> float | None:
        """Fraction of ratings that are buy or strong buy."""
        return self.buys / self.total if self.total else None

    @property
    def score(self) -> float | None:
        """Consensus score, 1 = strong buy … 5 = strong sell (None when no ratings)."""
        return consensus_score(self.counts)


@dataclass
class RatingChange:
    """One row of upgrades_downgrades (targets in quote currency, None when missing/0)."""

    date: datetime
    firm: str
    action: str                      # raw code: up / down / init / main / reit
    action_label: str
    from_grade: str | None = None
    to_grade: str | None = None
    target: float | None = None
    prior_target: float | None = None
    target_action: str | None = None  # Raises / Lowers / Maintains / Announces / ...

    @property
    def target_change(self) -> float | None:
        """Fractional change of the firm's price target (None if either side missing)."""
        if self.target is None or self.prior_target is None or self.prior_target <= 0:
            return None
        return self.target / self.prior_target - 1.0


@dataclass
class AnalystView:
    """Everything the analyst section draws. Missing numbers are None."""

    months: list[RecMonth] = field(default_factory=list)      # newest first (Now, 1 mo ago, ...)
    score: float | None = None
    label: str | None = None
    n_ratings: int | None = None                               # analysts in the current distribution
    targets: dict[str, float | None] = field(default_factory=dict)
    upside: dict[str, float | None] = field(default_factory=dict)
    price: float | None = None
    currency: str | None = None
    n_opinions: int | None = None                              # info numberOfAnalystOpinions
    yahoo_mean: float | None = None                            # info recommendationMean
    yahoo_key: str | None = None                               # info recommendationKey
    changes: list[RatingChange] = field(default_factory=list)  # latest MAX_CHANGES + 90-day up/downs, newest first
    counts: dict[str, int] = field(default_factory=dict)       # last 90 days: up/down/init/main
    has_history: bool = False                                  # upgrades frame non-empty
    errors: list[str] = field(default_factory=list)

    @property
    def current(self) -> RecMonth | None:
        """This month's distribution (period '0m'), or None."""
        return self.months[0] if self.months and self.months[0].period == "0m" else None

    @property
    def has_targets(self) -> bool:
        """True when any of Yahoo's price targets is present."""
        return any(self.targets.get(k) is not None for k in TARGET_KEYS)

    @property
    def has_coverage(self) -> bool:
        """True when there is any analyst data at all (ratings, targets or rating changes)."""
        return bool(self.months) or self.has_targets or self.has_history


def _num(value: Any) -> float | None:
    """Float or None; 0.0 and negatives count as missing (Yahoo's placeholder)."""
    if is_missing(value):
        return None
    v = float(value)
    return v if v > 0 else None


def _text(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and value != value):
        return None
    s = str(value).strip()
    return s or None


def consensus_label(score: float | None) -> str | None:
    """Map a 1..5 mean rating to its label (None if missing)."""
    if score is None:
        return None
    for cut, name in ((1.5, "Strong buy"), (2.5, "Buy"), (3.5, "Hold"), (4.5, "Sell")):
        if score <= cut:
            return name
    return "Strong sell"


def consensus_score(counts: dict[str, int]) -> float | None:
    """Weighted mean rating (1 strong buy ... 5 strong sell); None when no ratings."""
    total = sum(counts.get(g, 0) for g in GRADES)
    if total <= 0:
        return None
    return sum(GRADE_WEIGHTS[g] * counts.get(g, 0) for g in GRADES) / total


def _month_no(period: Any) -> int | None:
    m = re.fullmatch(r"-?(\d+)m", str(period).strip())
    return int(m.group(1)) if m else None


def month_label(n: int) -> str:
    """0 -> 'Now', 1 -> '1 mo ago'."""
    return "Now" if n == 0 else f"{n} mo ago"


def parse_recommendations(df: pd.DataFrame | None) -> list[RecMonth]:
    """Current month plus up to MAX_PRIOR_MONTHS prior months, newest first; [] if unusable."""
    if not isinstance(df, pd.DataFrame) or df.empty or "period" not in df.columns:
        return []
    rows: dict[int, RecMonth] = {}
    for _, r in df.iterrows():
        n = _month_no(r.get("period"))
        if n is None or n in rows or n > MAX_PRIOR_MONTHS:
            continue
        counts = {g: (0 if is_missing(r.get(g)) else max(int(float(r.get(g))), 0)) for g in GRADES}
        if sum(counts.values()) == 0:
            continue
        rows[n] = RecMonth(period=f"{-n}m" if n else "0m", label=month_label(n), counts=counts)
    return [rows[n] for n in sorted(rows)]


def implied_upside(target: float | None, price: float | None) -> float | None:
    """target / price - 1 as a fraction; None when either is missing or price <= 0."""
    if target is None or price is None or price <= 0:
        return None
    return target / price - 1.0


def _to_naive_utc(ts: Any) -> datetime | None:
    try:
        t = pd.Timestamp(ts)
    except (TypeError, ValueError):
        return None
    if pd.isna(t):
        return None
    if t.tzinfo is not None:
        t = t.tz_convert("UTC").tz_localize(None)
    return t.to_pydatetime()


def parse_changes(df: pd.DataFrame | None) -> list[RatingChange]:
    """All rating changes newest first, tz-naive UTC.

    Dates come from a 'GradeDate' column when present, else from a DatetimeIndex; any other
    index (e.g. a RangeIndex after reset_index) yields [] rather than 1970 epoch dates.
    """
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    if "GradeDate" in df.columns:
        dates = list(pd.to_datetime(df["GradeDate"], errors="coerce"))
    elif isinstance(df.index, pd.DatetimeIndex):
        dates = list(df.index)
    else:
        return []
    out: list[RatingChange] = []
    for raw_date, (_, r) in zip(dates, df.iterrows(), strict=True):
        date = _to_naive_utc(raw_date)
        if date is None:
            continue
        code = (_text(r.get("Action")) or "").lower()
        out.append(RatingChange(
            date=date, firm=_text(r.get("Firm")) or "N/A", action=code,
            action_label=ACTION_LABELS.get(code, code.capitalize() or "N/A"),
            from_grade=_text(r.get("FromGrade")), to_grade=_text(r.get("ToGrade")),
            target=_num(r.get("currentPriceTarget")), prior_target=_num(r.get("priorPriceTarget")),
            target_action=_text(r.get("priceTargetAction"))))
    out.sort(key=lambda c: c.date, reverse=True)
    return out


def _in_window(changes: list[RatingChange], now: datetime | None, days: int) -> list[RatingChange]:
    now = now or datetime.now(timezone.utc)
    now = now.astimezone(timezone.utc).replace(tzinfo=None) if now.tzinfo else now
    cutoff = now - timedelta(days=days)
    return [c for c in changes if cutoff <= c.date <= now + timedelta(days=1)]


def select_changes(changes: list[RatingChange], now: datetime | None = None, limit: int = MAX_CHANGES,
                   days: int = CHANGE_WINDOW_DAYS) -> list[RatingChange]:
    """Latest `limit` actions plus every upgrade/downgrade in the counted window (newest first), so
    the table always shows the rating changes that the 90-day counts mention."""
    keep = {id(c) for c in changes[:limit]}
    keep |= {id(c) for c in _in_window(changes, now, days) if c.action in ("up", "down")}
    return [c for c in changes if id(c) in keep]


def change_counts(changes: list[RatingChange], now: datetime | None = None,
                  days: int = CHANGE_WINDOW_DAYS) -> dict[str, int]:
    """Counts in the last `days`: up, down, init, main (maintained + reiterated)."""
    out = {"up": 0, "down": 0, "init": 0, "main": 0}
    for c in _in_window(changes, now, days):
        key = "main" if c.action in ("main", "reit") else c.action
        if key in out:
            out[key] += 1
    return out


def build_analyst(raw: Any, price: float | None, currency: str | None, info: dict | None = None,
                  now: datetime | None = None) -> AnalystView:
    """Assemble the analyst view from an AnalystRaw-like object (or None) and optional info."""
    view = AnalystView(currency=currency, errors=list(getattr(raw, "errors", []) or []))
    info = info if isinstance(info, dict) else {}
    view.months = parse_recommendations(getattr(raw, "recommendations", None))
    cur = view.current
    if cur is not None:
        view.score = consensus_score(cur.counts)
        view.label = consensus_label(view.score)
        view.n_ratings = cur.total
    targets = getattr(raw, "targets", None) or {}
    targets = targets if isinstance(targets, dict) else {}
    info_keys = {"low": "targetLowPrice", "mean": "targetMeanPrice", "median": "targetMedianPrice",
                 "high": "targetHighPrice"}
    view.targets = {k: _num(targets.get(k)) if _num(targets.get(k)) is not None else _num(info.get(info_keys[k]))
                    for k in TARGET_KEYS}
    view.price = _num(price) or _num(targets.get("current")) or _num(info.get("currentPrice"))
    view.upside = {k: implied_upside(view.targets[k], view.price) for k in TARGET_KEYS}
    n_op = info.get("numberOfAnalystOpinions")
    view.n_opinions = None if is_missing(n_op) or float(n_op) <= 0 else int(float(n_op))
    view.yahoo_mean = _num(info.get("recommendationMean"))
    key = _text(info.get("recommendationKey"))
    view.yahoo_key = None if key is None or key.lower() == "none" else key.replace("_", " ")
    all_changes = parse_changes(getattr(raw, "upgrades", None))
    view.has_history = bool(all_changes)
    view.changes = select_changes(all_changes, now)
    view.counts = change_counts(all_changes, now) if all_changes else {}
    return view
