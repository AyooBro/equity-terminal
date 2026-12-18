"""Section 4.10: latest headlines with an approximate keyword-based sentiment tag."""
from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

from core.data_events import get_news_raw
from core.models import CompanyProfile
from core.news import NewsItem, age_label, parse_news, subject_terms, tally
from ui import theme
from ui.widgets import badge, esc, fmt_time, html_block, section_header, skeleton

TOP_N = 12

_CSS = f"""
.news-tally {{ font-family: {theme.FONT_MONO}; font-size: 0.85rem; color: {theme.TEXT}; margin: 2px 0 6px; }}
.news-bar {{ display: flex; height: 6px; border-radius: 3px; overflow: hidden; background: {theme.PANEL_2};
  border: 1px solid {theme.BORDER}; margin-bottom: 10px; max-width: 520px; }}
.news-list {{ background: {theme.PANEL}; border: 1px solid {theme.BORDER}; border-radius: 6px; padding: 2px 14px; }}
.nrow {{ display: grid; grid-template-columns: 104px minmax(0, 1fr); gap: 10px; align-items: start;
  padding: 8px 0; border-top: 1px solid {theme.GRID}; }}
.nrow:first-child {{ border-top: none; }}
.nrow .badge {{ margin-top: 2px; }}
.n-title a {{ color: {theme.TEXT}; text-decoration: none; font-size: 0.9rem; line-height: 1.3; }}
.n-title a:hover {{ color: {theme.AMBER}; text-decoration: underline; }}
.n-meta {{ color: {theme.MUTED}; font-size: 0.74rem; margin-top: 2px; }}
.n-meta .n-age {{ font-family: {theme.FONT_MONO}; cursor: help; }}
"""

_VERDICT = {"positive": ("Positive", "better"), "negative": ("Negative", "worse"), "neutral": ("Neutral", None)}


def _tag(item: NewsItem) -> str:
    text, verdict = _VERDICT.get(item.sentiment, ("Neutral", None))
    words = ", ".join(item.keywords) if item.keywords else "no lexicon words"
    return badge(text, verdict, title=f"Keyword score {item.score:+d} (headline ×2, summary ×1; a scoring "
                                      f"headline sets the tag). Matched: {words}")


def _row(item: NewsItem, tz: str | None, now: datetime) -> str:
    title = esc(item.title)
    hover = f' title="{esc(item.summary)}"' if item.summary else ""
    head = (f'<a href="{esc(item.url)}" target="_blank" rel="noopener noreferrer"{hover}>{title}</a>'
            if item.url else f"<span{hover}>{title}</span>")
    video = '<span class="chip" style="margin-left:6px">Video</span>' if item.is_video else ""
    age = (f'<span class="n-age" title="{esc(fmt_time(item.published, tz))}">{esc(age_label(item.published, now))}'
           "</span>")
    meta = " · ".join(x for x in (esc(item.publisher or "Unknown publisher"), age) if x)
    return (f'<div class="nrow"><div>{_tag(item)}</div><div><div class="n-title">{head}{video}</div>'
            f'<div class="n-meta">{meta}</div></div></div>')


def _rows(items: list[NewsItem], tz: str | None, now: datetime) -> str:
    return '<div class="news-list">' + "".join(_row(i, tz, now) for i in items) + "</div>"


def _tally_html(counts: dict[str, int], about: str, others: int) -> str:
    total = counts["total"] or 1
    other = f"; {others} market / peer headlines not counted" if others else ""
    line = (f'<span style="color:{theme.GREEN}">{theme.UP_ARROW} {counts["positive"]} positive</span> · '
            f'<span style="color:{theme.RED}">{theme.DOWN_ARROW} {counts["negative"]} negative</span> · '
            f'<span style="color:{theme.MUTED}">{counts["neutral"]} neutral</span>'
            f' <span class="muted">— keyword-based, approximate ({counts["total"]} headlines {esc(about)}'
            f"{other})</span>")
    segs = "".join(
        f'<div style="width:{counts[k] / total * 100:.1f}%;background:{c}" title="{counts[k]} {k}"></div>'
        for k, c in (("positive", theme.GREEN), ("neutral", theme.GRAY), ("negative", theme.RED)) if counts[k])
    return f'<div class="news-tally">{line}</div><div class="news-bar">{segs}</div>'


def render(profile: CompanyProfile) -> None:
    """Sentiment tally, newest headlines, older ones in an expander, and the disclaimer."""
    section_header("news", "News")
    html_block(f"<style>{_CSS}</style>")
    holder = st.empty()
    holder.markdown(skeleton(220), unsafe_allow_html=True)
    with st.spinner(f"Loading news for {profile.symbol}…"):
        res = get_news_raw(profile.symbol)
        subject = subject_terms(profile.symbol, profile.name) if profile.quote_type == "EQUITY" else None
        items = parse_news(res.value, subject, (profile.symbol,)) if res.ok else []
    holder.empty()
    if not res.ok:
        html_block(f'<div class="card muted">News unavailable for {esc(profile.symbol)} ({esc(res.error)}).</div>')
        return
    if not items:
        html_block(f'<div class="card muted">Yahoo Finance has no recent headlines for {esc(profile.symbol)}.</div>')
        return
    now = datetime.now(timezone.utc)
    tz = profile.exchange_tz
    about = [i for i in items if i.relevant]
    other = [i for i in items if not i.relevant]
    if not about:   # nothing names the company: show the feed as-is rather than an empty list
        about, other = items, []
    label = f"about {profile.name or profile.symbol}" if other else "from the feed"
    html_block(_tally_html(tally(about), label, len(other)))
    html_block(_rows(about[:TOP_N], tz, now))
    if about[TOP_N:]:
        with st.expander("More headlines"):
            html_block(_rows(about[TOP_N:], tz, now))
    if other:
        with st.expander("Market and peer headlines that tag this ticker"):
            html_block('<div class="faint">Not counted in the tally: the headline does not name '
                       f"{esc(profile.name or profile.symbol)} and the story also tags other tickers.</div>")
            html_block(_rows(other, tz, now))
    span = [i.published for i in items if i.published is not None]
    since = f" Newest {age_label(max(span), now)}, oldest {age_label(min(span), now)}." if span else ""
    html_block('<div class="faint" style="margin-top:6px">Sentiment tags are keyword-based and approximate: '
               "a short finance word list (e.g. beats, upgrade, raises guidance / misses, downgrade, probe) "
               "scored ×2 in the headline and ×1 in the summary (a scoring headline sets the tag), with simple "
               "negation. They ignore context and are not investment signals; hover a tag for the matched "
               "words. Times are relative; hover "
               f"for exchange-local time.{esc(since)} Source: Yahoo Finance.</div>")
