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


def chart_info(symbol: str, meta: dict[str, Any] | None, closes: pd.Series | None = None,
               shares: float | None = None) -> dict[str, Any]:
    """Map chart `history_metadata` (+ recent daily closes, + latest share count) to Ticker.info keys.

    {} when unusable. With `shares`, marketCap = shares × price and `_marketCapEstimated` is set.
    """
    meta = meta or {}
    price = meta.get("regularMarketPrice")
    if price is None:
        return {}
    prev = None
    if closes is not None:
        c = pd.to_numeric(closes, errors="coerce").dropna()
        if len(c) >= 2:
            prev = float(c.iloc[-2])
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
        out["marketCap"] = float(shares) * float(price)
        out["_marketCapEstimated"] = True
    return {k: v for k, v in out.items() if v is not None}


def merge_info(info: dict[str, Any] | None, fallback: dict[str, Any]) -> dict[str, Any]:
    """Fallback values, overridden by any non-empty value the real info did return."""
    merged = dict(fallback)
    merged.update({k: v for k, v in (info or {}).items() if v not in (None, "", [], {})})
    return merged
