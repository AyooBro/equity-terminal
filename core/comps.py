"""Comparable-company analysis: comps table rows, peer statistics, implied share prices (pure).

Peer multiples are Yahoo `info` values (see core/peers.yahoo_metrics: negatives already
dropped as not meaningful). The subject's multiples are the app's statement-based ratios.
Implied price per method = price × implied equity value / market cap, where
  P/E: m × net income · P/S: m × revenue · P/B: m × book equity
  EV/EBITDA, EV/Sales: m × metric − net debt − minority/preferred
  Fwd P/E: price × m / the subject's own forward P/E (Yahoo)
The range uses the peers' 25th–75th percentile multiple, the midpoint the median.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from core.fmt import is_missing
from core.peers import MIN_PEERS_FOR_MEDIAN, PeerSnapshot

# (key, column label, kind) — keys match Ratio.key / PeerSnapshot.metrics
COLUMNS: list[tuple[str, str, str]] = [
    ("pe", "P/E", "x"), ("fwd_pe", "Fwd P/E", "x"), ("ev_ebitda", "EV/EBITDA", "x"), ("ev_sales", "EV/Sales", "x"),
    ("ps", "P/S", "x"), ("pb", "P/B", "x"), ("op_margin", "Op. margin", "pct"), ("net_margin", "Net margin", "pct"),
    ("rev_growth", "Rev. growth (MRQ)", "pct"),
]
MULTIPLES = ("pe", "fwd_pe", "ev_ebitda", "ev_sales", "ps", "pb")
METHOD_LABELS = {"pe": "P/E", "fwd_pe": "Forward P/E", "ev_ebitda": "EV/EBITDA", "ev_sales": "EV/Sales",
                 "ps": "P/S", "pb": "P/B"}
EV_METHODS = ("ev_ebitda", "ev_sales")
MIN_MULTIPLE = 0.1    # Yahoo sometimes reports ~0.0x (currency mix-ups, e.g. SKHY P/S): treat as missing


@dataclass
class CompRow:
    symbol: str
    name: str
    market_cap: float | None
    currency: str | None
    values: dict[str, float | None]
    is_target: bool = False


@dataclass(frozen=True)
class SubjectMetrics:
    """The subject's statement totals (financial currency) and quote, for implied prices."""

    price: float | None              # quote currency
    mcap: float | None               # financial currency
    net_income: float | None
    revenue: float | None
    ebitda: float | None
    book: float | None
    net_claims: float | None         # total debt − cash & STI + minority + preferred − equity investments
    fwd_pe: float | None             # subject's own forward P/E (Yahoo)
    is_financial: bool = False
    cross_currency: bool = False     # quote and statement currencies differ (Yahoo forward EPS unit unclear)


@dataclass
class Implied:
    """Implied share price range from one peer multiple (quote currency)."""

    key: str
    label: str
    low: float | None = None
    mid: float | None = None
    high: float | None = None
    multiples: tuple[float, float, float] | None = None   # peer q1, median, q3
    n: int = 0
    note: str | None = None          # why excluded / caveat
    applied_to: str = ""

    @property
    def ok(self) -> bool:
        return self.mid is not None


@dataclass
class Stats:
    median: dict[str, float | None] = field(default_factory=dict)
    mean: dict[str, float | None] = field(default_factory=dict)
    count: dict[str, int] = field(default_factory=dict)


def clean_value(key: str, v: float | None) -> float | None:
    """Drop Yahoo placeholders: multiples below 0.1x and margins of exactly 0.0."""
    if is_missing(v):
        return None
    v = float(v)  # type: ignore[arg-type]
    if key in MULTIPLES and v < MIN_MULTIPLE:
        return None
    if key in ("op_margin", "net_margin") and v == 0.0:
        return None
    return v


def peer_values(peers: list[PeerSnapshot], key: str) -> list[float]:
    vals = [clean_value(key, p.metrics.get(key)) for p in peers]
    return [v for v in vals if v is not None]


def peer_stats(peers: list[PeerSnapshot]) -> Stats:
    """Median and mean per column over peers only (target excluded); None with < 3 values."""
    st = Stats()
    for key, _, _ in COLUMNS:
        vals = peer_values(peers, key)
        enough = len(vals) >= MIN_PEERS_FOR_MEDIAN
        st.median[key] = statistics.median(vals) if enough else None
        st.mean[key] = statistics.fmean(vals) if enough else None
        st.count[key] = len(vals)
    return st


def table_rows(symbol: str, name: str, market_cap: float | None, currency: str | None,
               subject_values: dict[str, float | None], peers: list[PeerSnapshot]) -> list[CompRow]:
    """Target first, then peers by market cap (largest first)."""
    rows = [CompRow(symbol, name, market_cap, currency, dict(subject_values), is_target=True)]
    for p in sorted(peers, key=lambda p: -(p.market_cap or 0)):
        rows.append(CompRow(p.symbol, p.name, p.market_cap, p.currency,
                            {k: clean_value(k, p.metrics.get(k)) for k, _, _ in COLUMNS}))
    return rows


def quartiles(vals: list[float]) -> tuple[float, float, float]:
    q1, q2, q3 = statistics.quantiles(vals, n=4, method="inclusive")
    return q1, q2, q3


def _equity_from(key: str, m: float, s: SubjectMetrics) -> float | None:
    base = {"pe": s.net_income, "ps": s.revenue, "pb": s.book, "ev_ebitda": s.ebitda, "ev_sales": s.revenue}[key]
    if base is None:
        return None
    if key in EV_METHODS:
        return m * base - (s.net_claims or 0.0)
    return m * base


def _exclusion(key: str, s: SubjectMetrics) -> str | None:
    if key in EV_METHODS and s.is_financial:
        return "n/m for banks/insurers (debt is funding, not capital)"
    if key == "pe" and (s.net_income is None or s.net_income <= 0):
        return "excluded: net loss (P/E not meaningful)"
    if key == "fwd_pe" and s.cross_currency:
        return "excluded: Yahoo's forward EPS currency is ambiguous when quote and statement currencies differ"
    if key == "fwd_pe" and (s.fwd_pe is None or s.fwd_pe <= 0):
        return "excluded: no positive forward P/E for this company"
    if key == "ev_ebitda" and (s.ebitda is None or s.ebitda <= 0):
        return "excluded: negative or missing EBITDA"
    if key in ("ps", "ev_sales") and (s.revenue is None or s.revenue <= 0):
        return "excluded: no revenue"
    if key == "pb" and (s.book is None or s.book <= 0):
        return "excluded: negative book equity"
    if key in EV_METHODS and s.net_claims is None:
        return "excluded: debt/cash not reported"
    return None


_APPLIED = {"pe": "TTM net income", "fwd_pe": "the company's forward P/E", "ev_ebitda": "TTM EBITDA, less net debt",
            "ev_sales": "TTM revenue, less net debt", "ps": "TTM revenue", "pb": "book equity"}


def implied_price(key: str, s: SubjectMetrics, peers: list[PeerSnapshot]) -> Implied:
    """Implied price range for one method; `note` explains exclusions."""
    out = Implied(key=key, label=METHOD_LABELS[key], applied_to=_APPLIED[key])
    vals = [v for v in peer_values(peers, key) if v > 0]
    out.n = len(vals)
    reason = _exclusion(key, s)
    if reason:
        out.note = reason
        return out
    if len(vals) < MIN_PEERS_FOR_MEDIAN:
        out.note = f"excluded: only {len(vals)} peer(s) with a positive {out.label} (need {MIN_PEERS_FOR_MEDIAN})"
        return out
    if not s.price or not s.mcap or s.mcap <= 0:
        out.note = "excluded: market cap unavailable"
        return out
    q = quartiles(vals)
    out.multiples = q
    prices = []
    for m in q:
        if key == "fwd_pe":
            prices.append(s.price * m / s.fwd_pe)  # type: ignore[operator]
        else:
            eq = _equity_from(key, m, s)
            prices.append(None if eq is None else s.price * eq / s.mcap)
    out.low, out.mid, out.high = prices
    if out.mid is not None and out.mid <= 0:
        out.note = "implied equity value is negative (net debt exceeds the implied EV)"
    skipped = len(peers) - len(vals)
    if skipped and not out.note:
        out.note = f"{skipped} peer(s) without a positive {out.label} left out"
    return out


def implied_all(s: SubjectMetrics, peers: list[PeerSnapshot]) -> list[Implied]:
    return [implied_price(k, s, peers) for k in MULTIPLES]
