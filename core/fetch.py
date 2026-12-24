"""Resilient call wrapper for yfinance: retries with backoff and a hard timeout.

yfinance is unofficial and flaky; every network call in core/data.py goes through
`call_with_retry`, which never raises. It returns a FetchResult carrying either the
value or an error string the UI can show as a small note.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Any, Callable, Generic, TypeVar

log = logging.getLogger(__name__)
T = TypeVar("T")

DEFAULT_RETRIES = 3
DEFAULT_BACKOFF_S = 0.6       # 0.6s, 1.2s, 2.4s ...
DEFAULT_TIMEOUT_S = 20.0

# One shared pool so a hung call cannot block the Streamlit script thread. Sized for the prefetch
# (~13 jobs) + macro (5) + parallel statements (8) + peer infos (~9): queue time counts toward the timeout.
_POOL = ThreadPoolExecutor(max_workers=32, thread_name_prefix="yf")


@dataclass
class FetchResult(Generic[T]):
    """Outcome of a guarded call: `value` on success, `error` (short text) on failure."""

    value: T | None
    error: str | None = None

    @property
    def ok(self) -> bool:
        """True when the call succeeded without any error (a partial result has an error)."""
        return self.error is None


def call_with_retry(
    fn: Callable[..., T],
    *args: Any,
    retries: int = DEFAULT_RETRIES,
    backoff_s: float = DEFAULT_BACKOFF_S,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    is_empty: Callable[[Any], bool] | None = None,
    **kwargs: Any,
) -> FetchResult[T]:
    """Call fn(*args, **kwargs) with retries, exponential backoff and a timeout.

    `is_empty(value)` can flag a "successful" but useless response (e.g. empty
    DataFrame) so it is retried too. Never raises.
    """
    last_err = "unknown error"
    for attempt in range(max(1, retries)):
        future = None
        try:
            future = _POOL.submit(fn, *args, **kwargs)
            value = future.result(timeout=timeout_s)
            if is_empty is not None and is_empty(value):
                last_err = "empty response"
            else:
                return FetchResult(value=value)
        except FutureTimeout:
            if future is not None:
                future.cancel()          # still queued: drop it, so abandoned calls do not pile up in the pool
            last_err = f"timed out after {timeout_s:g}s"
        except Exception as exc:  # noqa: BLE001 - yfinance raises many types
            last_err = f"{type(exc).__name__}: {str(exc)[:160]}"
        log.warning("fetch %s failed (attempt %d): %s",
                    getattr(fn, "__name__", "call"), attempt + 1, last_err)
        if attempt < retries - 1:
            time.sleep(backoff_s * (2 ** attempt))
    return FetchResult(value=None, error=last_err)


class BriefCache:
    """Small thread-safe store for answers worth keeping only for minutes: yfinance hides many errors and returns
    "nothing", so an empty answer must not sit in the one-hour cache, yet must not be re-asked on every click."""

    def __init__(self, ttl_s: float = 180.0, max_entries: int = 500) -> None:
        self._ttl, self._max = ttl_s, max_entries
        self._data: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def put(self, key: Any, value: Any) -> None:
        """Store `value` for ttl_s seconds (expired, else the oldest, entries make room)."""
        now = time.monotonic()
        with self._lock:
            if len(self._data) >= self._max:
                self._data = {k: v for k, v in self._data.items() if v[0] > now}
                while len(self._data) >= self._max:
                    self._data.pop(next(iter(self._data)))
            self._data[key] = (now + self._ttl, value)

    def get(self, key: Any) -> Any | None:
        """A private copy of the stored value, None when absent or expired."""
        with self._lock:
            hit = self._data.get(key)
            if hit is None or hit[0] <= time.monotonic():
                return None
            return copy.deepcopy(hit[1])

    def clear(self) -> None:
        """Forget everything (tests)."""
        with self._lock:
            self._data.clear()
