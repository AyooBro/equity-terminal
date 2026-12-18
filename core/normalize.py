"""Pure normalization of raw yfinance payloads into core.models objects (fully testable)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Iterable

import numpy as np
import pandas as pd

from core.fmt import is_missing
from core.models import CompanyProfile, SearchMatch

RECENT_IPO_DAYS = 365
DESCRIPTION_MAX_CHARS = 240
SEARCH_TYPES = ("EQUITY", "ETF", "INDEX", "MUTUALFUND")
FUND_TYPES = {"ETF", "MUTUALFUND", "INDEX"}
FINANCIAL_INDUSTRY_PREFIXES = ("Banks", "Insurance")   # DCF not meaningful
OHLCV = ["open", "high", "low", "close", "volume"]

_CLASS_SHARE = re.compile(r"^([A-Z]{1,5})\.([ABC])$")   # BRK.B -> BRK-B (not BP.L / 7203.T)
_VALID_SYMBOL = re.compile(r"^[\^A-Z0-9][A-Z0-9.\-=^]{0,19}$")


def normalize_symbol(raw: str | None) -> str:
    """Upper-case, strip, and convert US class-share dots (BRK.B -> BRK-B)."""
    s = (raw or "").strip().upper().replace(" ", "")
    m = _CLASS_SHARE.match(s)
    return f"{m.group(1)}-{m.group(2)}" if m else s


def looks_like_symbol(raw: str | None) -> bool:
    """Heuristic: could this text be a ticker (vs a company name)?"""
    s = (raw or "").strip().upper()
    return bool(s) and " " not in s and bool(_VALID_SYMBOL.match(s))


def _num(value: Any) -> float | None:
    """Coerce to float or None (handles None, NaN, strings, 'Infinity')."""
    return None if is_missing(value) else float(value)


def _first_num(info: dict[str, Any], *keys: str) -> float | None:
    """First key whose value is a real number (0.0 counts; None/NaN do not)."""
    for key in keys:
        v = _num(info.get(key))
        if v is not None:
            return v
    return None


def _str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _epoch_to_dt(value: Any, millis: bool = False) -> datetime | None:
    v = _num(value)
    if v is None:
        return None
    try:
        return datetime.fromtimestamp(v / 1000 if millis else v, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def short_description(summary: str | None, max_chars: int = DESCRIPTION_MAX_CHARS) -> str | None:
    """First sentence of a business summary, trimmed to max_chars on a word boundary."""
    text = _str(summary)
    if not text:
        return None
    text = re.sub(r"\s+", " ", text)
    m = re.search(r"(?<!\b[A-Z])(?<!Inc)(?<!Co)(?<!Corp)(?<!Ltd)\.\s", text)
    first = text[: m.start() + 1] if m else text
    if len(first) > max_chars:
        first = first[:max_chars].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return first


def is_info_valid(info: dict[str, Any] | None) -> bool:
    """yfinance returns {'trailingPegRatio': None} (or quoteType 'NONE') for unknown symbols."""
    if not info:
        return False
    qt = str(info.get("quoteType") or "").upper()
    has_price = _num(info.get("regularMarketPrice")) is not None or _num(info.get("currentPrice")) is not None
    return qt not in ("", "NONE") and has_price


def profile_from_info(symbol: str, info: dict[str, Any] | None, now: datetime | None = None) -> CompanyProfile | None:
    """Build a CompanyProfile from Ticker.info; None when the symbol is not found."""
    if not is_info_valid(info):
        return None
    assert info is not None
    now = now or datetime.now(timezone.utc)
    quote_type = str(info.get("quoteType")).upper()
    price = _first_num(info, "regularMarketPrice", "currentPrice")
    prev = _first_num(info, "regularMarketPreviousClose", "previousClose")
    change = price - prev if price is not None and prev not in (None, 0) else None
    change_pct = change / prev if change is not None and prev else None
    industry = _str(info.get("industry"))
    first_trade = _epoch_to_dt(info.get("firstTradeDateMilliseconds"), millis=True)

    p = CompanyProfile(
        symbol=str(info.get("symbol") or symbol).upper(),
        name=_str(info.get("longName")) or _str(info.get("shortName")) or symbol.upper(),
        quote_type=quote_type,
        exchange=_str(info.get("fullExchangeName")) or _str(info.get("exchange")),
        sector=_str(info.get("sector")),
        industry=industry,
        country=_str(info.get("country")),
        website=_str(info.get("website")),
        description=short_description(info.get("longBusinessSummary")),
        currency=_str(info.get("currency")),
        financial_currency=_str(info.get("financialCurrency")),
        price=price,
        prev_close=prev,
        change=change,
        change_pct=change_pct,
        day_low=_first_num(info, "regularMarketDayLow", "dayLow"),
        day_high=_first_num(info, "regularMarketDayHigh", "dayHigh"),
        low_52w=_num(info.get("fiftyTwoWeekLow")),
        high_52w=_num(info.get("fiftyTwoWeekHigh")),
        market_cap=_num(info.get("marketCap")),
        net_assets=_first_num(info, "totalAssets", "netAssets"),
        volume=_first_num(info, "regularMarketVolume", "volume"),
        avg_volume=_first_num(info, "averageVolume", "averageDailyVolume3Month"),
        first_trade=first_trade,
        quote_time=_epoch_to_dt(info.get("regularMarketTime")),
        exchange_tz=_str(info.get("exchangeTimezoneName")),
        is_fund=quote_type in FUND_TYPES,
        is_financial=bool(industry and industry.startswith(FINANCIAL_INDUSTRY_PREFIXES)),
        is_recent_ipo=bool(first_trade and (now - first_trade).days < RECENT_IPO_DAYS),
        fetched_at=now,
    )
    header_fields = ["exchange", "price", "change", "low_52w", "high_52w", "description"]
    header_fields += ["net_assets"] if p.is_fund else ["market_cap", "sector", "industry"]
    if p.quote_type == "INDEX":
        header_fields = [f for f in header_fields if f not in ("net_assets", "description")]
    p.missing = [f for f in header_fields if getattr(p, f) is None]
    return p


def range_position(price: float | None, low: float | None, high: float | None) -> float | None:
    """Where price sits in [low, high] as a 0..1 fraction (clamped); None if undefined."""
    if price is None or low is None or high is None or high <= low:
        return None
    return float(min(1.0, max(0.0, (price - low) / (high - low))))


def normalize_history(raw: pd.DataFrame | None) -> pd.DataFrame:
    """Ticker.history output -> lower-case OHLCV, sorted, de-duplicated, NaN closes dropped."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=OHLCV, index=pd.DatetimeIndex([], name="date"))
    df = raw.copy()
    if isinstance(df.columns, pd.MultiIndex):       # yf.download shape
        df.columns = df.columns.get_level_values(0)
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    for col in OHLCV:
        if col not in df.columns:
            df[col] = np.nan
    df = df[OHLCV].apply(pd.to_numeric, errors="coerce")
    df.index = pd.DatetimeIndex(df.index)
    df.index.name = "date"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df[df["close"].notna()]
    # Fill missing O/H/L from close so candlesticks never break.
    for col in ("open", "high", "low"):
        df[col] = df[col].fillna(df["close"])
    df["volume"] = df["volume"].fillna(0)
    return df


def last_and_change(close: pd.Series) -> tuple[float | None, float | None, float | None, pd.Timestamp | None]:
    """(last, abs change, pct change as fraction, timestamp of last) from a close series."""
    s = pd.to_numeric(close, errors="coerce").dropna()
    if s.empty:
        return None, None, None, None
    last = float(s.iloc[-1])
    if len(s) < 2 or float(s.iloc[-2]) == 0:
        return last, None, None, s.index[-1]
    prev = float(s.iloc[-2])
    return last, last - prev, last / prev - 1, s.index[-1]


def normalize_search(quotes: Iterable[dict[str, Any]] | None,
                     types: Iterable[str] = SEARCH_TYPES, limit: int = 10) -> list[SearchMatch]:
    """yf.Search().quotes -> de-duplicated SearchMatch list, Yahoo score order kept."""
    allowed = {t.upper() for t in types}
    out: list[SearchMatch] = []
    seen: set[str] = set()
    for q in quotes or []:
        if not isinstance(q, dict):
            continue
        sym = _str(q.get("symbol"))
        qt = str(q.get("quoteType") or "").upper()
        if not sym or qt not in allowed or q.get("isYahooFinance") is False or sym in seen:
            continue
        seen.add(sym)
        name = _str(q.get("longname")) or _str(q.get("shortname")) or sym
        out.append(SearchMatch(symbol=sym, name=name,
                               exchange=_str(q.get("exchDisp")) or _str(q.get("exchange")) or "",
                               quote_type=qt, sector=_str(q.get("sector"))))
        if len(out) >= limit:
            break
    return out


def best_match_index(matches: list[SearchMatch], query: str) -> int:
    """Index of the exact-symbol match if any (so typing 'aapl' picks AAPL), else 0."""
    target = normalize_symbol(query)
    for i, m in enumerate(matches):
        if m.symbol.upper() == target:
            return i
    return 0
