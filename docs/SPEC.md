# PROJECT 1: Equity Research Terminal (Streamlit)

## 0. How to work (read first, applies to every session)
You are building this end to end. Do the work yourself; don't hand me manual steps. If something is ambiguous and the answer would change the design, ask me once, otherwise decide, note the decision in the README, and keep going.

**This project is too big for one context window. Work in short sessions, one phase each, and protect your context:**
- This file is the spec and lives at `docs/SPEC.md`. Never paste it back or re-read all of it. Read only the sections your current phase needs (each phase in section 10 lists them).
- Keep `CLAUDE.md` (under 60 lines) with: stack, folder map, color rules, commands to run/test, and the conventions you chose. Keep `docs/PROGRESS.md` with: phases done, decisions made, known issues, exact next step. Update both at the end of every phase, so a fresh session can resume from them alone.
- Never print large outputs. For DataFrames, API responses and logs, show `.head()`, column names, shapes, or the first and last ~20 lines. Save big dumps to `scratch/` and inspect only what you need.
- Write small files (under ~300 lines each). Prefer targeted edits over rewriting whole files. Don't re-read files you just wrote.
- Use subagents for self-contained jobs whose output I only need summarized, so the noisy work stays out of the main context:
  1. **Data explorer:** inspect what yfinance actually returns for a given ticker (field names, missing values, odd shapes) and report a compact schema plus gotchas.
  2. **Test writer:** write pytest tests for a finished module, run them, and report only pass/fail and fixes needed.
  3. **Independent verifier:** recompute key numbers (ratios, DCF, WACC, indicators) separately from the code under test, and report mismatches only.
  4. **Visual reviewer:** run the app, take screenshots of the sections built so far, and report layout or color-rule problems as a short list.
  Give each subagent a precise brief and ask for a summary under 300 words.
- Stop at the end of each phase: run the app and tests, check the result yourself, update `CLAUDE.md` and `docs/PROGRESS.md`, commit to git, and give me a short brief (built, works, doesn't work, next step). Then tell me to run `/clear` and paste the next phase prompt. Do not continue into the next phase in the same session.

## 1. Goal
A single-page equity research terminal. I type a ticker or company name, press Enter, and one scrollable tear-sheet appears with everything needed to research that company: live data, price charts, valuation (DCF + comps), key ratios, financial trends, technicals and risk, news, earnings/insider/institutional data, and an analyst-style summary.

It's a portfolio piece (I'll put it on GitHub and deploy it), and I'll also use it for real research. So it must be correct, robust, and look professional. Educational tool, not financial advice; show a short disclaimer in the footer.

## 2. Stack and constraints
- Python 3.11+, Streamlit, pandas, numpy, Plotly (all charts), yfinance for all market data. No paid APIs required.
- Optional: Anthropic API for the AI summary, read from the `ANTHROPIC_API_KEY` environment variable or Streamlit secrets. Never hardcode keys. Model name goes in a config constant, not scattered in code.
- Pin dependency versions in `requirements.txt`. Pin yfinance explicitly.
- Clean structure:
  ```
  app.py                  # Streamlit entry, layout only
  core/data.py            # all yfinance access, caching, normalization
  core/ratios.py          # ratio calculations
  core/dcf.py             # DCF engine (pure functions, no Streamlit)
  core/comps.py           # peer selection + multiples
  core/technicals.py      # indicators + risk metrics
  core/summary.py         # rule-based + Claude-API summaries
  ui/charts.py            # every Plotly figure
  ui/theme.py             # colors, Plotly template, CSS
  ui/sections/*.py        # one file per tear-sheet section
  tests/                  # pytest
  .streamlit/config.toml  # dark theme
  README.md
  ```
- Business logic must be separate from UI so it can be tested.

## 3. Data layer (most likely place for bugs, be careful)
- yfinance is unofficial and flaky. Wrap every call: retries with backoff, timeouts, and graceful degradation. A missing field must never crash the app; show "N/A" and a small note.
- Cache with `st.cache_data` (prices: 5 min TTL; fundamentals/news: 1 hour). Show a "Data as of <timestamp>" label.
- Normalize everything into clean DataFrames/dataclasses in `core/data.py`. The UI never calls yfinance directly.
- Ticker search: accept a ticker or a company name (use yfinance search), show a dropdown of matches, handle invalid tickers with a friendly message.
- Handle edge cases: ETFs/indices (hide DCF and statements, say why), banks/insurers (DCF not meaningful, show a clear warning), negative earnings, negative FCF, recent IPOs with short history, non-USD currencies (label currency everywhere), missing analyst data.

## 4. Tear-sheet sections (in this order, scrolling page, with a sticky section nav)
1. **Macro bar (top):** S&P 500, Nasdaq, VIX, US 10-year yield, dollar index, each with last value and daily % change (green up / red down).
2. **Header card:** name, ticker, exchange, sector/industry, price, daily change, market cap, 52-week range bar, and a one-line business description.
3. **Price chart:** candlestick (default) or line toggle, volume bars underneath, range buttons (1D 5D 1M 6M YTD 1Y 5Y Max), toggleable SMA 50/200, optional comparison overlay vs S&P 500 (rebased to 100).
4. **Analyst-style summary:** see section 7.
5. **Key ratios dashboard:** grouped cards for Valuation (P/E, forward P/E, PEG, P/S, P/B, EV/EBITDA, EV/Sales), Profitability (gross/operating/net margin, ROE, ROIC, ROA), Growth (revenue, EPS, FCF growth, YoY and 3/5-yr CAGR), Financial health (current ratio, quick ratio, debt/equity, net debt/EBITDA, interest coverage), Efficiency, and Dividends (yield, payout, 5-yr growth). Each ratio shows the value, a mini sparkline of its history where available, and a small badge comparing to the peer median (better/worse).
6. **Financials and trends:** 5 years of revenue, net income, FCF, margins as bar/line charts (growth bars green, decline bars red). Expandable full income statement, balance sheet and cash flow tables with YoY % columns. A pie/donut for capital structure (debt vs equity) and cash flow composition (operating / investing / financing).
7. **Valuation:**
   - **DCF** (section 5)
   - **Comps** (section 6)
   - **Football field chart** summarizing fair-value ranges from DCF, comps (P/E, EV/EBITDA, P/S), analyst targets and the 52-week range, with the current price drawn as a vertical line.
8. **Technicals and risk:** RSI, MACD, Bollinger bands, volume trend; beta, annualized volatility, max drawdown, Sharpe (clearly state the assumptions), and a drawdown chart (red area). Short plain-English read-out ("trading above 200-day average, RSI neutral").
9. **Earnings, insiders, institutions:** next earnings date, EPS actual vs estimate history (bar chart: green beat, red miss), major institutional holders and ownership split as a pie/donut, recent insider transactions (buys green, sells red).
10. **News:** latest headlines with source and time, each with a simple sentiment tag (keyword-based and clearly labeled as approximate), links open in a new tab.
11. **Analyst consensus:** recommendation distribution (stacked bar or donut), price target low/mean/high vs current price.
12. **Footer:** data source, timestamp, disclaimer.

## 5. DCF engine (`core/dcf.py`, pure functions, fully unit-tested)
- Method: unlevered free cash flow (FCFF), explicit 5-year projection + terminal value, discounted to present, equity bridge to per-share value.
- Starting point: last-twelve-month / latest-annual FCFF derived from the statements (EBIT × (1 – tax) + D&A – capex – change in NWC). Show the derivation.
- Default assumptions computed from the company's own history (revenue CAGR, margin trend), then clamped to sane ranges and tapering toward terminal growth over the 5 years. Show where each default came from.
- WACC from CAPM: risk-free = current US 10-year yield, equity risk premium default 5.0%, beta from data (clamped 0.6–2.0), cost of debt from interest expense / debt, tax rate from effective rate (clamped), weights from market cap and debt. Show the WACC build-up.
- Terminal value: Gordon growth (default 2.5%, hard cap below risk-free) with an exit-multiple cross-check. Show terminal value as % of total value and warn if over 75%.
- **Editable assumptions** in the UI (sliders/number inputs): revenue growth per year, operating margin, tax rate, capex % of sales, WACC, terminal growth. The model recalculates instantly.
- **Scenarios:** Bear / Base / Bull presets with a toggle.
- **Outputs:** fair value per share, upside/downside vs current price (green/red), a verdict label (undervalued / fairly valued / overvalued with a margin-of-safety band).
- **Charts:** (a) waterfall bridge from PV of cash flows + PV of terminal value to enterprise value to equity value; (b) projected FCF bars; (c) **sensitivity heatmap** of fair value across WACC vs terminal growth, with cells green where above current price and red where below; (d) a second sensitivity table for revenue growth vs operating margin.
- Be honest: show a visible "model limitations" note (garbage-in/garbage-out, sensitive to terminal assumptions).

## 6. Comps (`core/comps.py`)
- Auto-select 5–8 peers by sector/industry and similar market cap (use yfinance's data; allow me to add/remove peers manually with a multiselect).
- Table of P/E, forward P/E, EV/EBITDA, EV/Sales, P/B, margins, growth, with the target highlighted and peer median/mean rows.
- Bar charts per multiple with the target emphasized and the median as a line.
- Implied valuation: apply peer median multiples to the company's metrics to get implied share price per method (feeds the football field). Exclude negative/meaningless multiples and say so.

## 7. Analyst-style summary (`core/summary.py`) with a toggle
- **Rule-based mode (default, no key needed):** deterministic text assembled from the computed metrics: business snapshot, growth, profitability, balance-sheet health, valuation vs peers and vs DCF, technical posture, key risks, and what to watch. Use clear thresholds in a config dict, not magic numbers in code.
- **Claude mode (toggle, only enabled if an API key is present):** send a compact JSON of the computed metrics (not raw dumps) to the Anthropic API with a system prompt that says: use only the supplied numbers, do not invent facts, separate facts from interpretation, include bull case / bear case / key risks, and end with a one-line "not financial advice" note. Cache the result per ticker/day. If the call fails, fall back to rule-based mode and say so.
- Label which mode produced the text.

## 8. Watchlist and compare
- Sidebar watchlist (saved locally to a JSON file, add/remove, click to load into the terminal) showing price, daily %, and a tiny sparkline per row.
- **Compare mode:** pick 2–4 tickers; show a normalized performance chart (rebased to 100), a side-by-side ratio table with the best value in each row highlighted green and the worst red, and a radar chart across valuation/growth/profitability/health scores.

## 9. Visual design (important to me)
I want visuals for anything numeric, and everything should feel natural to the eye.
- **Theme:** dark Bloomberg-style terminal. Near-black background, slightly lighter card panels, subtle borders, dense but readable layout, monospace for numbers, a clean sans-serif for text. Define the palette once in `ui/theme.py` and reuse it everywhere. Configure `.streamlit/config.toml` accordingly.
- **Color rules (strict, consistent everywhere):** green = growth/gain/positive/beat/buy, red = decline/loss/negative/miss/sell. Neutral data uses a calm blue/gray. Never use red/green for neutral series (e.g. don't color a market-cap bar green just because it's a bar). Make green/red distinguishable beyond hue alone where possible (▲/▼ arrows next to values) so it's still readable for color-blind users.
- Use a shared Plotly template: dark background, faint gridlines, no clutter, hover tooltips with formatted values, consistent fonts, and sensible number formatting (1.2B, 340M, 12.4%).
- Use the right chart for the data: candlesticks for price, bars for period-over-period changes, line for trends, donut/pie only for parts of a whole, waterfall for bridges, heatmap for sensitivities, radar for multi-factor comparison, football field for valuation ranges.
- Every chart has a clear title, units, and a one-line takeaway caption below it.
- Smooth loading: skeleton/spinner while data loads, never a blank page. Responsive for laptop screens.

## 10. Build phases (one session each; stop and brief me after each)
Sections to read per phase are in brackets. Read nothing else from this file.

1. **Skeleton + data layer** [2, 3, 9, header/price/macro parts of 4]: project structure, `CLAUDE.md`, `docs/PROGRESS.md`, git init, theme, ticker search, cached data access, header card, price chart, macro bar. Use the data-explorer subagent before writing normalization code. Tests for data normalization.
2. **Ratios + financials** [3, 4.5, 4.6, 9]: ratio engine, ratio dashboard, statement trend charts. Verifier subagent checks ratios for 2–3 known companies against hand-calculated values.
3. **Valuation** [5, 6, 4.7, 9]: DCF engine + UI + heatmaps, comps, football field. Unit tests for DCF math (known inputs → known outputs, edge cases). Verifier subagent re-derives one full DCF independently.
4. **Technicals, earnings/insiders/institutions, news, analyst consensus** [4.8–4.11, 9]. Verifier subagent checks indicators (RSI, MACD, beta, drawdown).
5. **Summary (both modes), watchlist, compare mode** [7, 8, 9].
6. **Polish, README, deploy prep** [11 and whatever needs fixing]: run the full ticker test list from section 11 using the visual-reviewer subagent, error-state review, performance pass, screenshots, README (what it is, features, screenshots, setup, how data/valuation works, limitations), `requirements.txt`, Streamlit Community Cloud deployment instructions, `.gitignore`, `.env.example`.

---

# PASTE-READY PROMPTS (for Uri; not part of the spec)

**One-time setup:** create a folder `equity-terminal`, put this file inside as `docs/SPEC.md`, open Claude Code in that folder.

**Kickoff + Phase 1 (paste into the first session):**
> Read `docs/SPEC.md` sections 0, 1 and 2 only. Then do Phase 1 from section 10, reading only the sections listed for that phase. Follow the context rules in section 0 strictly. When Phase 1 is done, stop and brief me.

**Phases 2–6 (run `/clear` first, then paste, changing N):**
> Read `CLAUDE.md` and `docs/PROGRESS.md`, then section 0 of `docs/SPEC.md`. Do Phase N from section 10, reading only the sections listed for that phase. Follow the context rules in section 0 strictly. When done, update `CLAUDE.md` and `docs/PROGRESS.md`, commit, and brief me.

**If a session gets long or starts forgetting things:** run `/compact`, or save progress to `docs/PROGRESS.md`, `/clear`, and paste the Phase N prompt again. It resumes from the files.

## 11. Quality bar / definition of done
- Test on at least these: AAPL, MSFT, NVDA, JPM (bank), a loss-making company, a recent IPO, a non-US listing, an ETF (SPY), and a nonsense ticker. None may crash the app.
- `pytest` passes. Core math (ratios, DCF, WACC, technicals) is verified against independently calculated values, not just "it runs."
- No hardcoded secrets, no unused code, type hints and docstrings on core functions.
- Every number on screen can be traced to a source field; derived numbers show their formula on hover or in an expander.
- Before declaring a phase done, run the app, look at the actual rendered output (screenshots if you can), and fix visual problems yourself.
- Final brief: what exists, what I need to do (e.g. add API key), known limitations, and suggested next improvements.
