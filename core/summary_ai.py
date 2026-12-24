"""Claude-mode summary: send the compact metrics JSON to the Anthropic API (optional; needs a key).

The key comes from the ANTHROPIC_API_KEY env var or Streamlit secrets and is never hardcoded or
cached. The answer is cached per (symbol, day) for 24 h (spec: one call per ticker per day); the metrics
JSON is passed unhashed, so price ticks during the day do not trigger new, billed calls, and the JSON
actually sent is returned with the answer. Transient API failures
raise inside the cached function (so they are not cached) and come back as FetchResult(error=...);
deterministic outcomes (refusal, empty reply) are cached as errors so reruns do not re-bill.
`anthropic` is imported lazily: the app runs without the package.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import streamlit as st

from core.fetch import FetchResult

MODEL = "claude-opus-5-5"
MAX_TOKENS = 16000                   # thinking counts against this; the prompt asks for ~400 words
TIMEOUT_S = 120.0
CACHE_TTL_S = 86400
_BETAS = ["server-side-fallback-2026-07-01"]

SYSTEM_PROMPT = """You are an equity research analyst writing a short summary for an investor dashboard.
You receive one JSON object of metrics computed by the dashboard for a single security. Rules:
- Use ONLY the numbers and facts in the JSON. Do not invent facts, events, products, guidance, dates or \
numbers, and do not rely on outside knowledge of the company beyond its name and the description given.
- If a field is missing or null, say it is not available rather than guessing; "gaps" lists data the \
dashboard could not load.
- State numbers with units: percentages with %, multiples with x, prices with the currency code given.
- Percent-like fields are fractions (0.123 = 12.3%). Multiples are plain numbers (x). "peer" is the peer \
median; "vs" compares the company with it ("better"/"worse"; for valuation multiples "better" = cheaper).
- Keep facts and interpretation separate.
Format (markdown, about 250-400 words, concise):
### Facts
Bullet points of the key numbers (business, growth, profitability, balance sheet, valuation vs peers and \
DCF, technicals, events).
### Interpretation
A short paragraph on what the numbers suggest together.
### Bull case
2-3 bullets grounded in the numbers.
### Bear case
2-3 bullets grounded in the numbers.
### Key risks
2-4 bullets.
End with one line in italics: *Not financial advice: generated from the dashboard's numbers only.*
For a fund or index, skip company fundamentals and focus on price trend, risk and news."""


@dataclass(frozen=True)
class ClaudeAnswer:
    """Claude's markdown plus the exact metrics JSON it was given (the first call of the day)."""

    text: str
    sent_json: str


class _ClaudeError(Exception):
    """Transient / configuration failure: raised inside the cached call so it is not cached."""


ENV_FILE = Path(__file__).resolve().parent.parent / ".env"   # optional, git-ignored (see .env.example)


def _dotenv_value(name: str, path: Path | None = None) -> str | None:
    """Value of `name` in a simple KEY=VALUE .env file (quotes stripped, # comments ignored); None if absent."""
    try:
        lines = (path or ENV_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        k, sep, v = line.strip().partition("=")
        if sep and not k.startswith("#") and k.strip().removeprefix("export ").strip() == name:
            v = v.strip().strip('"').strip("'").strip()
            return v or None
    return None


def api_key() -> str | None:
    """ANTHROPIC_API_KEY from the environment, else a .env file, else Streamlit secrets; None if none is set."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip() or _dotenv_value("ANTHROPIC_API_KEY")
    if key:
        return key
    try:
        val = st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:  # noqa: BLE001 - no secrets.toml (or unreadable) must not crash the app
        return None
    return str(val).strip() if val else None


def _request(key: str, metrics_json: str) -> tuple[str | None, str | None]:
    """One Messages API call -> (markdown, None) or (None, deterministic error). Raises _ClaudeError."""
    try:
        import anthropic
    except ImportError as exc:
        raise _ClaudeError("the anthropic package is not installed") from exc
    try:
        client = anthropic.Anthropic(api_key=key, timeout=TIMEOUT_S, max_retries=1)
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, betas=_BETAS, fallbacks="default",
            output_config={"effort": "medium"}, system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": "Metrics JSON:\n" + metrics_json}])
    except anthropic.AuthenticationError as exc:
        raise _ClaudeError("invalid API key") from exc
    except anthropic.RateLimitError as exc:
        raise _ClaudeError("rate limited, try again later") from exc
    except anthropic.APIStatusError as exc:
        raise _ClaudeError(f"API error {exc.status_code}") from exc
    except anthropic.APIConnectionError as exc:
        raise _ClaudeError("could not reach the Anthropic API") from exc
    if getattr(resp, "stop_reason", None) == "refusal":
        return None, "Claude declined to summarize this request"
    text = "".join(getattr(b, "text", "") or "" for b in (resp.content or []) if getattr(b, "type", None) == "text")
    if not text.strip():
        return None, "Claude returned an empty answer"
    if getattr(resp, "stop_reason", None) == "max_tokens":
        text += "\n\n*(Cut off at the output limit.)*"
    return text.strip(), None


@st.cache_data(ttl=CACHE_TTL_S, show_spinner=False, max_entries=200)
def _cached(symbol: str, day_iso: str, _metrics_json: str) -> tuple[str | None, str | None, str]:  # noqa: ARG001
    """Cache key = (symbol, day): the leading underscore keeps the metrics JSON out of the hash.
    The API key is read inside, so it never enters the cache key either."""
    key = api_key()
    if not key:
        raise _ClaudeError("ANTHROPIC_API_KEY is not set")
    text, err = _request(key, _metrics_json)
    return text, err, _metrics_json


def claude_summary(symbol: str, day_iso: str, metrics_json: str) -> FetchResult[ClaudeAnswer]:
    """Claude's markdown (+ the JSON it saw) for symbol/day, or FetchResult(error=short reason). Never raises."""
    if api_key() is None:
        return FetchResult(None, "ANTHROPIC_API_KEY is not set")
    try:
        text, err, sent = _cached(symbol, day_iso, metrics_json)
    except _ClaudeError as exc:
        return FetchResult(None, str(exc))
    except Exception as exc:  # noqa: BLE001 - anything else is reported, never raised
        return FetchResult(None, f"{type(exc).__name__}: {str(exc)[:120]}")
    return FetchResult(ClaudeAnswer(text, sent), None) if text else FetchResult(None, err or "no answer")
