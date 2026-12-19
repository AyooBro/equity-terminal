"""Keyword lexicon and scorer behind the news sentiment tag (pure; used by core/news.py).

Sentiment is deliberately simple and APPROXIMATE: a short finance lexicon (below) matched with
word-boundary regexes. Each hit scores +1 / -1, times 2 in the headline and 1 in the summary.
The headline decides the label when it has lexicon hits (hits that cancel = neutral); the summary only
labels headlines with no hits, so "Flags Growing Risks" stays negative if the summary says "rises".
A negator ("not", "no", "fails to", "without", ...) within the 3 words before a term, in the same
clause (sentence/clause punctuation ". ! ? ; :" ends the window; "No. 1" is not a negator), changes it:
a negated positive counts as negative ("fails to beat"), a negated negative counts as 0
("no layoffs" is not good news, just absence of bad news). Sarcasm, context and magnitude are ignored.

NEUTRAL_TERMS are phrases that contain a lexicon word but carry no tone ("risk committee",
"risk/reward", "remains bullish" = a restated stance): they score 0 and, being longer, swallow the
overlapping hit (the longest match at a position wins).
"""
from __future__ import annotations

import re

HEADLINE_WEIGHT = 2
SUMMARY_WEIGHT = 1
NEGATION_WINDOW = 3     # words before a term that can negate it

_GUIDE = r"(?:its |full-year |annual |fy |quarterly |\w+ )?(?:guidance|outlook|forecasts?)"
_TARGET = r"(?:[\w'.&-]+ ){0,3}?(?:price )?targets?"     # "cuts Microsoft stock target", up to 3 words between
_TARGET_NOUN = r"(?:price )?targets?"
_UP_VERB = r"raises|raised|lifts|lifted|boosts|boosted|hikes|hiked"
_UP_PASSIVE = r"raised|lifted|boosted|hiked|increased"
_DOWN_VERB = r"cuts?|lowers?|lowered|slashe[sd]|slash|trims?|trimmed"
_DOWN_PASSIVE = r"cut|lowered|slashed|trimmed|reduced"
_RESULTS = r"earnings|profits?|revenues?|sales|results|margins?"
_STANCE = r"bullish|bearish|overweight|underweight|outperform|underperform|buy|sell|neutral|positive|negative"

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
    "earnings boost": rf"(?:{_UP_VERB}|lifts?|boosts?|drives?|drove) (?:\w+ )?(?:{_RESULTS})",
    "growth driver": rf"(?:growth|{_RESULTS}) drivers?",
    "selloff overdone": (r"sell-?offs? (?:went|goes|has gone|have gone|is|was|looks|seems|may be) (?:too far|overdone)"
                         r"|sell-?offs? (?:is |was |looks |seems )?overdone|overdone sell-?offs?"),
    "buy call": (r"^buy(?![,/]| or | and )|buy ratings?|rated (?:a )?buy|strong buy"
                 r"|(?:calls?|called|names?|named) (?:\w+ ){0,2}an? buy|top (?:[\w-]+ ){0,2}picks?"),
    "upside": r"\d+(?:\.\d+)?% upside|(?:big|significant|substantial|more|further|huge|massive) upside",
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
    "limited upside": r"(?:limited|little) upside|\d+(?:\.\d+)?% downside",
}
# Phrases containing a lexicon word that carry no tone: they score 0 and swallow the overlapping hit.
NEUTRAL_TERMS: dict[str, str] = {
    "risk (noun phrase)": (r"risk ?(?:committee|management|managers?|officers?|reports?|profiles?|appetite|tolerance"
                           r"|assessments?|controls?|-adjusted|adjusted)"
                           r"|chief risk|risk ?[/-] ?rewards?|risks? (?:and|&|vs\.?|versus) (?:rewards?|returns?"
                           r"|opportunit(?:y|ies))|(?:rewards?|returns?|opportunit(?:y|ies)) (?:and|&|vs\.?|versus) risks?"),
    "restated stance": (rf"(?:remains?|remained|stays?|stayed|still|kept|keeps?|maintains?|maintained|reiterates?"
                        rf"|reiterated)(?: its| an?| the)? (?:\w+ )?(?:{_STANCE})(?: ratings?)?"),
    "capital gains": r"capital gains(?: tax(?:es)?)?",
}
NEGATORS = frozenset({"not", "no", "never", "without", "nor", "fails", "failed", "fail", "unlikely",
                      "didn't", "doesn't", "isn't", "wasn't", "won't", "can't", "cannot", "avoids", "avoided"})

_RULES: list[tuple[re.Pattern[str], str, int]] = (
    [(re.compile(rf"\b(?:{p})\b"), k, +1) for k, p in POSITIVE_TERMS.items()]
    + [(re.compile(rf"\b(?:{p})\b"), k, -1) for k, p in NEGATIVE_TERMS.items()]
    + [(re.compile(rf"\b(?:{p})\b"), k, 0) for k, p in NEUTRAL_TERMS.items()])
_WORD = re.compile(r"[a-z']+")
_CLAUSE_BREAK = re.compile(r"[.!?;:](?:\s|$)")
_RANK_NO = re.compile(r"\bno\.\s*\d")     # "No. 1 chipmaker" is a rank, not a negation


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
        if sign == 0:       # neutral phrase: consumes the overlapping term, scores nothing
            continue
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
