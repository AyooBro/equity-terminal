"""Section 2: header card (identity, price, change, size, 52-week range, description)."""
from __future__ import annotations

from core.fmt import currency_symbol, fmt_big, fmt_num, fmt_price
from core.ratio_context import quote_major
from core.models import CompanyProfile
from ui.widgets import change_span, esc, fmt_time, html_block, kv, range_bar

_FIELD_LABELS = {
    "exchange": "exchange", "price": "price", "change": "daily change", "market_cap": "market cap",
    "net_assets": "net assets", "low_52w": "52-week low", "high_52w": "52-week high",
    "description": "description", "sector": "sector", "industry": "industry",
}


def _chips(p: CompanyProfile) -> str:
    chips = [p.quote_type]
    if p.is_fund:
        chips.append("Fund/index: DCF & statements hidden")
    if p.is_financial:
        chips.append("Bank/insurer: DCF not meaningful")
    if p.is_recent_ipo and p.first_trade:
        chips.append(f"Recent IPO · listed {p.first_trade:%b %Y}")
    if p.currency and p.currency != "USD":
        chips.append(f"Prices in {p.currency}")
    if p.financial_currency and p.currency and p.financial_currency != p.currency:
        chips.append(f"Financials in {p.financial_currency}")
    return "".join(f'<span class="chip">{esc(c)}</span>' for c in chips)


def render(p: CompanyProfile) -> None:
    """Draw the header card for a loaded profile."""
    cur = p.currency
    classification = " · ".join(x for x in (p.exchange, p.sector, p.industry, p.country) if x)
    size_label, size_value, size_tip = (
        ("Net assets", p.net_assets, "Fund total net assets (Yahoo totalAssets)") if p.is_fund
        else ("Market cap", p.market_cap, "Shares outstanding × price (Yahoo marketCap)"))
    sym = currency_symbol(quote_major(cur)[0])   # Yahoo marketCap / net assets are in the major unit (GBP, not GBp)
    day_range = (f"{fmt_num(p.day_low)}–{fmt_num(p.day_high)}"
                 if p.day_low and p.day_high else "N/A")
    left = (
        f'<div class="hdr-name">{esc(p.name)}<span class="hdr-ticker">{esc(p.symbol)}</span></div>'
        f'<div class="hdr-meta">{esc(classification) or "Classification N/A"}</div>'
        f'<div style="margin-top:6px">{_chips(p)}</div>'
        f'<div class="hdr-desc">{esc(p.description or "No business description available.")}</div>'
    )
    price_html = (
        f'<span class="hdr-price">{esc(fmt_price(p.price, cur))}</span>'
        + change_span(p.change, p.change_pct, "hdr-chg")
        + f'<div class="faint">{esc(cur or "currency N/A")} · quote as of '
          f'{esc(fmt_time(p.quote_time, p.exchange_tz))}</div>'
    )
    grid = (
        '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:10px">'
        + kv(size_label, fmt_big(size_value, sym), size_tip)
        + kv("Volume", fmt_big(p.volume), "Regular-market volume, latest session")
        + kv("Avg volume", fmt_big(p.avg_volume), "Average daily volume (3 months)")
        + kv("Day range", day_range)
        + kv("Prev close", fmt_price(p.prev_close, cur), "regularMarketPreviousClose")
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
