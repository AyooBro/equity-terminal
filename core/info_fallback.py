"""Fallback for Ticker.info when Yahoo's quoteSummary answers empty (common from cloud-host IPs).

The chart endpoint (prices) keeps working there and its metadata carries the basics: name, type,
exchange, currency, price, day range, 52-week range, volume and first trade date. `chart_info`
maps that metadata into Ticker.info-shaped keys so `profile_from_info` can build a header from it.
Fields only quoteSummary has (sector, industry, description, market cap, ratios inputs) stay missing
and the UI shows N/A for them, as for any missing field.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from core.ratio_context import quote_major

FALLBACK_SOURCE_KEY = "_infoSource"   # marks a merged dict so callers/logs can tell
FALLBACK_SOURCE = "chart"


def _epoch(value: Any, millis: bool = False) -> int | None:
    """Timestamp/datetime/number → epoch seconds (or ms)."""
    if value is None:
        return None
    try:
        ts = pd.Timestamp(value) if not isinstance(value, (int, float)) else pd.Timestamp(value, unit="s", tz="UTC")
    except (ValueError, TypeError):
        return None
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    secs = ts.timestamp()
    return int(secs * 1000) if millis else int(secs)


def _previous_close(closes: pd.Series | None, meta: dict[str, Any]) -> float | None:
    """Last close dated before the quote's own trading day (exchange time). Today's bar may or may not be in
    `closes` yet, so "second to last" would sometimes skip a day; it is used only for undated closes."""
    if closes is None:
        return None
    c = pd.to_numeric(closes, errors="coerce").dropna()
    when = _epoch(meta.get("regularMarketTime"))
    if isinstance(c.index, pd.DatetimeIndex) and when is not None:
        day = pd.Timestamp(when, unit="s", tz="UTC")
        try:
            day = day.tz_convert(c.index.tz or meta.get("exchangeTimezoneName") or "UTC")
        except (KeyError, ValueError):    # unknown zone name
            pass
        dates = c.index.tz_localize(None) if c.index.tz is not None else c.index
        c = c[dates.normalize() < day.tz_localize(None).normalize()]
        return float(c.iloc[-1]) if len(c) else None
    return float(c.iloc[-2]) if len(c) >= 2 else None


def chart_info(symbol: str, meta: dict[str, Any] | None, closes: pd.Series | None = None,
               shares: float | None = None) -> dict[str, Any]:
    """Map chart `history_metadata` (+ recent daily closes, + latest share count) to Ticker.info keys.

    {} when unusable. With `shares`, marketCap = shares × price in the major unit (GBP, not GBp)
    and `_marketCapEstimated` is set.
    """
    meta = meta or {}
    price = meta.get("regularMarketPrice")
    if price is None:
        return {}
    prev = _previous_close(closes, meta)
    out: dict[str, Any] = {
        "symbol": meta.get("symbol") or symbol,
        "quoteType": meta.get("instrumentType"),
        "longName": meta.get("longName"),
        "shortName": meta.get("shortName"),
        "currency": meta.get("currency"),
        "exchange": meta.get("exchangeName"),
        "fullExchangeName": meta.get("fullExchangeName"),
        "exchangeTimezoneName": meta.get("exchangeTimezoneName"),
        "regularMarketPrice": price,
        "regularMarketPreviousClose": prev,
        "regularMarketDayHigh": meta.get("regularMarketDayHigh"),
        "regularMarketDayLow": meta.get("regularMarketDayLow"),
        "regularMarketVolume": meta.get("regularMarketVolume"),
        "fiftyTwoWeekHigh": meta.get("fiftyTwoWeekHigh"),
        "fiftyTwoWeekLow": meta.get("fiftyTwoWeekLow"),
        "regularMarketTime": _epoch(meta.get("regularMarketTime")),
        "firstTradeDateMilliseconds": _epoch(meta.get("firstTradeDate"), millis=True),
        FALLBACK_SOURCE_KEY: FALLBACK_SOURCE,
    }
    if shares is not None and shares > 0 and price:
        out["sharesOutstanding"] = float(shares)
        out["marketCap"] = float(shares) * float(price) * quote_major(meta.get("currency"))[1]
        out["_marketCapEstimated"] = True
    return {k: v for k, v in out.items() if v is not None}


def merge_info(info: dict[str, Any] | None, fallback: dict[str, Any]) -> dict[str, Any]:
    """Fallback values, overridden by any non-empty value the real info did return."""
    merged = dict(fallback)
    merged.update({k: v for k, v in (info or {}).items() if v not in (None, "", [], {})})
    return merged
