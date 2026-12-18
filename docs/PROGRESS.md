# Progress

## Phases
- [x] **Phase 1 — Skeleton + data layer** (2026-12-18): structure, theme, dark config, ticker search (name or symbol, dropdown, friendly not-found), cached + retried yfinance access, macro bar, header card, price chart (candles/line, volume, 1D…Max, SMA 50/200, vs S&P 500 rebased), sticky section nav, footer with disclaimer. 123 offline tests pass.
- [x] **Phase 2 — Ratios + financials** (2026-12-18): ratio engine (28 ratios, 6 groups, TTM/latest-BS basis, formulas on hover, FY sparklines, peer-median badges), peer selection, financials section (revenue/net income/FCF growth bars, margins, capital-structure + cash-flow donuts, cash bridge, full statements annual/quarterly with YoY/QoQ). Verifier: 102/102 hand-calculated values match (AAPL, KO, JPM). 252 offline tests pass.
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

## Decisions (Phase 2)
- Ratios are computed from statements, not taken from Yahoo `info`: TTM flows (Yahoo `freq="trailing"` → sum of last 4 quarters incl. the latest → latest FY column only, never an older stale year), latest balance sheet (annual + quarterly merged), "average" = latest and ~1-year-earlier BS.
- Valuation = market cap ÷ statement totals in the financial currency (P/E = mcap / NI to common). Yahoo marketCap is in the quote's major unit; price sub-units (GBp, ILA, ZAc) ×0.01; FX via Yahoo pair `QUOTEFIN=X`. Robust to ADRs/class shares; Yahoo's own BRK-B P/B is wrong (0.001).
- Valuation sparklines: split- but not dividend-adjusted close at FY end × period-end shares (Yahoo restates EPS/shares for splits), rescaled by `share_factor` when Yahoo mcap ÷ (price × statement shares) is outside 0.8–1.25 (TSM 0.2, BRK-B 1500).
- EBITDA = "Normalized EBITDA" (no plain EBITDA row exists), else EBIT + D&A. EV = mcap + Total Debt − Cash & STI.
- Quick ratio = (cash & STI + total receivables) / CL and payout = TTM DPS / TTM diluted EPS (cash-based fallback), both matching Yahoo's definitions so peer badges compare like with like. D/E uses balance-sheet debt (Yahoo adds leases: AAPL 0.71 vs 0.84).
- Growth = latest FY YoY with 3y/5y CAGR in the note; 5y is usually N/A (Yahoo gives ~4 FYs; CAGR is positional, a missing year is never skipped). Dividend 5y growth uses calendar-year DPS (full history).
- Revenue: per period fall back to "Operating Revenue" when Total Revenue ≤ 0 or < Gross Profit (KLAR data error); note shown.
- Peers: Yahoo industry top companies (US-listed) minus self/other listings of the same company (SHOP.TO vs SHOP), market cap ≥ min($2B, 10% of subject), topped up from sector leaders if < 3 (AAPL's industry is micro-caps). Max 6. Medians need ≥ 3 values.
- Peer metrics come from Yahoo `info` (statements for 6 peers would be ~20 extra calls); badge = our value vs peer median, except growth which compares Yahoo MRQ YoY on both sides (shown as "peers MRQ x / this MRQ y"). No badge when our value is N/A or the company pays no dividend.
- Banks/insurers: EV multiples, gross margin, ROIC, current/quick, net debt/EBITDA, interest coverage, all efficiency ratios, FCF growth/conversion, FCF chart → "n/m for banks/insurers".
- Charts: growth bars green = up vs prior period, red = down or a loss (negative bars always red, labelled "loss/negative · narrower/wider", "turned negative/positive"); label text takes the bar color so ▲/▼ never sit on grey. Statement tables color only headline rows (`GROWTH_ROWS`); others show grey +/− without arrows. Quarterly tables show QoQ (Yahoo has only ~5 quarters).
- Ratio cards: fixed stacks balanced by row count (3 columns ≥1300 px, 2 on laptops, 1 narrow).

## Known issues / notes
- 52-week high/low in the header come from Yahoo `info` (unadjusted) while chart OHLC is dividend-adjusted, so they can differ slightly.
- Intraday tick labels under rangebreaks sometimes land on a non-trading date label (cosmetic).
- Tokyo lunch break (11:30–12:30) is not hidden on intraday charts.
- Peer medians use Yahoo's info fields, so a few ratios differ in definition from our own (EV/EBITDA: Yahoo EBITDA vs our Normalized EBITDA; D/E leases). Statement-only ratios (ROIC, interest coverage, turnover, DSO, FCF growth, dividend growth) show "no peer data".
- Peers are US-listed even for non-US subjects (7203.T gets TSLA/GM/F); Yahoo's industry lists can include odd names (e.g. ANT in Technology).
- First load of a new ticker takes ~5–7 s (statements, dividends, 10-y closes, FX, ~6–9 peer infos, all sequential); cached 1 h after that.
- Bank "revenue" and debt definitions differ from industrials (JPM debt includes funding); shown with notes.
- No "recent IPO" example verified live (KLAR/FIG/CRWV are now >1 yr old); short-history path verified with KLAR.

## Next step
Start Phase 3: read `CLAUDE.md`, this file, spec sections 5, 6, 4.7, 9. Reuse `core/fundamentals.load_fundamentals` (RatioContext has TTM flows, EV, mcap in the financial currency, tax rate inputs, FCF helpers in `core/ratios.py`) and `core.data_fin.get_peers` (PeerSet of PeerSnapshot with Yahoo metrics) for comps. Build `core/dcf.py` as pure functions with unit tests first; hide DCF for funds and warn for banks (`profile.is_financial`). Add "valuation" to `SECTIONS` in app.py.
