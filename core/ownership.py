"""Ownership split, top holders and insider activity from core.data_events.OwnershipRaw (pure, no UI).

Units: percents are FRACTIONS. Holder `value` is Yahoo's Shares x last price in the quote currency,
converted here to the MAJOR unit (GBp/ILA/ZAc / 100). Insider Value is only trusted for USD-quoted
listings (BP.L texts quote prices that do not match its GBp quote); elsewhere it is flagged approximate.
Insider direction comes only from the free-text `Text` column (Shares are always positive).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any

import pandas as pd

from core.fmt import is_missing
from core.ratio_context import quote_major

if TYPE_CHECKING:   # data_events imports streamlit/yfinance; this module stays pure
    from core.data_events import OwnershipRaw

MONTHS_CHART = 12
STALE_DAYS = 365
# order matters: "Buy Back" before "Buy"
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("buyback", re.compile(r"\bbuy\s*-?\s*back", re.I)),
    ("gift", re.compile(r"\bgift", re.I)),
    ("award", re.compile(r"\b(award|grant)", re.I)),
    ("exercise", re.compile(r"\b(exercise|conversion)", re.I)),
    ("sell", re.compile(r"\b(sale|sold|sell)", re.I)),
    ("buy", re.compile(r"\b(bought|purchase|buy)", re.I)),
)
DIRECTION = {"buy": 1, "sell": -1}
KIND_LABEL = {"buy": "Buy", "sell": "Sell", "buyback": "Buyback", "award": "Award", "gift": "Gift",
              "exercise": "Exercise", "other": "Other"}


@dataclass
class OwnershipSplit:
    """Who owns the shares: insider / institution / other fractions and the institution count."""

    insiders: float | None
    institutions: float | None
    other: float | None              # 1 - insiders - institutions, clamped at 0; None if either is missing
    institutions_count: int | None
    float_held: float | None         # institutions' share of the float


@dataclass
class Holder:
    """One institutional or mutual-fund holder from Yahoo's 13F-based top-10 lists."""

    name: str
    shares: float | None
    pct_held: float | None           # fraction of shares outstanding
    value: float | None              # quote currency, MAJOR unit (current price, not at report date)
    pct_change: float | None         # fraction, change in shares vs prior filing
    date_reported: date | None


@dataclass
class InsiderTx:
    """One insider filing, classified from Yahoo's text (buy / sell / award / …)."""

    date: date | None
    insider: str
    position: str
    kind: str                        # buy / sell / buyback / award / gift / exercise / other
    direction: int                   # +1 buy, -1 sell, 0 otherwise
    shares: float | None
    value: float | None
    text: str
    ownership: str = ""


@dataclass
class InsiderSummary:
    """Open-market insider buys and sells over the last N months (counts, shares, values)."""

    months: int
    start: date | None = None        # first day counted (1st of the month, same window as the monthly chart)
    buy_count: int = 0
    buy_shares: float = 0.0
    buy_value: float = 0.0
    sell_count: int = 0
    sell_shares: float = 0.0
    sell_value: float = 0.0

    @property
    def net_shares(self) -> float:
        """Shares bought − shares sold."""
        return self.buy_shares - self.sell_shares

    @property
    def net_value(self) -> float:
        """Value bought − value sold."""
        return self.buy_value - self.sell_value


@dataclass
class OwnershipData:
    """Normalized ownership view for the earnings & owners section, with notes on data quality."""

    split: OwnershipSplit | None
    institutional: list[Holder] = field(default_factory=list)
    mutualfund: list[Holder] = field(default_factory=list)
    transactions: list[InsiderTx] = field(default_factory=list)   # newest first
    summary_6m: InsiderSummary | None = None
    summary_12m: InsiderSummary | None = None
    monthly: pd.DataFrame = field(default_factory=pd.DataFrame)  # index month label; buy/sell/net shares+values
    holder_currency: str | None = None      # major unit of the quote currency
    value_currency: str | None = None       # insider Value currency ("USD" when reliable)
    value_reliable: bool = True
    notes: list[str] = field(default_factory=list)


def _num(v: Any) -> float | None:
    try:
        return None if v is None or pd.isna(v) or is_missing(v) else float(v)
    except (TypeError, ValueError):
        return None


def _str(v: Any) -> str:
    try:
        return "" if v is None or pd.isna(v) else str(v).strip()
    except (TypeError, ValueError):
        return str(v).strip()


def _date(v: Any) -> date | None:
    try:
        ts = pd.Timestamp(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(ts) else ts.date()


def is_us_listing(symbol: str, currency: str | None) -> bool:
    """US listing = USD quote and no exchange suffix (BP.L, 7203.T are not)."""
    return (currency or "").upper() == "USD" and "." not in (symbol or "")


def classify_text(text: str) -> str:
    """Transaction kind from Yahoo's free text ('Sale at price 326.64 per share.' -> 'sell')."""
    t = _str(text)
    if not t:
        return "other"
    for kind, rx in _RULES:
        if rx.search(t):
            return kind
    return "other"


def ownership_split(major: pd.DataFrame) -> OwnershipSplit | None:
    """major_holders (index labels, column 'Value') -> fractions; None when empty."""
    if major is None or major.empty:
        return None
    col = "Value" if "Value" in major.columns else major.columns[0]
    vals = {str(k): _num(v) for k, v in major[col].items()}
    ins, inst = vals.get("insidersPercentHeld"), vals.get("institutionsPercentHeld")
    if ins is None and inst is None:
        return None
    other = None if ins is None or inst is None else max(0.0, 1.0 - ins - inst)
    cnt = vals.get("institutionsCount")
    return OwnershipSplit(insiders=ins, institutions=inst, other=other,
                          institutions_count=int(cnt) if cnt is not None else None,
                          float_held=vals.get("institutionsFloatPercentHeld"))


def holders(df: pd.DataFrame, factor: float = 1.0) -> list[Holder]:
    """Top holders sorted by shares desc; `factor` converts Value to the major unit (0.01 for GBp)."""
    if df is None or df.empty or "Holder" not in df.columns:
        return []
    out = []
    for _, r in df.iterrows():
        val = _num(r.get("Value"))
        out.append(Holder(name=_str(r.get("Holder")), shares=_num(r.get("Shares")), pct_held=_num(r.get("pctHeld")),
                          value=val * factor if val is not None else None, pct_change=_num(r.get("pctChange")),
                          date_reported=_date(r.get("Date Reported"))))
    return sorted(out, key=lambda h: h.shares if h.shares is not None else -1.0, reverse=True)


def insider_transactions(df: pd.DataFrame) -> list[InsiderTx]:
    """Columns selected by name (order varies), exact duplicates dropped, newest first."""
    if df is None or df.empty:
        return []
    cols = [c for c in ("Start Date", "Insider", "Position", "Text", "Shares", "Value", "Ownership") if c in df.columns]
    sub = df[cols].drop_duplicates()
    out = []
    for _, r in sub.iterrows():
        kind = classify_text(r.get("Text"))
        sh = _num(r.get("Shares"))
        out.append(InsiderTx(date=_date(r.get("Start Date")), insider=_str(r.get("Insider")),
                             position=_str(r.get("Position")), kind=kind, direction=DIRECTION.get(kind, 0),
                             shares=abs(sh) if sh is not None else None, value=_num(r.get("Value")),
                             text=_str(r.get("Text")), ownership=_str(r.get("Ownership"))))
    return sorted(drop_shadow_rows(out), key=lambda t: t.date or date.min, reverse=True)


def drop_shadow_rows(txs: list[InsiderTx]) -> list[InsiderTx]:
    """Drop 'Other' rows without a value that shadow a classified row (buy, sell, gift, award, …) by the same insider on the same day for the
    same share count (Yahoo often lists a Form 4 sale twice: once priced, once as a bare 'Other' line)."""
    trades = {(t.date, t.insider.upper(), t.shares)
              for t in txs if t.kind != "other" and t.shares}
    return [t for t in txs if not (t.kind == "other" and not t.value and t.shares
                                   and (t.date, t.insider.upper(), t.shares) in trades)]


def window_start(today: date, months: int) -> date:
    """First day of the calendar month `months - 1` months before today's (monthly_activity's window)."""
    return (pd.Period(today, freq="M") - (months - 1)).start_time.date()


def summarize(txs: list[InsiderTx], months: int, today: date) -> InsiderSummary:
    """Buy vs sell counts / shares / values over the last `months` calendar months incl. the current one
    (open-market only); same window as monthly_activity so totals match the chart."""
    start = window_start(today, months)
    s = InsiderSummary(months=months, start=start)
    for t in txs:
        if t.date is None or t.date < start or t.direction == 0:
            continue
        sh, val = t.shares or 0.0, t.value or 0.0
        if t.direction > 0:
            s.buy_count, s.buy_shares, s.buy_value = s.buy_count + 1, s.buy_shares + sh, s.buy_value + val
        else:
            s.sell_count, s.sell_shares, s.sell_value = s.sell_count + 1, s.sell_shares + sh, s.sell_value + val
    return s


def monthly_activity(txs: list[InsiderTx], today: date, months: int = MONTHS_CHART) -> pd.DataFrame:
    """One row per calendar month (oldest -> newest, current month last): buy/sell/net shares and values."""
    periods = pd.period_range(end=pd.Period(today, freq="M"), periods=months, freq="M")
    df = pd.DataFrame(0.0, index=periods, columns=["buy_shares", "sell_shares", "buy_value", "sell_value"])
    for t in txs:
        if t.date is None or t.direction == 0:
            continue
        p = pd.Period(t.date, freq="M")
        if p not in df.index:
            continue
        side = "buy" if t.direction > 0 else "sell"
        df.loc[p, f"{side}_shares"] += t.shares or 0.0
        df.loc[p, f"{side}_value"] += t.value or 0.0
    df["net_shares"] = df["buy_shares"] - df["sell_shares"]
    df["net_value"] = df["buy_value"] - df["sell_value"]
    df.index = [p.strftime("%b '%y") for p in periods]
    return df


def build_ownership(raw: OwnershipRaw | None, *, symbol: str, currency: str | None,
                    now: datetime | None = None) -> OwnershipData:
    """Normalize the raw bundle. Never raises on empty / partial data."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    major_ccy, factor = quote_major(currency)
    us = is_us_listing(symbol, currency)
    if raw is None:
        return OwnershipData(split=None, holder_currency=major_ccy, notes=["No ownership data."])
    notes = list(raw.errors)
    txs = insider_transactions(raw.insider_tx)
    reliable = (currency or "").upper() == "USD"
    inst = holders(raw.institutional, factor)
    if not us:
        if len(inst) < 5 or sum(h.pct_held or 0.0 for h in inst) < 0.01:
            notes.append("Institutional holder lists come from US 13F filings and are sparse for non-US listings.")
        if txs:
            notes.append("Insider data for non-US listings is incomplete; values are approximate "
                         "(Yahoo's currency for them is unclear).")
    if txs and txs[0].date is not None and (today - txs[0].date).days > STALE_DAYS:
        notes.append(f"Latest insider filing is from {txs[0].date:%Y}: the insider list is stale.")
    return OwnershipData(
        split=ownership_split(raw.major), institutional=inst, mutualfund=holders(raw.mutualfund, factor),
        transactions=txs, summary_6m=summarize(txs, 6, today), summary_12m=summarize(txs, 12, today),
        monthly=monthly_activity(txs, today), holder_currency=major_ccy,
        value_currency="USD" if reliable else None, value_reliable=reliable, notes=notes)
