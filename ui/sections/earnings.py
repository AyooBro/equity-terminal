"""Section 4.9: earnings calendar + EPS surprises, ownership split, top holders, insider activity."""
from __future__ import annotations

import streamlit as st

from core.data_events import get_earnings_raw, get_ownership_raw
from core.earnings import EarningsData, build_earnings
from core.fmt import currency_symbol, fmt_big, fmt_num, fmt_pct, fmt_price
from core.models import CompanyProfile
from core.normalize import NO_COMPANY_DATA_KINDS
from core.ownership import KIND_LABEL, Holder, InsiderSummary, InsiderTx, OwnershipData, build_ownership
from core.ratio_context import quote_major
from ui import event_charts, theme
from ui.widgets import caption, change_span, esc, html_block, kv, section_header, skeleton

_CFG = {"displayModeBar": False}
TX_ROWS = 15
_CSS = f"""<style>
table.evt td.k-buy {{ color: {theme.GREEN}; }} table.evt td.k-sell {{ color: {theme.RED}; }}
table.evt td.k-other {{ color: {theme.MUTED}; }}
table.evt td.txt {{ min-width: 120px; }}
table.evt th.txt {{ text-align: left; }}
</style>"""


def _plural(n: int, word: str) -> str:
    """'1 buy' / '3 buys'."""
    return f"{n} {word}{'' if n == 1 else 's'}"


def _note(text: str) -> None:
    html_block(f'<div class="card muted">{esc(text)}</div>')


def _faint(lines: list[str]) -> None:
    for line in dict.fromkeys(lines):   # de-duplicate, keep order
        html_block(f'<div class="faint">{esc(line)}</div>')


def _days(n: int | None) -> str:
    if n is None:
        return "N/A"
    if n == 0:
        return "today"
    if n == 1:
        return "tomorrow"
    if n == -1:
        return "yesterday"
    return f"in {n} days" if n > 0 else f"{-n} days ago"


def _next_card(ed: EarningsData, profile: CompanyProfile) -> None:
    nx, ccy = ed.next, ed.currency
    if nx is None:
        _note("No upcoming earnings date or consensus estimate from Yahoo.")
        return
    when = "N/A" if nx.date is None else nx.date.isoformat() + (f" – {nx.date_end.isoformat()}" if nx.date_end else "")
    flag = {True: "estimated", False: "confirmed"}.get(nx.is_estimate, "")
    unit = ccy or "N/A"
    rng = (f"{fmt_price(nx.eps_low, ccy)} – {fmt_price(nx.eps_high, ccy)}"
           if nx.eps_low is not None and nx.eps_high is not None else "N/A")
    sym = currency_symbol(ccy)
    cells = [
        kv("Next report", when,
           title=f"Source: Yahoo {nx.source}; exchange-local date ({profile.exchange_tz or 'tz N/A'})"),
        kv("Countdown", _days(nx.days_until), sub=flag or None,
           title="Days from today (exchange time) to the first date of the window"),
        kv("Consensus EPS", fmt_price(nx.eps_avg, ccy), title=f"Analyst average for the quarter, in {unit}"),
        kv("EPS range", rng, title="Lowest – highest analyst estimate"),
        kv("Consensus revenue", fmt_big(nx.revenue_avg, prefix=sym),
           title=f"Analyst average revenue for the quarter, in {unit}; range {fmt_big(nx.revenue_low, prefix=sym)}"
                 f" – {fmt_big(nx.revenue_high, prefix=sym)}"),
    ]
    html_block(f'<div class="vkpi">{"".join(cells)}</div>')
    major = quote_major(profile.currency)[0]
    if ccy and major and ccy.upper() != major:
        _faint([f"EPS and revenue are in {ccy} (reporting currency); the share price quotes in {profile.currency}."])


def _earnings(ed: EarningsData, profile: CompanyProfile) -> None:
    html_block('<div class="sub-h">Next earnings</div>')
    _next_card(ed, profile)
    html_block('<div class="sub-h">EPS: estimate vs actual</div>')
    if not ed.history:
        _note("No reported EPS history with estimates is available for this listing.")
        return
    n = len(ed.history)
    x_title = "Fiscal quarter end" if ed.history_source == "earnings history" else "Report date"
    st.plotly_chart(event_charts.eps_chart(ed.history, title=f"{profile.symbol} · EPS vs consensus, last {n} quarters",
                                           currency=ed.currency, x_title=x_title), width="stretch", config=_CFG)
    caption(f"{ed.summary} Surprise = (actual − estimate) ÷ |estimate|; within 0.005 of the estimate = in line.")


def _ownership_charts(od: OwnershipData, profile: CompanyProfile) -> None:
    sp = od.split
    c1, c2 = st.columns(2)
    with c1:
        if sp is None:
            _note("Ownership breakdown not available.")
        else:
            st.plotly_chart(event_charts.ownership_donut(sp, title=f"{profile.symbol} · Who owns the shares"),
                            width="stretch", config=_CFG)
            cnt = f"{sp.institutions_count:,} institutions" if sp.institutions_count else "institutions"
            rest = (f"the rest ({fmt_pct(sp.other, 1)}) = 1 − insiders − institutions." if sp.other is not None
                    else "the public / other share is N/A because a part is missing.")
            caption(f"{cnt.capitalize()} hold {fmt_pct(sp.institutions, 1)} of shares "
                    f"({fmt_pct(sp.float_held, 1)} of the float); insiders {fmt_pct(sp.insiders, 1)}; {rest}")
    with c2:
        rows = od.institutional
        if not rows:
            _note("No institutional holder list from Yahoo.")
        elif sum(h.pct_held or 0.0 for h in rows) < 0.01:
            _note(f"Yahoo's institutional holder list for {profile.symbol} covers under 1% of shares "
                  "(US 13F filings only), so it is not charted.")
        else:
            st.plotly_chart(event_charts.holders_bar(rows, title=f"Top {len(rows[:10])} institutional holders",
                                                     currency=od.holder_currency), width="stretch", config=_CFG)
            top = rows[0]
            total = sum(h.pct_held or 0.0 for h in rows[:10])
            caption(f"Top {len(rows[:10])} hold {fmt_pct(total, 1)} combined; largest is {top.name} "
                    f"({fmt_pct(top.pct_held, 2)}). Latest 13F filings; value at today's price.")


def _value(v: float | None, od: OwnershipData) -> str:
    if v is None:
        return "N/A"
    return fmt_big(v, prefix="$") if od.value_reliable else f"≈ {fmt_big(v)}"


def _shares(v: float | None) -> str:
    """Whole shares below 1,000 ('450'), compact above ('12.3K')."""
    if v is None:
        return "N/A"
    return fmt_num(v, 0) if abs(v) < 1000 else fmt_big(v, decimals=1)


def _side(count: int, word: str, cls: str, arrow: str, shares: float, value: float | None,
          od: OwnershipData) -> str:
    """'▲ 3 buys (12.3K sh, $1.2M)' in green/red; zero counts are muted, without arrow or totals."""
    label = f"{count} {word}{'' if count == 1 else 's'}"
    if not count:
        return f'<span class="muted">{label}</span>'
    return (f'<span class="{cls}">{arrow} {label}</span> '
            f"({esc(_shares(shares))} sh, {esc(_value(value, od))})")


def _keep_tx(t: InsiderTx) -> bool:
    """Table rows: drop company buybacks and unparsed 'Other' filings with no shares (noise, not insider trades)."""
    if t.kind == "buyback":
        return False
    return not (t.kind == "other" and not t.shares)


def _summary_row(s: InsiderSummary | None, od: OwnershipData) -> str:
    if s is None:
        return ""
    vt = "Total transaction value in USD" if od.value_reliable else "Approximate: currency of Yahoo's value is unclear"
    vt += f"; open-market buys/sells since {s.start or 'N/A'}"
    net = "no net change in shares" if s.net_shares == 0 else (
        f'<span style="color:{theme.signed_color(s.net_shares)}">{theme.arrow(s.net_shares)} '
        f'{esc(_shares(abs(s.net_shares)))} shares net {"bought" if s.net_shares > 0 else "sold"}</span>')
    return (f'<div class="kv" title="{esc(vt)}"><span class="kv-k">Last {s.months} months</span>'
            f'<span class="kv-v"><span class="kv-line">'
            f'{_side(s.buy_count, "buy", "up", theme.UP_ARROW, s.buy_shares, s.buy_value, od)}</span>'
            f'<span class="kv-line">'
            f'{_side(s.sell_count, "sell", "down", theme.DOWN_ARROW, s.sell_shares, s.sell_value, od)}</span></span>'
            f'<span class="faint">{net}</span></div>')


def _tx_table(rows: list[InsiderTx], od: OwnershipData) -> str:
    heads = ("Date", "Insider", "Position", "Type", "Shares",
             "Value" + (" (USD)" if od.value_reliable else " (approx.)"))
    head = "".join(f'<th class="txt">{h}</th>' if h in ("Insider", "Position") else f"<th>{h}</th>" for h in heads)
    body = []
    for t in rows:
        if t.direction > 0:
            cls, label = "k-buy", f"{theme.UP_ARROW} Buy"
        elif t.direction < 0:
            cls, label = "k-sell", f"{theme.DOWN_ARROW} Sell"
        else:
            cls, label = "k-other", KIND_LABEL.get(t.kind, "Other")
        body.append(f'<tr><td>{esc(t.date or "N/A")}</td><td class="txt">{esc(t.insider or "N/A")}</td>'
                    f'<td class="txt">{esc(t.position or "—")}</td><td class="{cls}" title="{esc(t.text)}">'
                    f'{esc(label)}</td><td>{esc(fmt_num(t.shares, 0))}</td><td>{esc(_value(t.value, od))}</td></tr>')
    return f'<div class="stmt-wrap"><table class="stmt evt"><tr>{head}</tr>{"".join(body)}</table></div>'


def _holders_table(rows: list[Holder], ccy: str | None) -> str:
    head = "".join(f"<th>{h}</th>" for h in ("Holder", "Shares", "% held", f"Value ({ccy or 'N/A'})",
                                             "Change", "Reported"))
    body = "".join(
        f'<tr><td>{esc(h.name)}</td><td>{esc(fmt_big(h.shares))}</td><td>{esc(fmt_pct(h.pct_held, 2))}</td>'
        f'<td>{esc(fmt_big(h.value))}</td><td title="Change in shares held vs the prior filing">'
        f'{change_span(None, h.pct_change)}</td><td>{esc(h.date_reported or "N/A")}</td></tr>' for h in rows)
    return f'<div class="stmt-wrap"><table class="stmt"><tr>{head}</tr>{body}</table></div>'


def _insiders(od: OwnershipData, profile: CompanyProfile) -> None:
    html_block('<div class="sub-h">Insider activity</div>')
    if not od.transactions:
        _note("No insider transactions reported for this listing.")
        return
    html_block(f'<div class="vkpi">{_summary_row(od.summary_6m, od)}{_summary_row(od.summary_12m, od)}</div>')
    _faint(["Windows are calendar months incl. the current one; the 12-month window matches the monthly chart."])
    s12 = od.summary_12m
    if s12 and (s12.buy_count or s12.sell_count):
        st.plotly_chart(event_charts.insider_monthly(od.monthly, title=f"{profile.symbol} · Insider buys vs sells "
                                                     "by month (last 12 months)"), width="stretch", config=_CFG)
        word = "bought" if s12.net_shares > 0 else "sold"
        caption(f"Insiders {word} a net {fmt_big(abs(s12.net_shares), decimals=1)} shares over 12 months "
                f"({_plural(s12.buy_count, 'buy')} vs {_plural(s12.sell_count, 'sell')}). Awards, gifts, option "
                "exercises and company buybacks are excluded.")
    else:
        _faint(["No open-market insider buys or sells in the last 12 months."])
    rows = [t for t in od.transactions if _keep_tx(t)][:TX_ROWS]
    if not rows:
        _faint(["Only company buybacks or unclassified filings are listed for this ticker; no insider trades."])
        return
    html_block(f'<div class="faint">Most recent {len(rows)} insider filings (type parsed from Yahoo\'s filing text; '
               "hover a type for the original text; company buybacks and share-less 'Other' rows hidden).</div>")
    html_block(_tx_table(rows, od))


def render(profile: CompanyProfile) -> None:
    """Next earnings card, EPS surprise chart, ownership donut + top holders, insider activity."""
    section_header("earnings", "Earnings, insiders & institutions")
    if profile.is_fund or profile.quote_type in ("INDEX", "ETF", "MUTUALFUND"):
        _note(f"Earnings, insider-trading and institutional-holder data do not apply to {NO_COMPANY_DATA_KINDS} "
              "(Yahoo has none for them).")
        return
    html_block(_CSS)
    holder = st.empty()
    holder.markdown(skeleton(360), unsafe_allow_html=True)
    with st.spinner(f"Loading earnings and ownership for {profile.symbol}…"):
        er = get_earnings_raw(profile.symbol)
        orr = get_ownership_raw(profile.symbol)
    holder.empty()
    ed = build_earnings(er.value, tz=profile.exchange_tz,
                        currency=profile.financial_currency or quote_major(profile.currency)[0])
    od = build_ownership(orr.value, symbol=profile.symbol, currency=profile.currency)
    if er.value is None:
        _note(f"Earnings data unavailable for {profile.symbol} ({er.error or 'no data'}).")
    else:
        _earnings(ed, profile)
    _faint(ed.notes)
    html_block('<div class="sub-h">Ownership</div>')
    if orr.value is None:
        _note(f"Ownership data unavailable for {profile.symbol} ({orr.error or 'no data'}).")
        return
    _ownership_charts(od, profile)
    _insiders(od, profile)
    if od.mutualfund:
        with st.expander("Top mutual-fund / ETF holders"):
            html_block(_holders_table(od.mutualfund, od.holder_currency))
            _faint(["Value = shares × today's price; change = shares vs the fund's prior filing."])
    _faint(od.notes)
