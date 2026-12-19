"""Section 4.8: technicals & risk — read-out chips, indicator panels, risk tiles, drawdown and volatility."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import risk
from core.data import BENCHMARK, get_history, get_info, get_risk_free
from core.fmt import fmt_num, fmt_pct, fmt_price, is_missing
from core.models import CompanyProfile
from core.prices import calendar_return, slice_daily
from core.ratio_context import quote_major
from core.tech_read import build_readout
from core.technicals import indicator_frame
from ui import tech_charts, theme
from ui.widgets import caption, esc, guarded, html_block, section_header, skeleton

_CFG = {"displayModeBar": False}
LOOKBACKS = {"6M": 6, "1Y": 12, "2Y": 24}
_TONE = {"pos": (theme.GREEN, theme.UP_ARROW), "neg": (theme.RED, theme.DOWN_ARROW), "neutral": (theme.MUTED, "•")}

_READ_TITLE = ("SMA = simple moving average of dividend-adjusted closes; RSI(14) with Wilder smoothing; "
               "MACD = EMA12 − EMA26, signal = EMA9 of MACD; Bollinger = 20-day SMA ± 2 population σ, "
               "%B = (close − lower) / (upper − lower); volume = 20-day ÷ 63-day average volume; "
               "crosses: golden/death within 20 sessions, MACD/signal within 10.")

_CSS = f"""<style>
.tread {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0 6px; }}
.tread .chip {{ margin: 0; font-size: 0.78rem; padding: 2px 10px; }}
.tsum {{ color: {theme.TEXT}; font-size: 0.92rem; margin: 2px 0 8px; }}
.vkpi .kv .faint {{ display: block; white-space: normal; margin-top: 2px; line-height: 1.25; }}
</style>"""


def _d(ts: pd.Timestamp | None) -> str:
    return ts.strftime("%Y-%m-%d") if ts is not None else "N/A"


def _tile(label: str, value_html: str, note: str | None, title: str) -> str:
    """KPI tile: label, pre-escaped value markup, faint note; hover shows the formula."""
    n = f'<span class="faint">{esc(note)}</span>' if note else ""
    return (f'<div class="kv" title="{esc(title)}"><span class="kv-k">{esc(label)}</span>'
            f'<span class="kv-v">{value_html}</span>{n}</div>')


def _signed(value: float | None, text: str) -> str:
    """Green ▲ / red ▼ value markup (gain/loss only); grey when zero or missing."""
    if is_missing(value):
        return esc(text)
    return f'<span style="color:{theme.signed_color(value)}">{theme.arrow(value)} {esc(text)}</span>'


def _last_close_note(p: CompanyProfile, ind: pd.DataFrame) -> str:
    """'Indicators use the 2026-12-17 daily close ¥3,273.00 (live ¥3,314.00).': the daily bar can lag the quote."""
    closes = ind["close"].dropna()
    if closes.empty:
        return "Last daily close N/A."
    last, ts = float(closes.iloc[-1]), pd.Timestamp(closes.index[-1])
    text = f"Indicators use the {ts.strftime('%Y-%m-%d')} daily close {fmt_price(last, p.currency)}"
    live = p.price
    if not is_missing(live) and last and abs(float(live) / last - 1) >= 0.0005:
        text += f" (live price {fmt_price(live, p.currency)})"
    return text + "."


def render(profile: CompanyProfile) -> None:
    """Fetch daily history, benchmark, risk-free rate and Yahoo beta, then draw the section fragment."""
    section_header("technicals", "Technicals & risk")
    sym = profile.symbol
    holder = st.empty()
    holder.markdown(skeleton(520), unsafe_allow_html=True)
    with st.spinner(f"Loading technicals for {sym}…"):
        hist = get_history(sym, "max", "1d")
        is_bench = sym == BENCHMARK
        bench = None if is_bench else get_history(BENCHMARK, "max", "1d")
        rf = get_risk_free()
        info = get_info(sym)
    holder.empty()
    df = hist.value.df if hist.ok and hist.value is not None else pd.DataFrame()
    if df.empty or df["close"].dropna().size < 2:
        why = f" ({hist.error})" if hist.error else ""
        html_block(f'<div class="card muted">No daily price history for {esc(sym)}{esc(why)}: '
                   "technical indicators and risk metrics are unavailable.</div>")
        return
    if is_bench:
        bench_close = df["close"]
    else:
        bench_close = bench.value.df["close"] if bench is not None and bench.ok and bench.value else None
    raw = info.value or {}
    y_beta, y_basis = raw.get("beta"), "5y monthly"
    if is_missing(y_beta) and not is_missing(raw.get("beta3Year")):
        y_beta, y_basis = raw.get("beta3Year"), "3y"
    _body(profile, df, bench_close, rf.value, None if is_missing(y_beta) else float(y_beta), y_basis)


@st.fragment
def _body(profile: CompanyProfile, df: pd.DataFrame, bench_close: pd.Series | None, rf: float | None,
          yahoo_beta: float | None, yahoo_basis: str) -> None:
    guarded("Technicals", _draw, profile, df, bench_close, rf, yahoo_beta, yahoo_basis)


def _draw(profile: CompanyProfile, df: pd.DataFrame, bench_close: pd.Series | None, rf: float | None,
          yahoo_beta: float | None, yahoo_basis: str) -> None:
    sym, ccy = profile.symbol, profile.currency
    html_block(_CSS)
    ind = indicator_frame(df)
    ro = build_readout(df, ind)
    chips = "".join(f'<span class="chip" style="color:{_TONE[t][0]};border-color:{_TONE[t][0]}">'
                    f'{_TONE[t][1]} {esc(text)}</span>' for text, t in ro.items)
    html_block(f'<div class="tsum">{esc(ro.summary)} <span class="faint">{esc(_last_close_note(profile, ind))}'
               '</span></div>'
               f'<div class="tread" title="{esc(_READ_TITLE)}">{chips}</div>')

    lb = st.radio("Indicator lookback", list(LOOKBACKS), index=0, horizontal=True, key=f"tech_lb::{sym}",
                  label_visibility="collapsed") or "6M"
    view = slice_daily(ind, LOOKBACKS[lb])
    st.plotly_chart(tech_charts.indicators_figure(view, symbol=sym, currency=ccy, lookback=lb),
                    width="stretch", config=_CFG)
    caption(f"Latest: {ro.summary} Shaded band = Bollinger (20-day SMA ± 2 population σ); RSI guides at 70/30; "
            "MACD histogram ▲ green when MACD is above its signal, ▼ red when below. Indicators use the full "
            "daily history, then the view is sliced.")

    html_block('<div class="sub-h">Risk</div>')
    win = st.radio("Risk window", list(risk.RISK_WINDOWS), index=list(risk.RISK_WINDOWS).index(risk.DEFAULT_WINDOW),
                   horizontal=True, key=f"risk_win::{sym}", label_visibility="collapsed") or risk.DEFAULT_WINDOW
    rep = risk.compute_risk(df["close"], bench_close, win, rf)
    _tiles(rep, yahoo_beta, yahoo_basis, df["close"])
    if rep.short_history:
        html_block(f'<div class="warn">⚠ Only {rep.n_returns} trading days of history ({esc(_d(rep.start))} → '
                   f'{esc(_d(rep.end))}), shorter than the {esc(win)} window: metrics use all available data.</div>')
    rf_txt = f"{fmt_pct(rep.rf, 2)}{' (assumed; live 10Y unavailable)' if rep.rf_assumed else ''}"
    major = (quote_major(ccy)[0] or ccy or "").upper()
    fx = (f" {esc(sym)} is quoted in {esc(ccy)}, so its beta also reflects {esc(major)}/USD moves."
          if major and major != "USD" else "")
    html_block(f'<div class="faint">Assumptions: dividend-adjusted daily closes; 252 trading days a year; '
               f"risk-free rate = today's US 10-year yield ({esc(rf_txt)}) applied to the whole window; beta from "
               f"weekly (Friday-close) simple returns vs the S&amp;P 500, each in its own quote currency.{fx} "
               "Past volatility and drawdowns do not predict future ones.</div>")
    _risk_charts(profile, df, bench_close, rep)


def _tiles(rep: risk.RiskReport, yahoo_beta: float | None, yahoo_basis: str, close: pd.Series) -> None:
    b, dd = rep.beta, rep.drawdown
    y_txt = f"Yahoo {yahoo_basis}: {fmt_num(yahoo_beta, 2)}" if yahoo_beta is not None else "Yahoo beta N/A"
    b_note = f"{y_txt}" + (f" · {b.note}" if b.note else "")
    b_title = (f"beta = cov(weekly r_stock, weekly r_S&P 500) / var(weekly r_S&P 500), ddof=1; {b.weeks} weeks "
               f"in the {rep.window} window; correlation {fmt_num(b.corr, 2)}, R² {fmt_num(b.r2, 2)}. "
               "Weeks aligned by calendar week (Friday label).")
    vol_title = f"σ(daily simple returns, ddof=1) × √252 over {rep.n_returns} returns ({_d(rep.start)} → {_d(rep.end)})"
    if dd.max_dd is not None and dd.max_dd < 0:
        dd_val = _signed(dd.max_dd, fmt_pct(dd.max_dd, 1))
        rec = f"recovered {_d(dd.recovery_date)}" if dd.recovery_date is not None else "not yet recovered"
        dd_note = f"peak {_d(dd.peak_date)} → trough {_d(dd.trough_date)}; {rec}"
    else:
        dd_val, dd_note = esc(fmt_pct(dd.max_dd, 1)), dd.note
    dd_title = "max over the window of close / running peak close − 1 (dividend-adjusted closes)"
    sh_title = (f"Sharpe = (mean daily return × 252 − rf) / annualized volatility; rf = {fmt_pct(rep.rf, 2)} "
                f"(US 10Y today{', assumed' if rep.rf_assumed else ''}) for the whole window")
    ret_title = (f"CAGR = (last close / first close)^(365.25 / calendar days) − 1, dividend-adjusted "
                 f"({_d(rep.start)} → {_d(rep.end)})")
    if rep.window == "1Y":   # one 1-year return everywhere: the price chart's calendar 1Y (also summary, compare)
        r1 = calendar_return(close)
        ret_tile = _tile("1-year return (calendar 1Y)", _signed(r1, fmt_pct(r1, 1, signed=True)),
                         None if r1 is not None else "history shorter than one calendar year",
                         "last close ÷ first close on/after the same date a year earlier − 1, dividend-adjusted "
                         "(the price chart's 1Y range)")
    else:
        ret_tile = _tile("Annualized return", _signed(rep.ann_return.value,
                                                      fmt_pct(rep.ann_return.value, 1, signed=True)),
                         rep.ann_return.note, ret_title)
    tiles = [
        _tile(f"Beta vs S&P 500 ({rep.window})", esc(fmt_num(b.beta, 2)), b_note, b_title),
        _tile("Annualized volatility", esc(fmt_pct(rep.volatility.value, 1)), rep.volatility.note, vol_title),
        _tile("Max drawdown", dd_val, dd_note, dd_title),
        _tile("Sharpe ratio", esc(fmt_num(rep.sharpe.value, 2)), rep.sharpe.note, sh_title),
        ret_tile,
    ]
    html_block(f'<div class="vkpi">{"".join(tiles)}</div>')


def _risk_charts(p: CompanyProfile, df: pd.DataFrame, bench_close: pd.Series | None, rep: risk.RiskReport) -> None:
    dd = rep.drawdown
    c1, c2 = st.columns(2)
    with c1:
        if dd.series.empty:
            html_block('<div class="card muted">Drawdown chart N/A (not enough history).</div>')
        else:
            st.plotly_chart(tech_charts.drawdown_figure(dd.series, trough=dd.trough_date, max_dd=dd.max_dd,
                                                        symbol=p.symbol, window=rep.window),
                            width="stretch", config=_CFG)
            caption(_dd_caption(dd, rep.window))
    with c2:
        vol = risk.rolling_volatility(df["close"]).dropna()
        vol = vol[vol.index >= rep.start] if rep.start is not None else vol
        if vol.empty:
            html_block('<div class="card muted">Rolling 1-year volatility needs more than 252 trading days '
                       "of history.</div>")
            return
        bvol = None
        if bench_close is not None and p.symbol != BENCHMARK:
            bvol = risk.rolling_volatility(bench_close).dropna()
            bvol = bvol[bvol.index >= vol.index[0]]
        st.plotly_chart(tech_charts.rolling_vol_figure(vol, bvol, symbol=p.symbol, window=rep.window),
                        width="stretch", config=_CFG)
        tail = (f" vs {fmt_pct(float(bvol.iloc[-1]), 1)} for the S&P 500"
                if bvol is not None and not bvol.empty else "")
        caption(f"Trailing 1-year volatility is {fmt_pct(float(vol.iloc[-1]), 1)} now{tail}; "
                f"it ranged {fmt_pct(float(vol.min()), 1)}–{fmt_pct(float(vol.max()), 1)} over the window.")


def _dd_caption(dd: risk.DrawdownStats, window: str) -> str:
    if dd.max_dd is None or dd.max_dd >= 0:
        return f"No decline from a prior high within the {window} window."
    text = (f"Deepest fall in the {window} window: ▼ {fmt_pct(abs(dd.max_dd), 1)} from the {_d(dd.peak_date)} "
            f"peak to the {_d(dd.trough_date)} trough; ")
    if dd.recovery_date is not None:
        return text + f"the price regained that peak on {_d(dd.recovery_date)}."
    now = float(dd.series.iloc[-1])
    return text + f"not yet recovered (latest close {fmt_pct(abs(now), 1)} below that peak)."
