"""News normalization, relevance and the per-item sentiment tag (pure, no UI).

Input is `core.data_events.get_news_raw(...).value`: a list of `{'id', 'content': {...}}` dicts as
yfinance returns them (unsorted; a pinned, older item often comes first). `parse_news` turns them
into `NewsItem`s, newest first, deduplicated by id and by normalized title.

Sentiment: keyword lexicon + negation, see core/news_lexicon.py (`classify`, `score_text`, re-exported).

Relevance: Yahoo's feed for a ticker mixes in market wraps and peer stories that merely tag it.
`parse_news(raw, subject_terms(symbol, name))` marks an item relevant when the company name or
ticker appears in the headline, or when the item is tagged with this company's tickers only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

from core.news_lexicon import classify, score_text

__all__ = ["NewsItem", "age_label", "classify", "is_relevant", "parse_item", "parse_news", "parse_time",
           "safe_url", "score_text", "subject_terms", "tally"]

_NAME_SUFFIXES = frozenset({"inc", "corp", "corporation", "co", "company", "plc", "p.l.c", "ltd", "limited",
                            "holdings", "group", "sa", "ag", "nv", "se", "the", "&"})
_GENERIC_FIRST = frozenset({"bank", "first", "american", "general", "united", "international", "national",
                            "global", "new", "china", "royal", "british", "taiwan", "japan"})


@dataclass
class NewsItem:
    """One normalized headline. `published` is UTC; `url` is http/https or None."""

    id: str
    title: str
    publisher: str | None = None
    published: datetime | None = None
    url: str | None = None
    summary: str | None = None
    is_video: bool = False
    sentiment: str = "neutral"          # positive / negative / neutral
    score: int = 0
    keywords: list[str] = field(default_factory=list)   # e.g. ["beats", "not upgrade"]
    tickers: list[str] = field(default_factory=list)    # Yahoo stockTickers tags
    relevant: bool = True                               # about this company (see subject_terms)


def subject_terms(symbol: str, name: str | None) -> tuple[str, ...]:
    """Words that mark a headline as about this company: the name's distinctive first word(s)
    ('Apple', 'Toyota', 'Bank of America' -> 'Bank of') and the alphabetic ticker base ('AAPL', 'BP')."""
    terms: list[str] = []
    words = [w for w in re.split(r"[\s,]+", name or "") if w and w.lower().rstrip(".") not in _NAME_SUFFIXES]
    if words:
        lead = " ".join(words[:2]) if words[0].lower() in _GENERIC_FIRST and len(words) > 1 else words[0]
        if len(lead) >= 2:
            terms.append(lead)
    base = (symbol or "").split(".")[0].lstrip("^").upper()
    if len(base) >= 2 and base.replace("-", "").isalpha() and base not in terms:
        terms.append(base)
    return tuple(terms)


def is_relevant(item: NewsItem, terms: tuple[str, ...], own: set[str]) -> bool:
    """Name/ticker in the headline (tickers case-sensitive), or tagged with this company's tickers only."""
    for t in terms:
        flags = 0 if t.isupper() else re.I
        if re.search(rf"(?<![\w.]){re.escape(t)}(?![\w])", item.title, flags):
            return True
    tags = {t.upper() for t in item.tickers}
    return bool(tags) and tags <= own


def safe_url(value: object) -> str | None:
    """Return the URL only if it is an absolute http(s) link."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        p = urlparse(value.strip())
    except ValueError:
        return None
    return value.strip() if p.scheme in ("http", "https") and p.netloc else None


def parse_time(value: object) -> datetime | None:
    """ISO 'YYYY-MM-DDTHH:MM:SSZ' (or with offset) -> aware UTC datetime; None if unparseable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _url_of(content: dict) -> str | None:
    for key in ("clickThroughUrl", "canonicalUrl"):
        node = content.get(key)
        url = safe_url(node.get("url")) if isinstance(node, dict) else None
        if url:
            return url
    return None


def _norm_title(title: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", title.lower()).split())


def parse_item(raw: object) -> NewsItem | None:
    """One raw yfinance news dict -> NewsItem; None when it has no usable title."""
    if not isinstance(raw, dict):
        return None
    content = raw.get("content") if isinstance(raw.get("content"), dict) else {}
    title = content.get("title") or raw.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    title = " ".join(title.split())
    summary = content.get("summary") or content.get("description") or None
    summary = " ".join(summary.split()) if isinstance(summary, str) and summary.strip() else None
    provider = content.get("provider") if isinstance(content.get("provider"), dict) else {}
    publisher = provider.get("displayName") if isinstance(provider.get("displayName"), str) else None
    label, score, keywords = classify(title, summary)
    fin = content.get("finance") if isinstance(content.get("finance"), dict) else {}
    tags = fin.get("stockTickers") if isinstance(fin.get("stockTickers"), list) else []
    tickers = list(dict.fromkeys(t["symbol"] for t in tags if isinstance(t, dict) and isinstance(t.get("symbol"), str)))
    return NewsItem(
        id=str(raw.get("id") or content.get("id") or _norm_title(title)), title=title,
        publisher=publisher or None,
        published=parse_time(content.get("pubDate")) or parse_time(content.get("displayTime")),
        url=_url_of(content), summary=summary,
        is_video=str(content.get("contentType") or "").upper() == "VIDEO",
        sentiment=label, score=score, keywords=keywords, tickers=tickers)


def parse_news(raw: list | None, subject: tuple[str, ...] | None = None,
               symbols: tuple[str, ...] = ()) -> list[NewsItem]:
    """Normalize, dedupe (id, then normalized title) and sort newest first (undated last).
    With `subject` terms, set `relevant` per item (see `is_relevant`); `symbols` = own tickers."""
    items: list[NewsItem] = []
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    parsed = [parse_item(r) for r in (raw or []) if r is not None]
    floor = datetime.min.replace(tzinfo=timezone.utc)
    parsed = sorted((p for p in parsed if p is not None), key=lambda n: n.published or floor, reverse=True)
    for item in parsed:   # sorted first so the newest copy of a duplicate survives
        nt = _norm_title(item.title)
        if item.id in seen_ids or nt in seen_titles:
            continue
        seen_ids.add(item.id)
        seen_titles.add(nt)
        items.append(item)
    if subject:
        own = {s.upper() for s in symbols} | {t.upper() for t in subject if t.isupper()}
        for item in items:
            item.relevant = is_relevant(item, subject, own)
    return items


def tally(items: list[NewsItem]) -> dict[str, int]:
    """Counts per sentiment label plus 'total'."""
    out = {"positive": 0, "negative": 0, "neutral": 0}
    for it in items:
        out[it.sentiment if it.sentiment in out else "neutral"] += 1
    out["total"] = len(items)
    return out


def age_label(published: datetime | None, now: datetime | None = None) -> str:
    """Relative age: 'just now', '12 min ago', '3 h ago', '2 d ago', else the date (UTC)."""
    if published is None:
        return "N/A"
    now = now or datetime.now(timezone.utc)
    secs = (now - published).total_seconds()
    if secs < 60:
        return "just now"
    if secs < 3600:
        return f"{int(secs // 60)} min ago"
    if secs < 86400:
        return f"{int(secs // 3600)} h ago"
    if secs < 7 * 86400:
        return f"{int(secs // 86400)} d ago"
    return published.strftime("%Y-%m-%d")
