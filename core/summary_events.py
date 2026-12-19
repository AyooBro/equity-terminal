"""Event metrics for the summary (earnings record, analyst consensus, headline tally, insider activity)
plus the rounding/guard helpers shared with core.summary_data. Same contract: JSON-safe, never raises
past `_part`."""
from __future__ import annotations

from typing import Any, Callable

from core.analyst import build_analyst
from core.data_events import get_analyst_raw, get_earnings_raw, get_news_raw, get_ownership_raw
from core.earnings import build_earnings
from core.fmt import is_missing
from core.fundamentals import Fundamentals
from core.models import CompanyProfile
from core.news import parse_news, subject_terms, tally
from core.ownership import build_ownership
from core.ratio_context import quote_major

EPS_QUARTERS = 8                     # beats/misses tally over the last N reported quarters


def r4(value: Any) -> float | None:
    """Float rounded to 4 significant figures; None for missing / NaN / inf."""
    if is_missing(value):
        return None
    v = float(value)
    return 0.0 if v == 0 else float(f"{v:.4g}")


def px(value: Any) -> float | None:
    """Price-like value (price, target, fair value) to 6 significant figures: $304.53 stays $304.53."""
    if is_missing(value):
        return None
    v = float(value)
    return 0.0 if v == 0 else float(f"{v:.6g}")


def _part(gaps: list[str], name: str, fn: Callable[..., Any], *args: Any) -> Any:
    """Run one sub-part; any exception -> None plus a gap entry."""
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 - one bad part must not sink the summary
        gaps.append(f"{name}: {type(exc).__name__}: {str(exc)[:80]}")
        return None


def _earnings(p: CompanyProfile) -> dict[str, Any] | None:
    er = get_earnings_raw(p.symbol)
    if er.value is None:
        raise ValueError(er.error or "no earnings data")
    ed = build_earnings(er.value, tz=p.exchange_tz, currency=p.financial_currency or quote_major(p.currency)[0])
    last = ed.history[-EPS_QUARTERS:]
    d = {"next": ed.next.date.isoformat() if ed.next and ed.next.date else None,
         "days_until": ed.next.days_until if ed.next else None,
         "beats": sum(q.result == "beat" for q in last), "misses": sum(q.result == "miss" for q in last),
         "in_line": sum(q.result == "in line" for q in last), "quarters": len(last)}
    return {k: v for k, v in d.items() if v is not None}


def _analyst(p: CompanyProfile, fund: Fundamentals | None) -> dict[str, Any] | None:
    res = get_analyst_raw(p.symbol)
    view = build_analyst(res.value, p.price, p.currency, (fund.info if fund else None) or None)
    if not view.has_coverage:
        return None
    cur = view.current
    d = {"label": view.label, "score": r4(view.score), "n": view.n_ratings,
         "buy_share": r4(cur.buy_share) if cur else None,
         "target_mean": px(view.targets.get("mean")), "target_upside": r4(view.upside.get("mean"))}
    return {k: v for k, v in d.items() if v is not None} or None


def news_part(p: CompanyProfile) -> dict[str, Any] | None:
    """Headline sentiment tally (relevant headlines when any), None when there are none."""
    res = get_news_raw(p.symbol)
    if not res.ok:
        raise ValueError(res.error or "no news")
    subject = subject_terms(p.symbol, p.name) if p.quote_type == "EQUITY" else None
    items = parse_news(res.value, subject, (p.symbol,))
    about = [i for i in items if i.relevant] or items
    t = tally(about)
    return t if t["total"] else None


def _insiders(p: CompanyProfile) -> dict[str, Any] | None:
    orr = get_ownership_raw(p.symbol)
    if orr.value is None:
        raise ValueError(orr.error or "no ownership data")
    od = build_ownership(orr.value, symbol=p.symbol, currency=p.currency)
    s = od.summary_6m
    if s is None or (s.buy_count == 0 and s.sell_count == 0):
        return None
    d = {"buys": s.buy_count, "sells": s.sell_count, "net_shares": r4(s.net_shares)}
    if od.value_reliable and (s.buy_value or s.sell_value):
        d.update(net_value=px(s.net_value), value_ccy=od.value_currency)
    return d


def events_part(p: CompanyProfile, fund: Fundamentals | None, gaps: list[str]) -> dict[str, Any]:
    """Earnings, analyst, news and 6-month insider metrics; each failed part -> None plus a `gaps` entry."""
    d = {"earnings": _part(gaps, "earnings", _earnings, p),
         "analyst": _part(gaps, "analyst", _analyst, p, fund),
         "news": _part(gaps, "news", news_part, p),
         "insiders_6m": _part(gaps, "insiders", _insiders, p)}
    return {k: v for k, v in d.items() if v is not None}
