# Progress

## Phases
- [x] **Phase 1 — Skeleton + data layer** (2026-12-18): structure, theme, dark config, ticker search (name or symbol, dropdown, friendly not-found), cached + retried yfinance access, macro bar, header card, price chart (candles/line, volume, 1D…Max, SMA 50/200, vs S&P 500 rebased), sticky section nav, footer with disclaimer. 123 offline tests pass.
- [ ] Phase 2 — Ratios + financials (spec 3, 4.5, 4.6, 9)
- [ ] Phase 3 — Valuation: DCF, comps, football field (spec 5, 6, 4.7, 9)
- [ ] Phase 4 — Technicals, earnings/insiders/institutions, news, analyst consensus (spec 4.8–4.11, 9)
- [ ] Phase 5 — Summary (both modes), watchlist, compare mode (spec 7, 8, 9)
- [ ] Phase 6 — Polish, README, deploy prep (spec 11)

## Decisions (Phase 1)
- Only `Ticker.info` for metadata; `fast_info` is deprecated in yfinance 1.9 and gives wrong previousClose.
- Daily change = regularMarketPrice vs regularMarketPreviousClose (info); macro bar = last two daily closes of `history(5d)`.
- Chart ranges 6M/YTD/1Y/5Y/Max are sliced from ONE cached daily `max` history and auto-resampled (≤600 rows daily, ≤3000 weekly, else monthly). 1D/5D/1M fetch 5m/15m/60m intraday.
- SMA 50/200 always computed on daily closes; shown only on 6M+ ranges (flat lines on intraday were misleading).
- "vs S&P 500" switches the top panel to two lines rebased to 100 (aligned on calendar date for daily, UTC timestamp for intraday).
- Gaps hidden with Plotly rangebreaks: weekends, holidays (missing weekdays), overnight hours derived from the bars.
- 10-year yield (^TNX, already in percent) shows change in basis points; all macro cells use green-up/red-down.
- Banks/insurers flagged when industry starts with "Banks" or "Insurance" (so BRK-B is flagged). Funds = ETF/MUTUALFUND/INDEX.
- Recent IPO = first trade < 365 days ago. Class-share dots normalized (BRK.B → BRK-B) but not exchange suffixes (BP.L, 7203.T).
- Search shows EQUITY/ETF/INDEX/MUTUALFUND, fuzzy matching on; exact symbol match is auto-selected, else Yahoo's top hit.
- Selected ticker is stored in the URL (`?t=AAPL`) so links are shareable; default AAPL so the page is never blank.
- Volume bars are neutral gray (strict color rule), not colored by up/down day.

## Known issues / notes
- 52-week high/low in the header come from Yahoo `info` (unadjusted) while chart OHLC is dividend-adjusted, so they can differ slightly.
- Intraday tick labels under rangebreaks sometimes land on a non-trading date label (cosmetic).
- Tokyo lunch break (11:30–12:30) is not hidden on intraday charts.
- No "recent IPO" example verified live (KLAR/FIG/CRWV are now >1 yr old); short-history path verified with KLAR.

## Next step
Start Phase 2: read `CLAUDE.md`, this file, spec sections 3, 4.5, 4.6, 9. Use the data-explorer subagent on `Ticker.income_stmt / balance_sheet / cashflow` (annual + quarterly) for AAPL, JPM, SPY, a loss-maker, and a non-USD filer before writing `core/ratios.py`. Add sections to `SECTIONS` in app.py.
