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
- Yahoo provides about 4 fiscal years, so 5-year CAGRs are usually N/A and are labelled that way. The 5-year dividend growth figure uses the full dividend history instead.

---
Data from Yahoo Finance via the unofficial `yfinance` library. **Educational tool, not financial advice.**
