"""Rule-based analyst-style summary built from the compact metrics dict (core.summary_data.gather).

Deterministic: every sentence comes from a number in the dict and a cutoff in THRESHOLDS; sentences
whose inputs are missing are skipped. The business/growth/profitability/health/valuation/technical
builders live in core/summary_rules.py; key risks and what-to-watch live here. Tone is 'pos'/'neg'
only for gain/growth/beat/buy vs loss/decline/miss/sell facts;
levels (margins, leverage, RSI, volatility) stay "neutral".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.fmt import fmt_big, fmt_num, fmt_pct, fmt_price, is_missing
from core.trends import FLAT_PCT, GROWTH_PCT_CAP

THRESHOLDS: dict[str, float] = {
    "growth_strong": 0.15,        # YoY / CAGR at or above this = strong growth
    "growth_decline": 0.0,        # below this = decline
    "eps_slump": -0.25,           # EPS YoY at or below = flagged as a key risk
    "gross_margin_high": 0.50,
    "op_margin_high": 0.20,       # operating margin at or above = high
    "op_margin_thin": 0.05,       # below = thin
    "roe_high": 0.15,
    "roic_high": 0.15,
    "roic_low": 0.06,             # below = returns under a typical cost of capital
    "current_low": 1.0,           # current ratio below = short-term liabilities exceed current assets
    "current_comfortable": 1.5,
    "de_high": 2.0,               # debt / equity (x)
    "nd_ebitda_high": 3.0,        # net debt / EBITDA (x); below 0 = net cash
    "int_cov_low": 3.0,           # EBIT / interest (x)
    "margin_of_safety": 0.15,     # |upside| within this = fairly valued (DCF, comps, targets)
    "tv_share_high": 0.75,        # terminal value share of EV above = DCF very assumption-driven
    "rsi_overbought": 70.0,
    "rsi_oversold": 30.0,
    "vol_high": 0.40,             # annualized volatility
    "vol_low": 0.20,
    "drawdown_deep": -0.30,       # max drawdown at or below = deep
    "beta_high": 1.3,
    "beta_low": 0.8,
    "beat_share_strong": 0.75,    # share of rated quarters beaten
    "miss_share_high": 0.5,
    "news_tilt": 3,               # positive − negative headlines needed to call a tilt ...
    "news_tilt_share": 0.2,       # ... and at least this share of all headlines
    "earnings_soon_days": 30,
}
RULE_LABEL = "Rule-based · deterministic from the numbers on this page"
_MULT_LABELS = {"pe": "P/E", "fwd_pe": "forward P/E", "ev_ebitda": "EV/EBITDA", "ps": "P/S", "pb": "P/B"}
T = THRESHOLDS
SECTION_TITLES = ("Business snapshot", "Growth", "Profitability", "Balance-sheet health",
                  "Valuation (vs peers and vs DCF)", "Technical posture", "Key risks", "What to watch")


@dataclass
class Bullet:
    """One summary sentence with its tone (drives ▲/▼ color) and a hover formula/source."""
    text: str
    tone: str = "neutral"             # 'pos' | 'neg' | 'neutral'
    title: str | None = None          # hover: formula / source


@dataclass
class Summary:
    """A finished summary: rule-based sections of Bullets, or Claude's markdown text."""
    mode: str                                         # 'rule' | 'claude'
    sections: list[tuple[str, list[Bullet]]] = field(default_factory=list)
    text: str | None = None                           # Claude markdown
    label: str = RULE_LABEL
    note: str | None = None


# ------------------------------------------------------------------ helpers (shared with summary_rules)
def _g(d: Any, *path: str) -> Any:
    """Nested get that tolerates None / non-dicts at any level."""
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def _v(d: Any, *path: str) -> float | None:
    x = _g(d, *path)
    return None if is_missing(x) else float(x)


FLAT = FLAT_PCT                    # |x| below this prints as 0.0% (1 dp) → neutral, never ▲/▼
GROWTH_CAP = GROWTH_PCT_CAP        # |growth| above this = near-zero base → "n/m", never ▲/▼


def _sign_tone(x: float | None) -> str:
    """'pos' / 'neg' by sign; None, 0 and anything that prints as 0.0% are 'neutral'."""
    return "neutral" if x is None or abs(x) < FLAT else ("pos" if x > 0 else "neg")


def _pct(x: float | None, signed: bool = True) -> str:
    return fmt_pct(x, 1, signed=signed)


def _x(x: float | None) -> str:
    return f"{fmt_num(x, 1)}x"


_VS_WORDS = {"better": "ahead of peers", "worse": "behind peers", "in line": "in line",
             "above": "above peers", "below": "below peers"}


def _peer(e: dict | None, fmt, show_vs: bool = True) -> str:
    """' (peer median 12.0x, ahead of peers)' or ''."""
    if not isinstance(e, dict) or is_missing(e.get("peer")):
        return ""
    vs = f", {_VS_WORDS.get(e['vs'], e['vs'])}" if e.get("vs") and show_vs else ""
    return f" (peer median {fmt(e['peer'])}{vs})"


# ------------------------------------------------------------------ risks & watch
def risks(m: dict, bank: bool) -> list[Bullet]:
    """Threshold-based red flags (shrinking revenue, losses, leverage, DCF/peer premium, volatility, misses…)."""
    out: list[Bullet] = []
    g, p, h, t = (m.get(k) or {} for k in ("growth", "profitability", "health", "technicals"))
    v, ev = m.get("valuation") or {}, m.get("events") or {}
    def add(text: str, tone: str = "neutral", title: str | None = None) -> None:
        out.append(Bullet(text, tone, title))

    pc = lambda key: _pct(T[key], False)  # noqa: E731 - threshold as a percent, for hover text
    rv = _v(g, "rev_fy")
    if rv is not None and -GROWTH_CAP <= rv < T["growth_decline"] and _sign_tone(rv) == "neg":
        add(f"Revenue is shrinking ({_pct(rv)} last fiscal year).", "neg",
            "Statements: latest fiscal-year revenue ÷ prior fiscal year − 1")
    ev_fy = _v(g, "eps_fy")
    if ev_fy is not None and -GROWTH_CAP <= ev_fy <= T["eps_slump"]:
        add(f"Earnings per share fell {_pct(abs(ev_fy), False)} last fiscal year.", "neg",
            f"Statements: latest FY diluted EPS ÷ prior FY − 1; flagged at ≤ {_pct(T['eps_slump'])}")
    nm = _v(p, "net_margin", "v")
    if nm is not None and nm < 0:
        add(f"The company is loss-making (net margin {_pct(nm, False)}).", "neg",
            "Statement-based TTM net income ÷ TTM revenue")
    nd, ic, cur = _v(h, "nd_ebitda", "v"), _v(h, "int_cov", "v"), _v(h, "current", "v")
    if not bank and nd is not None and nd >= T["nd_ebitda_high"]:
        add(f"High leverage: net debt/EBITDA {_x(nd)}.", title=f"(Total debt incl. leases − cash) ÷ TTM EBITDA "
                                                              f"(statements); flagged at ≥ {_x(T['nd_ebitda_high'])}")
    if not bank and ic is not None and ic < T["int_cov_low"]:
        add(f"Thin interest cover ({_x(ic)}).",
            title=f"TTM EBIT ÷ TTM interest expense (statements); flagged below {_x(T['int_cov_low'])}")
    if not bank and cur is not None and cur < T["current_low"]:
        add(f"Current ratio below 1 ({fmt_num(cur, 2)}).",
            title="Current assets ÷ current liabilities (latest balance sheet)")
    if _g(v, "dcf", "verdict") == "overvalued":
        up = _v(v, "dcf", "upside")
        gap = f" ({_pct(abs(up), False)} below the price)" if up is not None else ""
        add(f"The base-case DCF value is well under the share price{gap}.", "neg",
            f"Default 5-year FCFF DCF (Valuation section); overvalued = fair value more than {pc('margin_of_safety')}"
            " below the price")
    rich = [lab for k, lab in _MULT_LABELS.items() if _g(v, "multiples", k, "vs") == "worse"]
    if len(rich) >= 2:
        add(f"Valuation premium to peers on {', '.join(rich)}.",
            title="Statement-based multiples vs the median of ≥3 peers' Yahoo values; pricier by more than 5%")
    vol, dd, beta, rsi = _v(t, "vol_1y"), _v(t, "max_dd_1y"), _v(t, "beta_1y"), _v(t, "rsi")
    if vol is not None and vol >= T["vol_high"]:
        add(f"High volatility ({_pct(vol, False)} annualized).",
            title=f"σ(daily returns, last 252 sessions) × √252; flagged at ≥ {pc('vol_high')}")
    if dd is not None and dd <= T["drawdown_deep"]:
        add(f"Deep drawdown in the past year ({_pct(dd)}).", "neg",
            f"Deepest close ÷ running peak − 1 over the last 252 sessions; flagged at ≤ {_pct(T['drawdown_deep'])}")
    if beta is not None and beta >= T["beta_high"]:
        add(f"High market sensitivity (beta {fmt_num(beta, 2)}).",
            title=f"cov ÷ var of weekly returns vs the S&P 500 over the past year; flagged at ≥ {T['beta_high']}")
    if rsi is not None and rsi >= T["rsi_overbought"]:
        add(f"Short-term overbought (RSI {fmt_num(rsi, 1)}).",
            title=f"RSI(14), Wilder smoothing of daily closes; overbought ≥ {T['rsi_overbought']:.0f}")
    e = ev.get("earnings") or {}
    rated = (e.get("beats") or 0) + (e.get("misses") or 0) + (e.get("in_line") or 0)
    if rated and (e.get("misses") or 0) / rated >= T["miss_share_high"]:
        add(f"Missed EPS estimates in {e['misses']} of the last {rated} quarters.", "neg",
            f"Reported EPS vs consensus estimate (Yahoo); flagged when misses ≥ {pc('miss_share_high')} of rated "
            "quarters")
    if _g(ev, "analyst", "label") in ("Sell", "Strong sell"):
        add(f"Analyst consensus is {ev['analyst']['label']}.", "neg",
            "Yahoo recommendation mean, 1 = strong buy … 5 = strong sell")
    if not out:
        add("No threshold-based red flags in the available data (that does not mean there are no risks).",
            title="Checked against the fixed THRESHOLDS in core/summary.py")
    return out


def watch(m: dict, ccy: str | None) -> list[Bullet]:
    """Upcoming catalysts and sentiment: next earnings, EPS record, analysts, headlines, insider activity."""
    ev = m.get("events") or {}
    out: list[Bullet] = []
    e = ev.get("earnings") or {}
    if e.get("next"):
        days = e.get("days_until")
        soon = " — soon" if days is not None and 0 <= days <= T["earnings_soon_days"] else ""
        when = ("" if days is None or days < 0 else " (today)" if days == 0 else f" (in {days} days{soon})")
        out.append(Bullet(f"Next earnings: {e['next']}{when}.",
                          title="Yahoo earnings calendar (confirmed or estimated date)"))
    rated = (e.get("beats") or 0) + (e.get("misses") or 0) + (e.get("in_line") or 0)
    if rated:
        b, mi = e.get("beats") or 0, e.get("misses") or 0
        tone = ("pos" if b / rated >= T["beat_share_strong"] else
                "neg" if mi / rated >= T["miss_share_high"] else "neutral")
        out.append(Bullet(f"EPS record: {b} beats, {mi} misses, {e.get('in_line') or 0} in line over the last "
                          f"{rated} rated quarters.", tone, "Reported EPS vs consensus estimate (Yahoo)"))
    a = ev.get("analyst") or {}
    if a.get("label"):
        tone = {"Strong buy": "pos", "Buy": "pos", "Sell": "neg", "Strong sell": "neg"}.get(a["label"], "neutral")
        extra = [f"score {fmt_num(a['score'], 2)} on a 1–5 scale" if not is_missing(a.get("score")) else None,
                 f"{_pct(a['buy_share'], False)} buy ratings" if not is_missing(a.get("buy_share")) else None,
                 f"{a['n']} analysts" if a.get("n") else None]
        out.append(Bullet(f"Analyst consensus: {a['label']} (" + ", ".join(x for x in extra if x) + ").", tone,
                          "1 = strong buy … 5 = strong sell; current month's ratings"))
    if not is_missing(a.get("target_mean")):
        up = _v(a, "target_upside")
        out.append(Bullet(f"Mean analyst price target {fmt_price(a['target_mean'], ccy)}"
                          + (f" ({_pct(up)} vs price)." if up is not None else "."),
                          _sign_tone(up) if up is not None and abs(up) > T["margin_of_safety"] else "neutral",
                          f"Yahoo consensus mean target; ▲/▼ only beyond ±{_pct(T['margin_of_safety'], False)}"))
    n = ev.get("news") or {}
    if n.get("total"):
        pos, neg = n.get("positive", 0), n.get("negative", 0)
        need = max(T["news_tilt"], T["news_tilt_share"] * n["total"])
        tone = "pos" if pos - neg >= need else "neg" if neg - pos >= need else "neutral"
        out.append(Bullet(f"Recent headlines: {pos} positive, {neg} negative, {n.get('neutral', 0)} neutral of "
                          f"{n['total']}.", tone, "Keyword-based headline sentiment; not a forecast"))
    ins = ev.get("insiders_6m") or {}
    if ins:
        net = _v(ins, "net_shares") or 0.0
        val = (f", net {fmt_big(ins['net_value'])} {ins.get('value_ccy') or ''}".rstrip()
               if not is_missing(ins.get("net_value")) else "")
        word = "net buyers" if net > 0 else "net sellers" if net < 0 else "balanced"
        b, sl = ins.get("buys", 0), ins.get("sells", 0)
        out.append(Bullet(f"Insiders over 6 months: {b} buy{'' if b == 1 else 's'}, {sl} sale{'' if sl == 1 else 's'} "
                          f"({word}{val}).", _sign_tone(net),
                          "Open-market insider transactions (Yahoo); net = shares bought − shares sold"))
    return out


def rule_based(metrics: dict | None) -> Summary:
    """Deterministic summary; sections in SECTION_TITLES order (funds: snapshot, technicals, risks, watch)."""
    from core import summary_rules as R   # local import: summary_rules imports THRESHOLDS/Bullet from here

    m = metrics if isinstance(metrics, dict) else {}
    s = m.get("snapshot") or {}
    fund, bank = bool(s.get("is_fund")), bool(s.get("is_financial"))
    ccy, price = s.get("currency"), (None if is_missing(s.get("price")) else float(s["price"]))
    builders = {
        "Business snapshot": lambda: R.snapshot(m),
        "Growth": lambda: R.growth(m),
        "Profitability": lambda: R.profitability(m, bank),
        "Balance-sheet health": lambda: R.health(m, bank),
        "Valuation (vs peers and vs DCF)": lambda: R.valuation(m, ccy, price),
        "Technical posture": lambda: R.technicals(m),
        "Key risks": lambda: risks(m, bank),
        "What to watch": lambda: watch(m, ccy),
    }
    skip = {"Growth", "Profitability", "Balance-sheet health", "Valuation (vs peers and vs DCF)"} if fund else set()
    sections: list[tuple[str, list[Bullet]]] = []
    for title in SECTION_TITLES:
        if title in skip:
            continue
        try:
            bullets = builders[title]()
        except Exception as exc:  # noqa: BLE001 - malformed metrics must not crash the page
            bullets = [Bullet(f"Could not build this section ({type(exc).__name__}).")]
        sections.append((title, bullets or [Bullet("Not enough data for this section.")]))
    gaps = m.get("gaps") or []
    note = f"Some inputs were unavailable: {'; '.join(str(x) for x in gaps[:4])}." if gaps else None
    return Summary(mode="rule", sections=sections, label=RULE_LABEL, note=note)
