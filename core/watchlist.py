"""Sidebar watchlist: JSON persistence, list edits and yf.download parsing (pure; no Streamlit, no network).

Entries are small dicts {"symbol", "name", "currency"} so rows render without an info call.
Every list function returns a NEW list; callers persist with `save()`.

Quotes use UNADJUSTED daily closes (yf.download auto_adjust=False, the "Close" column; splits are still
applied by Yahoo): last price, day change and sparkline all come from that one series, so on an
ex-dividend day the change matches the quote header (Yahoo's previous close is unadjusted).
`QuoteCache` + `plan_quotes` / `update_cache` let the sidebar reuse the last batch for any subset of
symbols (removing a row is instant) and download only symbols it has not fetched yet.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd

from core.fmt import is_missing
from core.normalize import looks_like_symbol, normalize_symbol

log = logging.getLogger(__name__)

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "watchlist.json"
MAX_ITEMS = 25
SPARK_POINTS = 23            # ~1 month of daily closes kept for the sparkline

Entry = dict[str, Any]


# ---------------------------------------------------------------- entries
def _clean_entry(raw: Any) -> Entry | None:
    """Validate one stored entry; None if it is not a dict with a ticker-shaped symbol."""
    if not isinstance(raw, dict):
        return None
    sym = normalize_symbol(raw.get("symbol")) if isinstance(raw.get("symbol"), str) else ""
    if not looks_like_symbol(sym):     # also rejects hand-edited junk (labels are rendered as markdown)
        return None
    name = raw.get("name")
    ccy = raw.get("currency")
    return {"symbol": sym,
            "name": name.strip() if isinstance(name, str) and name.strip() else sym,
            "currency": ccy if isinstance(ccy, str) and ccy else None}


def _dedupe(entries: Iterable[Entry]) -> list[Entry]:
    """Keep the first occurrence of each symbol, order preserved."""
    seen: set[str] = set()
    out: list[Entry] = []
    for e in entries:
        if e["symbol"] not in seen:
            seen.add(e["symbol"])
            out.append(e)
    return out


def parse(raw: Any) -> list[Entry]:
    """Decoded JSON (a list, or {"items": [...]}) -> clean, de-duplicated entries (max MAX_ITEMS)."""
    if isinstance(raw, dict):            # tolerate {"items": [...]}
        raw = raw.get("items")
    if not isinstance(raw, list):
        return []
    cleaned = [e for e in (_clean_entry(r) for r in raw) if e is not None]
    return _dedupe(cleaned)[:MAX_ITEMS]


def loads(text: str) -> list[Entry]:
    """JSON text -> entries; corrupt text -> []."""
    try:
        return parse(json.loads(text))
    except ValueError:
        return []


def parse_strict(text: str | None) -> list[Entry] | None:
    """JSON text -> entries, None when it is missing, corrupt or not a list (`loads` calls those empty)."""
    try:
        raw = json.loads(text or "")
    except ValueError:
        return None
    items = raw.get("items") if isinstance(raw, dict) else raw
    return parse(items) if isinstance(items, list) else None


def dumps(entries: list[Entry]) -> str:
    """Entries -> the stored JSON text."""
    return json.dumps(entries, indent=2, ensure_ascii=False)


def load(path: Path | str | None = None) -> list[Entry]:
    """Read the watchlist file (default DEFAULT_PATH). Missing / corrupt / wrong-shape file -> []; never raises."""
    path = Path(path) if path else DEFAULT_PATH
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        log.warning("watchlist file unreadable (%s): %s", path, exc)
        return []
    return parse(raw)


def load_strict(path: Path | str | None = None) -> list[Entry] | None:
    """Like `load`, but None when the file exists and cannot be read, so an edit never overwrites it."""
    try:
        return parse_strict((Path(path) if path else DEFAULT_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        log.warning("watchlist file unreadable: %s", exc)
        return None


def save(entries: list[Entry], path: Path | str | None = None) -> bool:
    """Atomically write the list (default DEFAULT_PATH; tmp file + os.replace; creates the folder). False on failure."""
    p = Path(path) if path else DEFAULT_PATH
    tmp = p.with_name(p.name + ".tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(dumps(entries), encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError as exc:
        log.warning("watchlist save failed (%s): %s", p, exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def contains(entries: list[Entry], symbol: str | None) -> bool:
    """True if the (normalized) symbol is in the list."""
    sym = normalize_symbol(symbol)
    return bool(sym) and any(e["symbol"] == sym for e in entries)


def add(entries: list[Entry], symbol: str | None, name: str | None = None,
        currency: str | None = None) -> list[Entry]:
    """New list with the symbol appended (no-op if present, blank, or the list is full)."""
    entry = _clean_entry({"symbol": symbol or "", "name": name, "currency": currency})
    if entry is None or contains(entries, entry["symbol"]) or len(entries) >= MAX_ITEMS:
        return list(entries)
    return [*entries, entry]


def remove(entries: list[Entry], symbol: str | None) -> list[Entry]:
    """New list without the (normalized) symbol."""
    sym = normalize_symbol(symbol)
    return [e for e in entries if e["symbol"] != sym]


# ---------------------------------------------------------------- quotes
@dataclass
class WatchQuote:
    """Latest daily close, day change (fraction) and ~1 month of closes for one symbol."""

    symbol: str
    last: float | None
    change_pct: float | None              # last close vs previous close; None with < 2 closes
    closes: list[float] = field(default_factory=list)
    as_of: datetime | None = None


def _level_with(columns: pd.MultiIndex, name: str) -> int | None:
    """Index of the MultiIndex level that contains `name` (case-insensitive)."""
    for lvl in range(columns.nlevels):
        if name.lower() in {str(v).lower() for v in columns.get_level_values(lvl)}:
            return lvl
    return None


def _close_frame(df: pd.DataFrame, symbols: list[str]) -> dict[str, pd.Series]:
    """Map upper-cased symbol -> raw close series for any yf.download column layout."""
    out: dict[str, pd.Series] = {}
    cols = df.columns
    if isinstance(cols, pd.MultiIndex) and cols.nlevels >= 2:
        f_lvl = _level_with(cols, "close")
        if f_lvl is None:
            return out
        t_lvl = 1 if f_lvl == 0 else 0
        for col in cols:
            if str(col[f_lvl]).lower() == "close":
                out[str(col[t_lvl]).upper()] = df[col]
        return out
    # Flat columns: single-ticker download (Open/High/Low/Close/Volume).
    close_col = next((c for c in cols if str(c).lower() == "close"), None)
    if close_col is not None and len(symbols) == 1:
        out[symbols[0].upper()] = df[close_col]
    return out


def _as_of(ts: Any) -> datetime | None:
    try:
        return pd.Timestamp(ts).to_pydatetime()
    except (TypeError, ValueError):
        return None


def parse_download(df: pd.DataFrame | None, symbols: Iterable[str]) -> dict[str, WatchQuote]:
    """yf.download(..., group_by="ticker") frame -> {symbol: WatchQuote}.

    Handles (Ticker, Price) and (Price, Ticker) MultiIndex orders and the flat single-ticker
    shape. Symbols whose closes are all NaN (unknown / delisted) are simply omitted.
    """
    syms = [s for s in dict.fromkeys(symbols) if s]
    if df is None or df.empty or not syms:
        return {}
    closes = _close_frame(df, syms)
    out: dict[str, WatchQuote] = {}
    for sym in syms:
        raw = closes.get(sym.upper())
        if raw is None:
            continue
        s = pd.to_numeric(raw, errors="coerce").dropna()
        s = s[[not is_missing(v) for v in s]]
        if s.empty:
            continue
        s = s[~s.index.duplicated(keep="last")].sort_index()
        last = float(s.iloc[-1])
        prev = float(s.iloc[-2]) if len(s) >= 2 else None
        pct = last / prev - 1 if prev else None
        out[sym] = WatchQuote(symbol=sym, last=last, change_pct=pct,
                              closes=[float(v) for v in s.iloc[-SPARK_POINTS:]], as_of=_as_of(s.index[-1]))
    return out


def lagging(quotes: dict[str, WatchQuote]) -> dict[str, date]:
    """{symbol: last bar date} for rows whose last daily bar is older than the newest row's (a market that
    has not printed today's bar yet, e.g. Tokyo's latest session missing from Yahoo, or a local holiday)."""
    days = {s: q.as_of.date() for s, q in quotes.items() if q.as_of is not None}
    if not days:
        return {}
    newest = max(days.values())
    return {s: d for s, d in days.items() if d < newest}


# ---------------------------------------------------------------- session reuse of fetched quotes
@dataclass(frozen=True)
class QuoteCache:
    """Quotes from earlier downloads in this session. `symbols` = every symbol requested (incl. ones Yahoo
    had no data for), `fetched_at` = epoch seconds of the OLDEST download still in the cache."""

    fetched_at: float
    symbols: frozenset[str]
    quotes: dict[str, WatchQuote]


def plan_quotes(cache: QuoteCache | None, symbols: Sequence[str], now: float,
                ttl: float) -> tuple[dict[str, WatchQuote], tuple[str, ...]]:
    """(quotes reusable from the cache, symbols still to download). A missing or expired cache → download all."""
    syms = tuple(dict.fromkeys(s for s in symbols if s))
    if cache is None or now - cache.fetched_at >= ttl:
        return {}, syms
    have = {s: cache.quotes[s] for s in syms if s in cache.quotes}
    return have, tuple(s for s in syms if s not in cache.symbols)


def update_cache(cache: QuoteCache | None, requested: Sequence[str], fetched: dict[str, WatchQuote],
                 now: float, ttl: float) -> QuoteCache:
    """Cache after a successful download of `requested`: merged into a fresh cache, replaced if expired."""
    if cache is None or now - cache.fetched_at >= ttl:
        return QuoteCache(now, frozenset(requested), dict(fetched))
    return QuoteCache(cache.fetched_at, cache.symbols | frozenset(requested), {**cache.quotes, **fetched})
