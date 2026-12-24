"""Section 2: header card. Identity + price on one line, then one vertical key/value table
(exchange, classification, size, volume, ranges, listing date, business description).

The card is a size container: below HDR_WIDE_PX of its own width (phones, narrow windows) everything
stacks in one column; wider, the identity/price block sits left of the table.
"""
from __future__ import annotations

from core.fmt import currency_symbol, fmt_big, fmt_price, price_decimals
from core.models import CompanyProfile
from core.normalize import NON_COMPANY_TYPES, quote_type_label, range_position
from core.ratio_context import quote_major
from ui import theme
from ui.widgets import change_span, esc, fmt_time, html_block

HDR_WIDE_PX = 760

_FIELD_LABELS = {
    "exchange": "exchange", "price": "price", "change": "daily change", "market_cap": "market cap",
    "net_assets": "net assets", "low_52w": "52-week low", "high_52w": "52-week high",
    "description": "description", "sector": "sector", "industry": "industry",
}

_CSS = f"""<style>
.hdr2 {{ container: hdr / inline-size; }}
.hdr2-grid {{ display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }}
@container hdr (min-width: {HDR_WIDE_PX}px) {{
  .hdr2-grid {{ grid-template-columns: minmax(0, 0.8fr) minmax(0, 1.2fr); gap: 32px; }}
}}
.hdr2-px {{ display: flex; flex-wrap: wrap; align-items: baseline; column-gap: 12px; row-gap: 2px; margin-top: 12px; }}
.hdr2-px .hdr-price {{ white-space: nowrap; font-size: 2.1rem; line-height: 1.1; }}
.hdr2-px .hdr-chg {{ white-space: nowrap; margin-left: 0; }}
.hdr2-time {{ margin-top: 4px; font-size: 0.78rem; }}
table.htbl {{ width: 100%; border-collapse: collapse; border: none; margin: 0; }}
.htbl th, .htbl td {{ border: none !important; background: transparent !important; }}
.htbl tr {{ border-bottom: 1px solid {theme.BORDER}; }}
.htbl tr:last-child {{ border-bottom: none; }}
.htbl th {{ text-align: left; vertical-align: top; color: {theme.MUTED}; font-weight: 500; font-size: 0.72rem;
           text-transform: uppercase; letter-spacing: .05em; padding: 8px 12px 7px 0; white-space: nowrap; }}
.htbl td {{ text-align: right; vertical-align: top; font-family: {theme.FONT_MONO}; color: {theme.TEXT};
           font-size: 0.95rem; padding: 6px 0; white-space: nowrap; }}
.htbl td.htxt {{ font-family: inherit; white-space: normal; font-size: 0.88rem; }}
.htbl .hsub {{ display: block; color: {theme.FAINT}; font-size: 0.7rem; font-family: {theme.FONT_SANS};
              white-space: normal; }}
.htbl .hrng {{ position: relative; height: 5px; margin: 5px 0 2px auto; max-width: 220px;
              background: {theme.PANEL_2}; border: 1px solid {theme.BORDER}; border-radius: 3px; }}
.htbl .hrng-fill {{ position: absolute; left: 0; top: 0; bottom: 0; background: {theme.BLUE_SOFT}; border-radius: 3px; }}
.htbl .hrng-dot {{ position: absolute; top: -4px; width: 3px; height: 11px; background: {theme.TEXT}; border-radius: 1px; }}
.htbl tr.habout td {{ text-align: left; white-space: normal; font-family: inherit; color: {theme.MUTED};
                     font-size: 0.88rem; line-height: 1.5; padding: 8px 0 4px; }}
.htbl tr.habout .hlbl {{ display: block; color: {theme.MUTED}; font-size: 0.72rem; text-transform: uppercase;
                        letter-spacing: .05em; font-weight: 500; margin-bottom: 3px; }}
</style>"""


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


def _row(label: str, value: str, title: str | None = None, sub: str | None = None, html: bool = False,
         text: bool = False) -> str:
    """One table row. `value` is escaped unless `html`; `sub` is a faint qualifier line; `text` = prose cell."""
    t = f' title="{esc(title)}"' if title else ""
    v = value if html else esc(value)
    s = f'<span class="hsub">{esc(sub)}</span>' if sub else ""
    cls = ' class="htxt"' if text else ""
    return f"<tr{t}><th>{esc(label)}</th><td{cls}>{v}{s}</td></tr>"


def _size_row(p: CompanyProfile) -> str:
    """Market cap (companies, crypto), net assets (ETF / mutual fund), or nothing (index, currency, future)."""
    sym = currency_symbol(quote_major(p.currency)[0])   # Yahoo marketCap / net assets: major unit (GBP, not GBp)
    if p.quote_type in ("ETF", "MUTUALFUND"):
        return _row("Net assets", fmt_big(p.net_assets, sym), "Fund total net assets (Yahoo totalAssets)")
    if not p.is_fund:
        if p.market_cap_estimated:
            return _row("Market cap", fmt_big(p.market_cap, sym),
                        "Estimated: latest reported share count × current price (Yahoo's figure was unavailable)",
                        sub="estimated")
        return _row("Market cap", fmt_big(p.market_cap, sym), "Shares outstanding × price (Yahoo marketCap)")
    if p.market_cap is not None:   # crypto: circulating supply × price
        return _row("Market cap", fmt_big(p.market_cap, sym), "Circulating supply × price (Yahoo marketCap)")
    return ""                      # indices, currencies, futures: no size measure


def _dec(p: CompanyProfile) -> int:
    return price_decimals(p.symbol, p.quote_type)


def _day_range(p: CompanyProfile) -> str:
    """'$134.57 – 140.39' (currency on the low end, like prev close), else N/A."""
    if p.day_low is None or p.day_high is None:
        return "N/A"
    return f"{fmt_price(p.day_low, p.currency, _dec(p))} – {fmt_price(p.day_high, None, _dec(p))}"


def _range_row(p: CompanyProfile) -> str:
    """'$243.42 – 360.83' with a small bar and '84% of range' under it."""
    pos = range_position(p.price, p.low_52w, p.high_52w)
    if pos is None:
        return _row("52-week range", "N/A")
    pct = pos * 100
    value = (f"{esc(fmt_price(p.low_52w, p.currency, _dec(p)))} – {esc(fmt_price(p.high_52w, None, _dec(p)))}"
             f'<div class="hrng"><div class="hrng-fill" style="width:{pct:.1f}%"></div>'
             f'<div class="hrng-dot" style="left:calc({pct:.1f}% - 1px)"></div></div>')
    return _row("52-week range", value, "Yahoo fiftyTwoWeekLow – fiftyTwoWeekHigh; marker = current price",
                sub=f"price at {pct:.0f}% of range", html=True)


def _about_row(p: CompanyProfile) -> str:
    if p.description:
        text = esc(p.description)
    elif p.basic_only:
        text = "Not available right now: Yahoo sent only basic data. It is asked again every few minutes."
    else:
        text = "No business description available."
    return f'<tr class="habout"><td colspan="2"><span class="hlbl">About</span>{text}</td></tr>'


def _table(p: CompanyProfile) -> str:
    cur = p.currency
    rows = [_row("Exchange", p.exchange or "N/A")]
    if not p.is_fund:
        rows += [_row("Sector", p.sector or "N/A"), _row("Industry", p.industry or "N/A")]
    if p.country:
        rows.append(_row("Country", p.country))
    rows += [
        _size_row(p),
        _row("Volume", fmt_big(p.volume), "Regular-market volume, latest session"),
        _row("Avg volume", fmt_big(p.avg_volume), "Average daily volume (3 months)"),
        _row("Prev close", fmt_price(p.prev_close, cur, _dec(p)), "Yahoo regularMarketPreviousClose"),
        _row("Day range", _day_range(p), "Yahoo regularMarketDayLow – regularMarketDayHigh (latest session)"),
        _range_row(p),
        _row("Listed since", f"{p.first_trade:%b %Y}" if p.first_trade else "N/A",
             "First trade date (Yahoo firstTradeDateMilliseconds)"),
        _about_row(p),
    ]
    return '<table class="htbl">' + "".join(rows) + "</table>"


def render(p: CompanyProfile) -> None:
    """Draw the header card for a loaded profile."""
    cur = p.currency
    left = (
        f'<div class="hdr-name">{esc(p.name)}<span class="hdr-ticker">{esc(p.symbol)}</span></div>'
        f'<div style="margin-top:6px">{_chips(p)}</div>'
        '<div class="hdr2-px">'
        f'<span class="hdr-price" title="Yahoo regularMarketPrice (last regular-session trade)">'
        f'{esc(fmt_price(p.price, cur, _dec(p)))}</span>'
        '<span title="Price − previous close (Yahoo regularMarketPreviousClose); % = change ÷ previous close">'
        + change_span(p.change, p.change_pct, "hdr-chg", price_decimals(p.symbol, p.quote_type, p.price)) + "</span></div>"
        + f'<div class="faint hdr2-time">{esc(cur or "currency N/A")} · quote as of '
          f'{esc(fmt_time(p.quote_time, p.exchange_tz))}</div>'
    )
    html_block(_CSS)
    html_block(f'<div class="card hdr2"><div class="hdr2-grid"><div>{left}</div><div>{_table(p)}</div></div></div>')
    if p.basic_only:
        html_block('<div class="faint">Yahoo sent only basic data for this ticker just now (it does this to cloud '
                   'servers at times); the full details are requested again every few minutes.</div>')
    elif p.missing:
        names = ", ".join(_FIELD_LABELS.get(f, f) for f in p.missing)
        html_block(f'<div class="faint">N/A from data source: {esc(names)}.</div>')
