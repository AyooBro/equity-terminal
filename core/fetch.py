"""Resilient call wrapper for yfinance: retries with backoff and a hard timeout.

yfinance is unofficial and flaky; every network call in core/data.py goes through
`call_with_retry`, which never raises. It returns a FetchResult carrying either the
value or an error string the UI can show as a small note.
"""
from __future__ import annotations

import logging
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
        try:
            value = _POOL.submit(fn, *args, **kwargs).result(timeout=timeout_s)
            if is_empty is not None and is_empty(value):
                last_err = "empty response"
            else:
                return FetchResult(value=value)
        except FutureTimeout:
            last_err = f"timed out after {timeout_s:g}s"
        except Exception as exc:  # noqa: BLE001 - yfinance raises many types
            last_err = f"{type(exc).__name__}: {str(exc)[:160]}"
        log.warning("fetch %s failed (attempt %d): %s",
                    getattr(fn, "__name__", "call"), attempt + 1, last_err)
        if attempt < retries - 1:
            time.sleep(backoff_s * (2 ** attempt))
    return FetchResult(value=None, error=last_err)
