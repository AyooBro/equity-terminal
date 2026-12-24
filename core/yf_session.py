"""Shared yfinance plumbing: the fetch exceptions, the one curl session, and two small raw Yahoo requests.

Everything here is re-exported by core.data, which the rest of the app imports from.
"""
from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import quote

log = logging.getLogger(__name__)

_YAHOO = "https://query2.finance.yahoo.com"


class DataUnavailable(Exception):
    """Transient fetch failure; raised inside cached functions so it is not cached."""


class PartialData(DataUnavailable):
    """Some parts of a bundle failed after retries: raised inside the cached function (so the
    incomplete bundle is NOT cached for an hour) carrying the partial value for the public wrapper."""

    def __init__(self, message: str, value: Any) -> None:
        super().__init__(message)
        self.value = value


# ---------------------------------------------------------------- shared HTTP session
# curl_cffi gives each thread its own curl handle; fresh handles resolving DNS at the same time stall
# 2-8 s on Windows (macro bar, prefetch, any parallel fetch). One session with a shared DNS + TLS-session
# cache removes the stall. YfData is a process-wide singleton, so installing it covers every yf.Ticker.
_SESSION: Any = None


def yf_session() -> Any:
    """The shared curl_cffi session (None if it could not be created); pass to yf.download(session=...)."""
    return _SESSION


def _shared_new_session() -> Any:
    from yfinance._http import new_session
    return _SESSION if _SESSION is not None else new_session()


def ensure_shared_session() -> None:
    """(Re)install the shared session on yfinance's YfData singleton; silent no-op on any failure.

    yf.download(session=None) swaps a fresh default session into the singleton (stalling in-flight prefetch
    threads on DNS again), so yfinance.multi's session factory is pointed at the shared session too."""
    global _SESSION
    try:
        from yfinance.data import YfData
        if _SESSION is None:
            from curl_cffi import requests as curl_requests
            from curl_cffi.curl import CurlShare
            _SESSION = curl_requests.Session(impersonate="chrome",
                                             curl_share=CurlShare(dns=True, ssl_session=True))
        data = YfData()
        if getattr(data, "_session", None) is not _SESSION:
            YfData(session=_SESSION)
        import yfinance.multi as yf_multi   # yf.download(session=None) would swap in yfinance's default session
        if getattr(yf_multi, "new_session", None) is not _shared_new_session:
            yf_multi.new_session = _shared_new_session
    except Exception:  # noqa: BLE001 - fall back to yfinance's default session
        log.debug("shared curl session not installed", exc_info=True)


ensure_shared_session()


# ---------------------------------------------------------------- raw requests yfinance has no function for
def chart_status(symbol: str) -> int:
    """HTTP status of the price feed for `symbol` (404 = Yahoo does not know it). Network errors propagate."""
    from yfinance.data import YfData
    return int(YfData().get(f"{_YAHOO}/v8/finance/chart/{quote(symbol)}",
                            params={"range": "5d", "interval": "1d"}).status_code)


def parse_statement_currency(payload: Any) -> str | None:
    """Newest `currencyCode` in a fundamentals-timeseries reply; None when it has none."""
    best: tuple[str, str] | None = None
    for block in ((payload or {}).get("timeseries") or {}).get("result") or []:
        for key, rows in block.items():
            if not str(key).startswith("annual") or not isinstance(rows, list):
                continue
            for r in rows:
                if isinstance(r, dict) and r.get("currencyCode"):
                    cand = (str(r.get("asOfDate") or ""), str(r["currencyCode"]))
                    best = cand if best is None or cand[0] >= best[0] else best
    return best[1] if best else None


def statement_currency(symbol: str) -> str | None:
    """Currency the company reports in (TSM: TWD), read from its statements feed, which keeps working when
    Yahoo withholds the profile. None if unknown; network errors propagate."""
    from yfinance.data import YfData
    now = int(time.time())
    return parse_statement_currency(YfData().get_raw_json(
        f"{_YAHOO}/ws/fundamentals-timeseries/v1/finance/timeseries/{quote(symbol)}",
        params={"symbol": symbol, "type": "annualTotalRevenue,annualTotalAssets",
                "period1": now - 3 * 365 * 86400, "period2": now}))
