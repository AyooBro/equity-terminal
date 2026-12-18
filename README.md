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
- Resilient data layer: retries with backoff, timeouts, caching (prices 5 min, fundamentals 1 h), and "N/A" instead of crashes.

## Run locally
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m streamlit run app.py
```
Tests: `.\.venv\Scripts\python -m pytest -q`

## Design decisions
See `docs/PROGRESS.md` (decisions log) and `docs/DATA_NOTES.md` (yfinance quirks).

---
Data from Yahoo Finance via the unofficial `yfinance` library. **Educational tool, not financial advice.**
