"""Pure normalization of raw yfinance payloads into core.models objects (fully testable)."""
from __future__ import annotations

import difflib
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
NON_COMPANY_TYPES = {"CRYPTOCURRENCY", "CURRENCY", "FUTURE"}   # no statements, DCF, earnings or analysts
NO_STATEMENT_TYPES = FUND_TYPES | NON_COMPANY_TYPES             # -> CompanyProfile.is_fund
QUOTE_TYPE_LABELS = {"EQUITY": "Equity", "ETF": "ETF", "MUTUALFUND": "Mutual fund", "INDEX": "Index",
                     "CRYPTOCURRENCY": "Cryptocurrency", "CURRENCY": "Currency", "FUTURE": "Futures contract"}
FINANCIAL_INDUSTRY_PREFIXES = ("Banks", "Insurance")   # DCF not meaningful
OHLCV = ["open", "high", "low", "close", "volume"]

_CLASS_SHARE = re.compile(r"^([A-Z]{1,5})\.([ABC])$")   # BRK.B -> BRK-B (not BP.L / 7203.T)
_VALID_SYMBOL = re.compile(r"[\^A-Z0-9][A-Z0-9.\-=^&]{0,19}")   # use fullmatch ("$" would accept a newline)


def normalize_symbol(raw: str | None) -> str:
    """Upper-case, strip, and convert US class-share dots (BRK.B -> BRK-B)."""
    s = (raw or "").strip().upper().replace(" ", "")
    m = _CLASS_SHARE.match(s)
    return f"{m.group(1)}-{m.group(2)}" if m else s


def clean_symbol(raw: str | None) -> str:
    """`normalize_symbol`, but "" unless the result is ticker-shaped. Use it for anything a visitor or a link
    supplies (?t=, ?c=, typed tickers): it bounds the length and lets no markup or line break through."""
    s = normalize_symbol(raw)
    return s if _VALID_SYMBOL.fullmatch(s) else ""


def looks_like_symbol(raw: str | None) -> bool:
    """Heuristic: could this text be a ticker (vs a company name)?"""
    s = (raw or "").strip().upper()
    return bool(s) and " " not in s and bool(_VALID_SYMBOL.fullmatch(s))


def quote_type_label(quote_type: str | None) -> str:
    """Readable name for a Yahoo quoteType ('CRYPTOCURRENCY' -> 'Cryptocurrency'); unknown types title-cased."""
    qt = (quote_type or "").strip().upper()
    return QUOTE_TYPE_LABELS.get(qt) or (qt.title() if qt else "Security")


def no_statements_reason(quote_type: str | None) -> str:
    """Why statement-based analysis does not apply to this quote type (a clause to follow a colon)."""
    qt = (quote_type or "").strip().upper()
    if qt in NON_COMPANY_TYPES:
        return f"a {quote_type_label(qt).lower()} is not a company and files no financial statements"
    if qt == "INDEX":
        return "an index is a basket of stocks, not a company, and files no statements of its own"
    return "a fund owns other securities and files no income statement or balance sheet of its own"


NO_COMPANY_DATA_KINDS = "funds, indices, cryptocurrencies, currencies and futures"   # UI wording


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
        is_fund=quote_type in NO_STATEMENT_TYPES,
        is_financial=bool(industry and industry.startswith(FINANCIAL_INDUSTRY_PREFIXES)),
        is_recent_ipo=bool(first_trade and (now - first_trade).days < RECENT_IPO_DAYS),
        fetched_at=now,
        basic_only=info.get("_infoSource") == "chart",
        market_cap_estimated=bool(info.get("_marketCapEstimated")),
    )
    header_fields = ["exchange", "price", "change", "low_52w", "high_52w", "description"]
    header_fields += ["net_assets"] if p.is_fund else ["market_cap", "sector", "industry"]
    if p.quote_type == "INDEX" or p.quote_type in NON_COMPANY_TYPES:   # no AUM; often no description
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


_WORDS = re.compile(r"[a-z0-9]+")
_TICKER_ONLY = re.compile(r"[\d.=^]|-[a-z]{1,3}$", re.IGNORECASE)   # 7203, BP.L, GC=F, ^GSPC, BRK-B, BTC-USD
FUZZY_NAME_CUTOFF = 0.8   # difflib ratio for a typo'd name word ("microsft" vs "microsoft" = 0.94)


def is_relevant_match(m: SearchMatch, query: str) -> bool:
    """Does a search hit plausibly answer `query`, rather than being Yahoo fuzzy-search noise?

    The exact symbol, or the same root with an exchange suffix (7203 -> 7203.T), always counts. A
    ticker-shaped query (digit, '.', '=', '^' or a short '-X' suffix) needs exactly that. Otherwise a
    symbol prefix ('goog' -> GOOGL) counts, or every query word must match a name word: as a prefix,
    as a substring of the joined name ('cocacola'), or as a close typo ('microsft').
    """
    target = normalize_symbol(query)
    sym = m.symbol.upper()
    if not target:
        return False
    if sym == target or sym.split(".")[0] == target:
        return True
    if looks_like_symbol(query) and _TICKER_ONLY.search(query.strip()):
        return False
    if sym.startswith(target):
        return True
    words = _WORDS.findall(m.name.lower())
    joined = "".join(words)
    qwords = _WORDS.findall(query.lower())
    return bool(qwords) and all(
        any(w.startswith(q) for w in words) or q in joined
        or bool(difflib.get_close_matches(q, words, n=1, cutoff=FUZZY_NAME_CUTOFF))
        for q in qwords)


def best_match_index(matches: list[SearchMatch], query: str) -> int | None:
    """Index to preselect in the match dropdown.

    The exact-symbol hit ('aapl' -> AAPL, 'brk.b' -> BRK-B); else 0 (Yahoo's ranking, which knows
    'google' -> Alphabet) when any hit is relevant to the query; None when every hit is fuzzy noise
    (e.g. 'ZZZQXJ' -> ZZZAX test fund), so the caller tries the typed symbol or shows 'no match'.
    """
    target = normalize_symbol(query)
    for i, m in enumerate(matches):
        if m.symbol.upper() == target:
            return i
    return 0 if any(is_relevant_match(m, query) for m in matches) else None
