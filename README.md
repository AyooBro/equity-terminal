# Equity Research Terminal

A single-page, Bloomberg-style equity research tear-sheet built with Streamlit, Plotly and yfinance.
Type a ticker or company name, press Enter, and get live market data, charts and analysis for that company.

> Work in progress. Phase 1 of 6 is done (data layer, macro bar, header card, price chart).
> The full README, screenshots and deployment guide come in Phase 6.

## Features so far
- **Macro bar:** S&P 500, Nasdaq, VIX, US 10-year yield (change in bp), dollar index.
- **Ticker search** by symbol or company name, with a dropdown of matches and friendly handling of invalid input.
- **Header card:** name, exchange, sector/industry, price and daily change, market cap (net assets for funds), volume, 52-week range bar, business description, and flags for funds, banks/insurers, recent IPOs and non-USD currencies.
- **Price chart:** candlestick or line, volume, ranges 1D–Max, SMA 50/200, S&P 500 comparison rebased to 100, with weekends, holidays and overnight gaps removed.
- **Key ratios dashboard:** 28 ratios in six groups (valuation, profitability, growth, financial health, efficiency, dividends), each with its formula on hover, a fiscal-year sparkline and a better/worse badge against the peer median.
- **Financials & trends:** revenue, net income and free cash flow bars (green = up vs prior period, red = down), margin trends, capital-structure and cash-flow donuts, a cash bridge, and full income statement, balance sheet and cash flow tables (annual or quarterly) with YoY columns.
- **Valuation:** a 5-year unlevered DCF with editable drivers. It has Bear/Base/Bull scenarios, the starting-FCFF derivation, a WACC build-up and a note on where each default came from. Charts: a bridge to equity value, projected cash flow, and two sensitivity heatmaps (WACC × terminal growth, growth × margin). Comps use an editable peer list, with a table, median lines and implied prices per multiple. A football field compares DCF, comps, analyst targets and the 52-week range with the current price.
- Resilient data layer: retries with backoff, timeouts, caching (prices 5 min, fundamentals 1 h), and "N/A" instead of crashes.

## Run locally
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m streamlit run app.py
```
Tests: `.\.venv\Scripts\python -m pytest -q`

## Design decisions
See `docs/PROGRESS.md` (decisions log) and `docs/DATA_NOTES.md` (yfinance quirks). Key ratio choices:
- Ratios are computed from the statements, not copied from Yahoo: trailing twelve months for income and cash-flow items, the latest balance sheet for stocks, averages of the latest and year-earlier balance sheets for returns and turnover.
- Valuation uses market cap ÷ statement totals, converted to the statements' currency. This handles ADRs (TSM), class shares (BRK-B), pence-quoted UK stocks and Canadian listings of US filers.
- Peers are the largest US-listed companies in the same Yahoo industry, topped up with sector leaders when the industry is thin. Peer medians come from Yahoo's own ratio fields, which keeps peer loading to about 2 seconds.
- Banks and insurers show "not meaningful" for EV multiples, gross margin, ROIC, liquidity, leverage-to-EBITDA, interest coverage and efficiency ratios.
- DCF: free cash flow to the firm (operating income × (1 − tax) + D&A − capex ± working capital), discounted at year end. Defaults come from the company's own history and are clamped. Revenue growth starts at the 3-year CAGR and tapers to terminal growth. Margin, capex and D&A use recent averages. WACC is built with CAPM from the live 10-year yield, a 5% equity risk premium and Yahoo beta clamped to 0.6–2.0. Terminal growth defaults to 2.5%, capped at risk-free − 0.5pp. In the terminal year capex is at least D&A.
- DCF equity value = EV − net debt (total debt incl. leases − cash & ST investments) − minority interest − preferred + equity-method investments. Per-share value = price × equity ÷ market cap, so ADRs, class shares and pence quotes need no share count.
- Banks and insurers get a warning instead of a DCF (free cash flow is meaningless for them), and their football field uses P/E, P/B and P/S. Funds get no valuation section.
- Comps implied prices apply peer 25th/median/75th-percentile multiples to the company's own TTM figures. Methods with a negative base are excluded and the reason is shown. Forward P/E is skipped when the quote and statement currencies differ, because Yahoo's forward EPS unit is ambiguous.
- Yahoo provides about 4 fiscal years, so 5-year CAGRs are usually N/A and are labelled that way. The 5-year dividend growth figure uses the full dividend history instead.

---
Data from Yahoo Finance via the unofficial `yfinance` library. **Educational tool, not financial advice.**
