"""News normalization and a small keyword-based headline sentiment tagger (pure, no UI).

Input is `core.data_events.get_news_raw(...).value`: a list of `{'id', 'content': {...}}` dicts as
yfinance returns them (unsorted; a pinned, older item often comes first). `parse_news` turns them
into `NewsItem`s, newest first, deduplicated by id and by normalized title.

Sentiment is deliberately simple and APPROXIMATE: a short finance lexicon (below) matched with
word-boundary regexes. Each hit scores +1 / -1, times 2 in the headline and 1 in the summary.
The headline decides the label when it has lexicon hits (hits that cancel = neutral); the summary only
labels headlines with no hits, so "Flags Growing Risks" stays negative if the summary says "rises".
A negator ("not", "no", "fails to", "without", ...) within the 3 words before a term, in the same
clause (sentence/clause punctuation ". ! ? ; :" ends the window; "No. 1" is not a negator), changes it:
a negated positive counts as negative ("fails to beat"), a negated negative counts as 0
("no layoffs" is not good news, just absence of bad news). Sarcasm, context and magnitude are ignored.

Relevance: Yahoo's feed for a ticker mixes in market wraps and peer stories that merely tag it.
`parse_news(raw, subject_terms(symbol, name))` marks an item relevant when the company name or
ticker appears in the headline, or when the item is tagged with this company's tickers only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

HEADLINE_WEIGHT = 2
SUMMARY_WEIGHT = 1
NEGATION_WINDOW = 3     # words before a term that can negate it

_GUIDE = r"(?:its |full-year |annual |fy |quarterly |\w+ )?(?:guidance|outlook|forecasts?)"
_TARGET = r"(?:its |\w+ )?(?:price )?targets?"
_TARGET_NOUN = r"(?:price )?targets?"
_UP_VERB = r"raises|raised|lifts|lifted|boosts|boosted|hikes|hiked"
_UP_PASSIVE = r"raised|lifted|boosted|hiked|increased"
_DOWN_VERB = r"cuts?|lowers?|lowered|slashe[sd]|slash|trims?|trimmed"
_DOWN_PASSIVE = r"cut|lowered|slashed|trimmed|reduced"

# label shown in hover -> regex (lower-case text, matched with \b...\b)
POSITIVE_TERMS: dict[str, str] = {
    "beats": r"beats?|beating",
    "tops": r"tops|topped",
    "surges": r"surge[sd]?|surging",
    "soars": r"soar(?:s|ed|ing)?",
    "jumps": r"jump(?:s|ed|ing)?",
    "rallies": r"rall(?:y|ies|ied)",
    "climbs": r"climb(?:s|ed|ing)?",
    "rebounds": r"rebound(?:s|ed)?",
    "rises": r"rises|rose|rising",
    "gains": r"gains?|gained|gaining",
    "record high": r"record highs?|all-time highs?|52-week highs?",
    "record results": r"record (?:profits?|revenues?|sales|earnings|quarter)",
    "upgrade": r"upgrade[sd]?",
    "raises guidance": rf"(?:{_UP_VERB}) {_GUIDE}|{_GUIDE} (?:{_UP_PASSIVE})",
    "raises target": rf"(?:{_UP_VERB}) {_TARGET}|{_TARGET_NOUN} (?:{_UP_PASSIVE})",
    "dividend hike": r"(?:raises|hikes|increases|boosts) (?:its |quarterly )?dividend",
    "outperform": r"outperform(?:s|ed|ing)?",
    "buyback": r"buybacks?|share repurchases?",
    "strong demand": r"strong(?:er)? demand",
    "profit rises": r"(?:profits?|earnings|revenues?|sales) (?:rises?|rose|grows?|grew|jumps?|climbs?|surges?)",
    "bullish": r"bullish",
    "overweight": r"overweight",
    "undervalued": r"undervalued",
    "tailwinds": r"tailwinds?",
}
NEGATIVE_TERMS: dict[str, str] = {
    "misses": r"miss(?:es|ed)?",
    "plunges": r"plunge[sd]?|plunging",
    "tumbles": r"tumble[sd]?|tumbling",
    "slumps": r"slump(?:s|ed|ing)?",
    "plummets": r"plummet(?:s|ed|ing)?",
    "drops": r"drop(?:s|ped|ping)?",
    "falls": r"falls?|fell|falling",
    "sinks": r"sinks?|sank|sinking",
    "slides": r"slides?|slid|sliding",
    "declines": r"declines?|declined|declining",
    "slips": r"slips?|slipped|slipping",
    "dips": r"dips?|dipped|dipping",
    "losses": r"losses",
    "52-week low": r"52-week lows?|record lows?",
    "downgrade": r"downgrade[sd]?",
    "cuts guidance": rf"(?:{_DOWN_VERB}) {_GUIDE}|{_GUIDE} (?:{_DOWN_PASSIVE})",
    "cuts target": rf"(?:{_DOWN_VERB}) {_TARGET}|{_TARGET_NOUN} (?:{_DOWN_PASSIVE})",
    "lawsuit": r"lawsuits?|sues|sued",
    "probe": r"probes?",
    "investigation": r"investigations?",
    "recall": r"recalls?|recalled",
    "layoffs": r"layoffs?|job cuts",
    "warning": r"warns?|warned|warning",
    "bankruptcy": r"bankrupt(?:cy)?",
    "fraud": r"fraud",
    "weak demand": r"weak(?:er|ening)? demand",
    "underperform": r"underperform(?:s|ed|ing)?",
    "sell-off": r"sell-?offs?",
    "bearish": r"bearish",
    "risks": r"risks?(?!-free| free)",
    "underweight": r"underweight",
    "detracts": r"detract(?:s|ed|ing|or|ors)?",
    "expensive": r"expensive",
    "overvalued": r"overvalued",
    "headwinds": r"headwinds?",
    "concerns": r"concerns?",
}
NEGATORS = frozenset({"not", "no", "never", "without", "nor", "fails", "failed", "fail", "unlikely",
                      "didn't", "doesn't", "isn't", "wasn't", "won't", "can't", "cannot", "avoids", "avoided"})

_RULES: list[tuple[re.Pattern[str], str, int]] = (
    [(re.compile(rf"\b(?:{p})\b"), k, +1) for k, p in POSITIVE_TERMS.items()]
    + [(re.compile(rf"\b(?:{p})\b"), k, -1) for k, p in NEGATIVE_TERMS.items()])
_WORD = re.compile(r"[a-z']+")
_CLAUSE_BREAK = re.compile(r"[.!?;:](?:\s|$)")
_RANK_NO = re.compile(r"\bno\.\s*\d")     # "No. 1 chipmaker" is a rank, not a negation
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


def score_text(text: str | None) -> tuple[int, list[str]]:
    """Unweighted lexicon score of one text and the matched terms (negated ones prefixed 'not ')."""
    if not text:
        return 0, []
    low = text.lower().replace("\u2019", "'")
    hits: list[tuple[int, int, str, int]] = []
    for rx, key, sign in _RULES:
        hits.extend((m.start(), m.end(), key, sign) for m in rx.finditer(low))
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))    # earliest first, longest wins on overlap
    score, words, last_end = 0, [], -1
    for start, end, key, sign in hits:
        if start < last_end:
            continue
        last_end = end
        clause = _CLAUSE_BREAK.split(_RANK_NO.sub(" rank", low[:start]))[-1]
        before = _WORD.findall(clause)[-NEGATION_WINDOW:]
        if any(w in NEGATORS for w in before):
            words.append(f"not {key}")
            score += -1 if sign > 0 else 0
        else:
            words.append(key)
            score += sign
    return score, words


def classify(title: str | None, summary: str | None) -> tuple[str, int, list[str]]:
    """(label, weighted score, keywords). Score = headline x2 + summary x1; the label follows the
    headline's sign when it has lexicon hits (0 = mixed -> neutral), else the summary's."""
    s_title, k_title = score_text(title)
    s_sum, k_sum = score_text(summary)
    score = HEADLINE_WEIGHT * s_title + SUMMARY_WEIGHT * s_sum
    keywords = list(dict.fromkeys(k_title + k_sum))
    decider = s_title if k_title else s_sum     # a mixed headline (hits that cancel) stays neutral
    label = "positive" if decider > 0 else "negative" if decider < 0 else "neutral"
    return label, score, keywords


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
