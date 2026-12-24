"""Section builders for the rule-based summary for the business, growth, profitability, health, valuation
and technical sections (risks, what-to-watch, THRESHOLDS, Bullet and rule_based live in core.summary).

Each builder takes the metrics dict from core.summary_data.gather and returns a list of Bullets; a
sentence is emitted only when its inputs are present.
"""
from __future__ import annotations

from core.fmt import fmt_big, fmt_num, fmt_price, is_missing
from core.summary import _MULT_LABELS, GROWTH_CAP, Bullet, _g, _peer, _pct, _sign_tone, _v, _x
from core.summary import THRESHOLDS as T

_COMP_LABELS = {"pe": "P/E", "fwd_pe": "fwd P/E", "ev_ebitda": "EV/EBITDA", "ev_sales": "EV/Sales", "ps": "P/S",
                "pb": "P/B"}


# ------------------------------------------------------------------ sections
def snapshot(m: dict) -> list[Bullet]:
    """Who the company is, its size and price, and which parts of the summary do not apply."""
    s = m.get("snapshot") or {}
    out: list[Bullet] = []
    name = s.get("name") or s.get("symbol")
    if name:
        what = s.get("industry") or s.get("kind") or s.get("quote_type") or "company"
        where = f" in the {s['sector']} sector" if s.get("sector") else ""
        based = f", based in {s['country']}" if s.get("country") else ""
        out.append(Bullet(f"{name} ({s.get('symbol', '')}): {what}{where}{based}."))
    if s.get("desc"):
        out.append(Bullet(s["desc"], title="Yahoo Finance business summary (first sentences)"))
    size_key, size_lab = ("net_assets", "Net assets") if s.get("is_fund") and not is_missing(s.get("net_assets")) \
        else ("mcap", "Market cap")
    parts = []
    if not is_missing(s.get(size_key)):
        parts.append(f"{size_lab} {fmt_big(s[size_key])} {s.get('cap_ccy') or ''}".rstrip())
    if not is_missing(s.get("price")):
        parts.append(f"price {fmt_price(s['price'], s.get('currency'))}")
    if parts:
        text = "; ".join(parts)
        out.append(Bullet(text[0].upper() + text[1:] + ".", title="Yahoo quote; market cap in the major currency unit"))
    if s.get("is_fund") and s.get("non_company"):
        kind = str(s.get("kind") or "security").lower()
        out.append(Bullet(f"A {kind} is not a company: it has no financial statements, DCF, earnings or analyst "
                          "coverage, so this summary covers only price trend, risk and news."))
    elif s.get("is_fund"):
        out.append(Bullet("Funds and indices have no company financials, DCF or analyst coverage, so this "
                          "summary covers only price trend, risk and news."))
    elif s.get("is_financial"):
        out.append(Bullet("Bank/insurer: liquidity ratios, gross margin, ROIC and a cash-flow DCF are not "
                          "meaningful for banks and insurers (deposits, loans and policy reserves are the business, "
                          "not financing), so those parts are skipped."))
    return out


def growth(m: dict) -> list[Bullet]:
    """Fiscal-year revenue/EPS growth with 3-year CAGRs, then latest-quarter growth vs peers."""
    g = m.get("growth") or {}
    out: list[Bullet] = []
    basis = g.get("basis") or "latest fiscal year"
    for key, cagr_key, what in (("rev_fy", "rev_cagr3", "Revenue"), ("eps_fy", "eps_cagr3", "Diluted EPS")):
        v, c = _v(g, key), _v(g, cagr_key)
        if v is None and c is None:
            continue
        if v is not None and abs(v) > GROWTH_CAP:   # near-zero prior year: a huge % would mislead
            text, tone = f"{what} change n/m ({basis}: prior year near zero)", "neutral"
            text += f"; 3-year CAGR {_pct(c)}." if c is not None else "."
        elif v is not None:
            tone = _sign_tone(v)                  # 0.0% as printed = flat, neutral
            word = {"pos": "grew", "neg": "declined"}.get(tone, "was flat at")
            strong = ", strong" if v >= T["growth_strong"] else ""
            text = f"{what} {word} {_pct(abs(v), False)} ({basis}{strong})"
            text += f"; 3-year CAGR {_pct(c)}." if c is not None else "."
        else:
            text, tone = f"{what} 3-year CAGR {_pct(c)}.", _sign_tone(c)
        out.append(Bullet(text, tone, "Statements: latest FY ÷ prior FY − 1; CAGR = (last ÷ first)^(1/3) − 1"))
    rq, eq = _v(g, "rev_mrq"), _v(g, "eps_mrq")
    if rq is not None or eq is not None:
        bits = [f"revenue {_pct(rq)}" if rq is not None else None, f"earnings {_pct(eq)}" if eq is not None else None]
        text = "Latest quarter vs a year ago: " + ", ".join(b for b in bits if b)
        peer = _v(g, "rev_mrq_peer")
        if peer is not None and rq is not None:
            rel = {"better": "faster than", "worse": "slower than", "in line": "in line with"}.get(g.get("rev_mrq_vs"))
            text += f"; revenue growth {rel} the peer median ({_pct(peer)})" if rel else f"; peer median {_pct(peer)}"
        out.append(Bullet(text + ".", _sign_tone(rq if rq is not None else eq),
                          "Yahoo most-recent-quarter YoY growth (revenueGrowth / earningsGrowth)"))
    return out


def profitability(m: dict, bank: bool) -> list[Bullet]:
    """TTM margins, operating-margin level vs peers, and returns on capital (banks: net margin and ROE only)."""
    p = m.get("profitability") or {}
    out: list[Bullet] = []
    keys = (("net_margin", "net"),) if bank else (("gross_margin", "gross"), ("op_margin", "operating"),
                                                    ("net_margin", "net"))
    bits = [f"{lab} {_pct(_v(p, k, 'v'), False)}" for k, lab in keys if _v(p, k, "v") is not None]
    if bits:
        nm = _v(p, "net_margin", "v")
        tone = "neg" if nm is not None and nm < 0 else "neutral"
        out.append(Bullet("Margins (TTM): " + ", ".join(bits) + (" — loss-making." if tone == "neg" else "."),
                          tone, "Statement-based TTM: profit line ÷ revenue"))
    om = _v(p, "op_margin", "v")
    if om is not None and not bank:
        level = ("negative (an operating loss)" if om < 0 else "high" if om >= T["op_margin_high"] else
                 "thin" if om < T["op_margin_thin"] else "moderate")
        text = f"Operating margin of {_pct(om, False)} is {level}" + _peer(p.get("op_margin"), lambda x: _pct(x, False))
        out.append(Bullet(text + ".", "neg" if om < 0 else "neutral",
                          f"TTM operating income ÷ revenue. High ≥ {_pct(T['op_margin_high'], False)}, thin < "
                          f"{_pct(T['op_margin_thin'], False)}, negative = operating loss; peers = Yahoo values"))
    roe, roic = _v(p, "roe", "v"), (None if bank else _v(p, "roic", "v"))
    if roe is not None or roic is not None:
        bits = [f"ROE {_pct(roe, False)}{_peer(p.get('roe'), lambda x: _pct(x, False))}" if roe is not None else None,
                f"ROIC {_pct(roic, False)}" if roic is not None else None]
        text = "Returns on capital: " + ", ".join(b for b in bits if b)
        if roic is not None:
            text += (" — above a typical cost of capital" if roic >= T["roic_high"] else
                     " — below a typical cost of capital" if roic < T["roic_low"] else "")
        elif roe is not None and roe >= T["roe_high"]:
            text += " — a high return on equity"
        out.append(Bullet(text + ".", "neg" if roe is not None and roe < 0 else "neutral",
                          "ROE = TTM net income ÷ average equity; ROIC = EBIT × (1 − tax) ÷ average invested capital"))
    return out


def health(m: dict, bank: bool) -> list[Bullet]:
    """Liquidity, leverage and interest cover (banks/insurers: a note that these ratios do not apply)."""
    h = m.get("health") or {}
    out: list[Bullet] = []
    if bank:
        out.append(Bullet("Liquidity and debt/EBITDA ratios do not apply to banks and insurers (deposits and "
                          "policy reserves are raw material, not financing); capital strength needs regulatory "
                          "ratios such as CET1, which Yahoo does not provide."))
    cur, quick = _v(h, "current", "v"), _v(h, "quick", "v")
    if cur is not None and not bank:
        state = ("short-term liabilities exceed current assets" if cur < T["current_low"] else
                 "comfortable liquidity" if cur >= T["current_comfortable"] else "adequate liquidity")
        q = f", quick ratio {fmt_num(quick, 2)}" if quick is not None else ""
        out.append(Bullet(f"Current ratio {fmt_num(cur, 2)}{q}: {state}.",
                          title="Current assets ÷ current liabilities (latest balance sheet)"))
    de, nd = _v(h, "de", "v"), (None if bank else _v(h, "nd_ebitda", "v"))
    if de is not None or nd is not None:
        bits = [f"debt/equity {_x(de)}" if de is not None else None]
        if nd is not None:
            bits.append("net cash (cash exceeds debt)" if nd < 0 else f"net debt/EBITDA {_x(nd)}")
        text = "Leverage: " + ", ".join(b for b in bits if b)
        if (nd is not None and nd >= T["nd_ebitda_high"]) or (de is not None and de >= T["de_high"] and not bank):
            text += " — high"
        out.append(Bullet(text + ".", title=f"High: net debt/EBITDA ≥ {_x(T['nd_ebitda_high'])} or D/E ≥ "
                                            f"{_x(T['de_high'])}; total debt incl. leases"))
    ic = None if bank else _v(h, "int_cov", "v")
    if ic is not None:
        state = "thin" if ic < T["int_cov_low"] else "ample"
        out.append(Bullet(f"Interest coverage {_x(ic)} ({state}).", title="TTM EBIT ÷ interest expense"))
    return out


def valuation(m: dict, ccy: str | None, price: float | None) -> list[Bullet]:
    """Multiples vs peers, the default DCF (or why it is not meaningful) and peer-implied prices."""
    v = m.get("valuation") or {}
    mult = v.get("multiples") or {}
    out: list[Bullet] = []
    bits = [f"{lab} {_x(_v(mult, k, 'v'))}{_peer(mult.get(k), _x, False)}" for k, lab in _MULT_LABELS.items()
            if _v(mult, k, "v") is not None]
    if bits:
        out.append(Bullet("Multiples: " + "; ".join(bits) + ".",
                          title="Market cap or EV ÷ statement TTM totals; peers = median of Yahoo values; "
                                "'better' = cheaper than peers"))
    cheap = [lab for k, lab in _MULT_LABELS.items() if _g(mult, k, "vs") == "better"]
    rich = [lab for k, lab in _MULT_LABELS.items() if _g(mult, k, "vs") == "worse"]
    if cheap or rich:
        parts = ([f"cheaper than peers on {', '.join(cheap)}"] if cheap else []) + \
                ([f"pricier on {', '.join(rich)}"] if rich else [])
        out.append(Bullet("Vs peers: " + "; ".join(parts) + ".",
                          title="Statement-based multiple vs the median of ≥3 peers' Yahoo values; within ±5% = "
                                "in line, otherwise cheaper / pricier"))
    d = v.get("dcf") or {}
    fair, up = _v(d, "fair"), _v(d, "upside")
    if fair is not None and up is not None:
        verdict = d.get("verdict") or "n/m"
        rng = (f"; range {fmt_price(d['low'], ccy)}–{fmt_price(d['high'], ccy)} (WACC ±1pp, terminal growth ±0.5pp)"
               if not is_missing(d.get("low")) and not is_missing(d.get("high")) else "")
        tone = {"undervalued": "pos", "overvalued": "neg"}.get(verdict, "neutral")
        out.append(Bullet(f"Base-case DCF fair value {fmt_price(fair, ccy)} vs price {fmt_price(price, ccy)}: "
                          f"{_pct(up)}, {verdict}{rng}.", tone,
                          f"Default 5-year FCFF DCF; margin of safety ±{_pct(T['margin_of_safety'], False)}"))
        tv = _v(d, "tv_share")
        if tv is not None and tv > T["tv_share_high"]:
            out.append(Bullet(f"Terminal value is {_pct(tv, False)} of DCF enterprise value, so the result leans "
                              "heavily on long-run assumptions.",
                              title=f"PV(terminal value) ÷ enterprise value; flagged above "
                                    f"{_pct(T['tv_share_high'], False)}"))
    elif d.get("note"):
        out.append(Bullet(_neg_equity_text(d), title="Default 5-year FCFF DCF from the valuation section: "
                                                     "equity = EV − net debt − minority/preferred"))
    imp = _g(v, "comps", "implied") or {}
    if imp:
        lst = ", ".join(f"{_COMP_LABELS.get(k, k)} {fmt_price(x, ccy)}" for k, x in imp.items() if not is_missing(x))
        mids = sorted(float(x) for x in imp.values() if not is_missing(x))
        med = mids[len(mids) // 2] if len(mids) % 2 else (mids[len(mids) // 2 - 1] + mids[len(mids) // 2]) / 2
        cu = med / price - 1 if price else None
        tone = _sign_tone(cu) if cu is not None and abs(cu) > T["margin_of_safety"] else "neutral"
        tail = f"; their median {fmt_price(med, ccy)} is {_pct(cu)} vs price" if cu is not None else ""
        out.append(Bullet(f"Peer-median multiples imply {lst}{tail}.", tone,
                          "Implied price = price × implied equity ÷ market cap, at the peer-median multiple"))
    neg = _g(v, "comps", "implied_not_positive") or []
    if neg:
        out.append(Bullet(f"{', '.join(_COMP_LABELS.get(k, k) for k in neg)} at the peer median would leave nothing "
                          "for shareholders: net debt exceeds the implied enterprise value.", "neg",
                          "Left out of the implied-price median above"))
    return out


def _neg_equity_text(d: dict) -> str:
    """Why the default DCF equity is negative, from its actual cause (never blames debt for a net-cash company)."""
    if d.get("equity_positive"):
        return ("The default DCF projects negative free cash flow in the long run, so its fair value is not "
                "meaningful here.")
    if d.get("ev_negative") or d.get("net_cash"):
        cash = ", and the company's net cash does not offset it" if d.get("net_cash") else ""
        why = f"the projected free cash flows, terminal value included, have a negative present value{cash}"
    elif d.get("ev_negative") is False:
        why = "net debt and other claims exceed the enterprise value"
    else:
        why = "the enterprise value does not cover the claims on it"
    return f"The default DCF gives a negative equity value ({why}), so it is not meaningful here."


def technicals(m: dict) -> list[Bullet]:
    """Read-out, price vs moving averages, RSI extremes, 1-year / 3-year returns and past-year risk."""
    t = m.get("technicals") or {}
    out: list[Bullet] = []
    if t.get("readout"):
        out.append(Bullet(t["readout"], title="SMA of adjusted closes; RSI(14) Wilder; MACD 12/26/9"))
    s200, s50 = _v(t, "vs_sma200"), _v(t, "vs_sma50")
    if s200 is not None or s50 is not None:
        bits = [f"{_pct(x)} vs its {n}-day average" for x, n in ((s200, 200), (s50, 50)) if x is not None]
        out.append(Bullet("Price " + ", ".join(bits) + ".", _sign_tone(s200 if s200 is not None else s50),
                          "close ÷ simple moving average − 1"))
    rsi = _v(t, "rsi")
    if rsi is not None and (rsi >= T["rsi_overbought"] or rsi <= T["rsi_oversold"]):
        zone = "overbought" if rsi >= T["rsi_overbought"] else "oversold"
        out.append(Bullet(f"RSI(14) {fmt_num(rsi, 1)}: {zone} (thresholds {T['rsi_overbought']:.0f}/"
                          f"{T['rsi_oversold']:.0f})."))
    r1, c3 = _v(t, "ret_1y"), _v(t, "cagr_3y")
    if r1 is not None or c3 is not None:
        bits = [f"1-year return {_pct(r1)} (calendar 1Y, as on the price chart)" if r1 is not None else None,
                f"3-year CAGR {_pct(c3)}" if c3 is not None else None]
        text = ", ".join(b for b in bits if b)
        out.append(Bullet(text[0].upper() + text[1:] + ".", _sign_tone(r1 if r1 is not None else c3),
                          "Dividend-adjusted closes. 1-year = last close ÷ first close on/after the same date a year "
                          "earlier − 1 (the price chart's 1Y range); 3-year CAGR = (last ÷ first)^(365.25/days) − 1 "
                          "over 756 sessions"))
    vol, dd, beta = _v(t, "vol_1y"), _v(t, "max_dd_1y"), _v(t, "beta_1y")
    if vol is not None or dd is not None or beta is not None:
        bits = []
        if vol is not None:
            lvl = " (high)" if vol >= T["vol_high"] else " (low)" if vol < T["vol_low"] else ""
            bits.append(f"volatility {_pct(vol, False)}{lvl}")
        if dd is not None:
            bits.append(f"max drawdown {_pct(dd)}")
        if beta is not None:
            short = " (short history, rough)" if t.get("beta_short") else ""
            bits.append(f"beta {fmt_num(beta, 2)} vs the S&P 500{short}")
        out.append(Bullet("Past year risk: " + ", ".join(bits) + ".",
                          "neg" if dd is not None and dd <= T["drawdown_deep"] else "neutral",
                          "σ(daily returns) × √252; drawdown = close ÷ running peak − 1; weekly beta"))
    return out
