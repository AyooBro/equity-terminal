"""Earnings calendar and EPS beat/miss history from core.data_events.EarningsRaw (pure, no UI).

Units: EPS and revenue are in the *financial* currency (BP.L reports USD while it quotes GBp).
Surprise is always recomputed here as (actual - estimate) / |estimate| (a FRACTION), so Yahoo's
percent (get_earnings_dates) and fraction (earnings_history) units are never mixed.
get_earnings_dates timestamps are America/New_York for every exchange: they are converted to the
exchange time zone before taking the date (7203.T 23:00 NY is the next day in Tokyo).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any

import pandas as pd

from core.fmt import fmt_pct, is_missing

if TYPE_CHECKING:   # data_events imports streamlit/yfinance; this module stays pure
    from core.data_events import EarningsRaw

HISTORY_QUARTERS = 8
IN_LINE_ABS = 0.005          # |actual - estimate| below this (EPS units) counts as in line
NY_TZ = "America/New_York"


@dataclass
class NextEarnings:
    """Upcoming report. `date_end` is set when Yahoo gives a window (two dates)."""

    date: date | None
    date_end: date | None = None
    is_estimate: bool | None = None
    days_until: int | None = None
    eps_avg: float | None = None
    eps_low: float | None = None
    eps_high: float | None = None
    revenue_avg: float | None = None
    revenue_low: float | None = None
    revenue_high: float | None = None
    currency: str | None = None      # financial currency of EPS / revenue
    source: str = "calendar"         # "calendar" | "earnings dates"


@dataclass
class EpsQuarter:
    """One reported quarter (oldest -> newest in EarningsData.history)."""

    date: date                       # report date (exchange-local) or quarter end (history fallback)
    label: str
    estimate: float | None
    actual: float
    surprise: float | None           # fraction; None when the estimate is 0 / missing
    result: str                      # "beat" | "miss" | "in line" | "n/a"


@dataclass
class EarningsData:
    """Everything the earnings card and EPS chart need."""

    next: NextEarnings | None
    history: list[EpsQuarter] = field(default_factory=list)
    history_source: str | None = None   # "earnings dates" (report dates) | "earnings history" (quarter ends)
    currency: str | None = None
    beats: int = 0
    misses: int = 0
    in_line: int = 0
    avg_surprise: float | None = None
    summary: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def rated(self) -> int:
        """Quarters with a beat / miss / in-line verdict."""
        return self.beats + self.misses + self.in_line


def _num(v: Any) -> float | None:
    return None if is_missing(v) else float(v)


def _as_date(v: Any) -> date | None:
    """datetime.date / datetime / Timestamp / str -> date (None when unparseable)."""
    if v is None:
        return None
    if isinstance(v, date) and not isinstance(v, datetime):
        return v
    try:
        ts = pd.Timestamp(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(ts) else ts.date()


def _local_index(df: pd.DataFrame, tz: str | None) -> pd.DatetimeIndex:
    """Index as tz-aware timestamps in the exchange tz (naive values are taken as New York time)."""
    idx = pd.DatetimeIndex(pd.to_datetime(df.index, errors="coerce"))
    if idx.tz is None:
        idx = idx.tz_localize(NY_TZ, ambiguous="NaT", nonexistent="shift_forward")
    try:
        return idx.tz_convert(tz or NY_TZ)
    except Exception:  # noqa: BLE001 - unknown tz name
        return idx


def classify(actual: float | None, estimate: float | None) -> tuple[float | None, str]:
    """(surprise fraction, 'beat'|'miss'|'in line'|'n/a'); in line when |actual - estimate| < 0.005."""
    if actual is None or estimate is None:
        return None, "n/a"
    diff = actual - estimate
    surprise = None if estimate == 0 else diff / abs(estimate)
    if abs(diff) < IN_LINE_ABS:
        return surprise, "in line"
    return surprise, ("beat" if diff > 0 else "miss")


def _labels(dates: list[date]) -> list[str]:
    """"Nov '26" per quarter; falls back to the full date when two reports share a month."""
    short = [f"{d:%b} '{d:%y}" for d in dates]
    return [s if short.count(s) == 1 else d.isoformat() for s, d in zip(short, dates, strict=False)]


def _history_from_dates(dates: pd.DataFrame, tz: str | None, now: datetime) -> list[EpsQuarter]:
    if dates.empty or "Reported EPS" not in dates.columns:
        return []
    df = dates.copy()
    df.index = _local_index(df, tz)
    df = df[df.index.notna() & (df.index <= now)]
    df = df[pd.to_numeric(df["Reported EPS"], errors="coerce").notna()]
    if df.empty:
        return []
    df = df.assign(_d=[ts.date() for ts in df.index]).sort_index(ascending=False)
    df = df.drop_duplicates(subset="_d", keep="first").head(HISTORY_QUARTERS).iloc[::-1]
    days = list(df["_d"])
    out = []
    for d, label, (_, r) in zip(days, _labels(days), df.iterrows(), strict=False):
        act, est = _num(r.get("Reported EPS")), _num(r.get("EPS Estimate"))
        if act is None:
            continue
        s, res = classify(act, est)
        out.append(EpsQuarter(date=d, label=label, estimate=est, actual=act, surprise=s, result=res))
    return out


def _history_from_history(hist: pd.DataFrame) -> list[EpsQuarter]:
    """Fallback: earnings_history (4 rows, quarter-end index, ascending)."""
    if hist.empty or "epsActual" not in hist.columns:
        return []
    df = hist.copy()
    df.index = pd.to_datetime(df.index, errors="coerce")
    df = df[df.index.notna()].sort_index()
    df = df[pd.to_numeric(df["epsActual"], errors="coerce").notna()]
    df = df[~df.index.duplicated(keep="last")].tail(HISTORY_QUARTERS)
    days = [ts.date() for ts in df.index]
    out = []
    for d, label, (_, r) in zip(days, _labels(days), df.iterrows(), strict=False):
        act, est = _num(r.get("epsActual")), _num(r.get("epsEstimate"))
        s, res = classify(act, est)
        out.append(EpsQuarter(date=d, label=label, estimate=est, actual=act, surprise=s, result=res))
    return out


def _today(now: datetime, tz: str | None) -> date:
    try:
        return pd.Timestamp(now).tz_convert(tz or NY_TZ).date()
    except Exception:  # noqa: BLE001
        return now.date()


def next_earnings(raw: EarningsRaw, tz: str | None, currency: str | None, now: datetime) -> NextEarnings | None:
    """Calendar 'Earnings Date' first (1 date or a 2-date window), else the first future dates-frame row."""
    cal = raw.calendar or {}
    today = _today(now, tz)
    cal_dates = cal.get("Earnings Date")
    cal_dates = cal_dates if isinstance(cal_dates, (list, tuple)) else ([cal_dates] if cal_dates else [])
    parsed = sorted(d for d in (_as_date(x) for x in cal_dates) if d is not None)
    start = end = None
    source = "calendar"
    is_est = cal.get("Is Earnings Date Estimate")
    if parsed and parsed[-1] >= today:
        start, end = parsed[0], (parsed[-1] if len(parsed) > 1 and parsed[-1] != parsed[0] else None)
    else:
        is_est = None   # stale / missing calendar date: its estimate flag says nothing
    est_from_dates = None
    if not raw.dates.empty:   # first future row: date fallback + EPS estimate fallback (7203.T calendar has none)
        df = raw.dates.copy()
        df.index = _local_index(df, tz)
        fut = df[df.index.notna() & (df.index > now)].sort_index()
        if not fut.empty:
            est_from_dates = _num(fut.iloc[0].get("EPS Estimate"))
            local = fut.index[0].date()
            if start is None:
                start, source, is_est = local, "earnings dates", None
            elif end is None and abs((local - start).days) <= 1:
                start = local   # calendar dates are UTC dates; prefer the exchange-local date of the same event
    if parsed and parsed[-1] < today:
        cal = {}        # that report is out: its consensus must not be shown for the next one
    eps_avg = _num(cal.get("Earnings Average"))
    if start is None and eps_avg is None:
        return None
    return NextEarnings(
        date=start, date_end=end, is_estimate=bool(is_est) if is_est is not None else None,
        days_until=(start - today).days if start else None,
        eps_avg=eps_avg if eps_avg is not None else est_from_dates,
        eps_low=_num(cal.get("Earnings Low")), eps_high=_num(cal.get("Earnings High")),
        revenue_avg=_num(cal.get("Revenue Average")), revenue_low=_num(cal.get("Revenue Low")),
        revenue_high=_num(cal.get("Revenue High")), currency=currency, source=source)


def summarize(history: list[EpsQuarter]) -> tuple[int, int, int, float | None, str]:
    """(beats, misses, in line, avg surprise, 'Beat N of last M quarters, avg surprise x%')."""
    beats = sum(q.result == "beat" for q in history)
    misses = sum(q.result == "miss" for q in history)
    inline = sum(q.result == "in line" for q in history)
    rated = beats + misses + inline
    surprises = [q.surprise for q in history if q.surprise is not None]
    avg = sum(surprises) / len(surprises) if surprises else None
    if not rated:
        return beats, misses, inline, avg, "No reported quarters with a consensus estimate."
    text = f"Beat {beats} of last {rated} quarters"
    if inline:
        text += f" ({inline} in line, {misses} missed)"
    if avg is not None:
        text += f", avg surprise {fmt_pct(avg, 1, signed=True)}"
    return beats, misses, inline, avg, text + "."


def build_earnings(raw: EarningsRaw | None, *, tz: str | None, currency: str | None,
                   now: datetime | None = None) -> EarningsData:
    """Normalize the raw bundle. Never raises on empty / partial data."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if raw is None:
        return EarningsData(next=None, currency=currency, summary="No earnings data.")
    notes = list(raw.errors)
    history = _history_from_dates(raw.dates, tz, now)
    source = "earnings dates" if history else None
    if not history:
        history = _history_from_history(raw.history)
        source = "earnings history" if history else None
        if history:
            notes.append("Report dates unavailable: quarters are labelled by fiscal quarter end.")
    beats, misses, inline, avg, text = summarize(history)
    return EarningsData(next=next_earnings(raw, tz, currency, now), history=history, history_source=source,
                        currency=currency, beats=beats, misses=misses, in_line=inline, avg_surprise=avg,
                        summary=text, notes=notes)
