"""Section 2: header card (identity, price, change, size, 52-week range, description)."""
from __future__ import annotations

from core.fmt import currency_symbol, fmt_big, fmt_num, fmt_price
from core.ratio_context import quote_major
from core.models import CompanyProfile
from core.normalize import NON_COMPANY_TYPES, quote_type_label
from ui.widgets import change_span, esc, fmt_time, html_block, kv, range_bar

_FIELD_LABELS = {
    "exchange": "exchange", "price": "price", "change": "daily change", "market_cap": "market cap",
    "net_assets": "net assets", "low_52w": "52-week low", "high_52w": "52-week high",
    "description": "description", "sector": "sector", "industry": "industry",
}


def _chips(p: CompanyProfile) -> str:
    label = quote_type_label(p.quote_type)
    if p.quote_type in NON_COMPANY_TYPES:
        chips = [f"{label}: no statements, DCF or analysts"]
    elif p.is_fund:
        chips = [f"{label}: DCF & statements hidden"]
    else:
        chips = [label]
    if p.is_financial:
        chips.append("Bank/insurer: DCF not meaningful")
    if p.is_recent_ipo and p.first_trade:
        chips.append(f"Recent IPO · listed {p.first_trade:%b %Y}")
    if p.currency and p.currency != "USD":
        chips.append(f"Prices in {p.currency}")
    if p.financial_currency and p.currency and p.financial_currency != p.currency:
        chips.append(f"Financials in {p.financial_currency}")
    return "".join(f'<span class="chip">{esc(c)}</span>' for c in chips)


def _size_tile(p: CompanyProfile) -> str:
    """Market cap (companies, crypto), net assets (ETF / mutual fund), or nothing (index, currency, future)."""
    sym = currency_symbol(quote_major(p.currency)[0])   # Yahoo marketCap / net assets: major unit (GBP, not GBp)
    if p.quote_type in ("ETF", "MUTUALFUND"):
        return kv("Net assets", fmt_big(p.net_assets, sym), "Fund total net assets (Yahoo totalAssets)")
    if not p.is_fund:
        return kv("Market cap", fmt_big(p.market_cap, sym), "Shares outstanding × price (Yahoo marketCap)")
    if p.market_cap is not None:   # crypto: circulating supply × price
        return kv("Market cap", fmt_big(p.market_cap, sym), "Circulating supply × price (Yahoo marketCap)")
    return ""                      # indices, currencies, futures: no size measure


def _day_range(p: CompanyProfile) -> str:
    """'$134.57–140.39' (currency on the low end, like prev close), else N/A."""
    if p.day_low is None or p.day_high is None:
        return "N/A"
    return f"{fmt_price(p.day_low, p.currency)}–{fmt_num(p.day_high)}"


def render(p: CompanyProfile) -> None:
    """Draw the header card for a loaded profile."""
    cur = p.currency
    classification = " · ".join(x for x in (p.exchange, p.sector, p.industry, p.country) if x)
    left = (
        f'<div class="hdr-name">{esc(p.name)}<span class="hdr-ticker">{esc(p.symbol)}</span></div>'
        f'<div class="hdr-meta">{esc(classification) or "Classification N/A"}</div>'
        f'<div style="margin-top:6px">{_chips(p)}</div>'
        f'<div class="hdr-desc">{esc(p.description or "No business description available.")}</div>'
    )
    price_html = (
        f'<span class="hdr-price" title="Yahoo regularMarketPrice (last regular-session trade)">'
        f'{esc(fmt_price(p.price, cur))}</span>'
        '<span title="Price − previous close (Yahoo regularMarketPreviousClose); % = change ÷ previous close">'
        + change_span(p.change, p.change_pct, "hdr-chg") + "</span>"
        + f'<div class="faint">{esc(cur or "currency N/A")} · quote as of '
          f'{esc(fmt_time(p.quote_time, p.exchange_tz))}</div>'
    )
    grid = (
        '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:10px">'
        + _size_tile(p)
        + kv("Volume", fmt_big(p.volume), "Regular-market volume, latest session")
        + kv("Avg volume", fmt_big(p.avg_volume), "Average daily volume (3 months)")
        + kv("Prev close", fmt_price(p.prev_close, cur), "Yahoo regularMarketPreviousClose")
        # two columns: '$45,702.73–45,792.65' does not fit one third of the card
        + '<div style="grid-column:span 2">'
        + kv("Day range", _day_range(p), "Yahoo regularMarketDayLow – regularMarketDayHigh (latest session)")
        + "</div>"
        + kv("Listed since", f"{p.first_trade:%b %Y}" if p.first_trade else "N/A",
             "First trade date (Yahoo firstTradeDateMilliseconds)")
        + "</div>"
    )
    right = price_html + grid + '<div style="margin-top:12px">' + range_bar(p.low_52w, p.high_52w, p.price, cur) + "</div>"
    html_block(
        '<div class="card" style="display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:28px">'
        f"<div>{left}</div><div>{right}</div></div>"
    )
    if p.missing:
        names = ", ".join(_FIELD_LABELS.get(f, f) for f in p.missing)
        html_block(f'<div class="faint">N/A from data source: {esc(names)}.</div>')
