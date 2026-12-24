"""Background warm-up of one ticker's cached data, so the tear-sheet sections find cache hits.

st.cache_data (Streamlit 1.68) is safe to call from plain worker threads: no ScriptRunContext is needed
and no warning is logged, and its per-key compute lock makes a section that asks for an in-flight key
wait for the worker instead of fetching again. Rules: workers only call the cached data functions
(never st.* elements, never add_script_run_ctx), the public functions never raise, and a symbol/phase
is submitted at most once per `RECENT_S` so widget reruns don't resubmit.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from core.data import BENCHMARK, ensure_shared_session, get_history, get_info, get_macro, get_profile
from core.data_events import get_analyst_raw, get_earnings_raw, get_news_raw, get_ownership_raw
from core.data_fin import get_close_series, get_dividends, get_financials, get_fx_series, get_peers
from core.fundamentals import PEER_LIMIT, load_fundamentals, subject_cap_usd
from core.models import CompanyProfile
from core.normalize import clean_symbol
from core.ratio_context import quote_major

log = logging.getLogger(__name__)

RECENT_S = 60.0          # a symbol/phase submitted within the last minute is not resubmitted
_MAX_KEYS = 256          # bound the de-dup table
_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix="prefetch")
MAX_PENDING = 80         # queued + running jobs, app-wide; beyond it warm-ups are skipped (pages still load)
_slots = threading.BoundedSemaphore(MAX_PENDING)
_started: dict[tuple[str, str], float] = {}
_lock = threading.Lock()

Job = tuple[Callable[..., Any], tuple[Any, ...]]


def _once(key: tuple[str, str], now: float | None = None) -> bool:
    """True the first time `key` is seen within RECENT_S seconds (thread-safe)."""
    now = time.monotonic() if now is None else now
    with _lock:
        if now - _started.get(key, float("-inf")) < RECENT_S:
            return False
        if len(_started) >= _MAX_KEYS:
            for k in [k for k, t in _started.items() if now - t >= RECENT_S] or list(_started)[: _MAX_KEYS // 2]:
                _started.pop(k, None)
        _started[key] = now
        return True


def _run(fn: Callable[..., Any], *args: Any) -> None:
    try:
        fn(*args)
    except Exception:  # noqa: BLE001 - background warm-up must never surface errors
        log.debug("prefetch %s failed", getattr(fn, "__name__", fn), exc_info=True)
    finally:
        _slots.release()


def _submit(jobs: list[Job]) -> None:
    for fn, args in jobs:
        if not _slots.acquire(blocking=False):
            log.info("prefetch queue full: skipping the rest")
            return
        try:
            _POOL.submit(_run, fn, *args)
        except Exception:
            _slots.release()
            raise


def _profile_then_fundamentals(symbol: str) -> None:
    """Resolve the profile in the background and chain phase B as soon as it is known."""
    res = get_profile(symbol)
    if res.ok and res.value is not None:
        start_profile(res.value)


def _peers(profile: CompanyProfile) -> None:
    info = get_info(profile.symbol).value or {}
    get_peers(profile.symbol, profile.name, info.get("industryKey"), info.get("sectorKey"),
              subject_cap_usd(profile, None), limit=PEER_LIMIT)


def symbol_jobs(symbol: str) -> list[Job]:
    """Phase A (symbol known): profile (+ chained phase B), price history, S&P 500, news, macro bar."""
    return [(_profile_then_fundamentals, (symbol,)), (get_history, (symbol, "max", "1d")),
            (get_history, (BENCHMARK, "max", "1d")), (get_news_raw, (symbol,)), (get_macro, ())]


def profile_jobs(profile: CompanyProfile) -> list[Job]:
    """Phase B (profile known): statements, closes, dividends, FX, events, peers. Funds: none."""
    if profile.is_fund:
        return []
    if profile.basic_only and not profile.financial_currency:   # load_fundamentals shows no statements then
        return [(get_close_series, (profile.symbol,)), (get_earnings_raw, (profile.symbol,)),
                (get_ownership_raw, (profile.symbol,)), (get_analyst_raw, (profile.symbol,))]
    sym, fin_ccy = profile.symbol, profile.financial_currency or profile.currency
    major, _ = quote_major(profile.currency)
    jobs: list[Job] = [(get_financials, (sym, fin_ccy)), (get_close_series, (sym,)), (get_dividends, (sym,)),
                       (get_fx_series, (major or "", fin_ccy or "")), (get_earnings_raw, (sym,)),
                       (get_ownership_raw, (sym,)), (get_analyst_raw, (sym,))]
    # get_peers' cache key uses subject_cap_usd(profile, ctx); without ctx it differs only for non-USD quotes
    # with USD statements (e.g. BP.L), which load_fundamentals below warms with the exact key.
    if major == "USD" or (profile.financial_currency or "").upper() != "USD":
        jobs.append((_peers, (profile,)))
    jobs.append((load_fundamentals, (profile,)))
    return jobs


def start_symbol(symbol: str | None) -> None:
    """Warm everything that needs only the ticker symbol. Never raises."""
    try:
        sym = clean_symbol(symbol)
        if sym and _once((sym, "symbol")):
            ensure_shared_session()
            _submit(symbol_jobs(sym))
    except Exception:  # noqa: BLE001
        log.debug("prefetch start_symbol failed", exc_info=True)


def start_profile(profile: CompanyProfile | None) -> None:
    """Warm the fundamentals chain and event bundles once the profile is known. Never raises."""
    try:
        if profile is None or profile.is_fund or not _once((profile.symbol, "profile")):
            return
        ensure_shared_session()
        _submit(profile_jobs(profile))
    except Exception:  # noqa: BLE001
        log.debug("prefetch start_profile failed", exc_info=True)
