# yfinance 1.9.0 — observed schema and gotchas (Phase 1 data-explorer, 2026-12-18)

## Ticker.info
- Equity: ~170–190 keys. Use `longName` → fallback `shortName.strip()`. `exchange` is a code (NMS, NYQ, TOR, JPX); `fullExchangeName` is readable.
- `quoteType`: EQUITY / ETF / INDEX / MUTUALFUND. Missing quoteType or price ⇒ treat as **not found**.
- **Bad ticker does not raise**: `.info == {'trailingPegRatio': None}`; delisted can give ~15 keys with `quoteType='NONE'`. `Ticker("")` raises ValueError.
- ETF (SPY): no sector/industry/marketCap/currentPrice/website. Use `regularMarketPrice`, not `currentPrice`.
- Daily change: `regularMarketPrice` vs `regularMarketPreviousClose` (`previousClose` can differ).
- `currency` = quote currency; `financialCurrency` = statements currency (SHOP.TO: CAD vs USD).
- Useful: `firstTradeDateMilliseconds` (IPO detection), `regularMarketTime` (epoch s), `exchangeTimezoneName`.
- `fast_info` is **deprecated** (DeprecationWarning, float32-ish prices, wrong previousClose) — do not use.
- Windows console: set `PYTHONIOENCODING=utf-8` before printing names like Nestlé.

## Ticker.history
- Columns: Open High Low Close Volume Dividends "Stock Splits". auto_adjust on by default (no Adj Close).
- Index tz-aware in exchange tz (^VIX/^TNX: America/Chicago). Intraday = regular hours only unless prepost=True.
- Invalid ticker / impossible interval ⇒ **empty DataFrame, no exception** (prints an error). Always check `.empty`.
- `history_metadata['chartPreviousClose']` is close before the *range*, not yesterday — don't use for daily %.
- Max intraday: 1m ≤ 8 days, 5m ≈ 60 days.
- Macro: ^GSPC ^IXIC ^VIX ^TNX DX-Y.NYB all work. **^TNX is in percent** (4.97 = 4.97%). Volume 0 for VIX/TNX/DXY. Today's partial row may exist for some.
- `yf.download` returns MultiIndex columns and tz-naive index — prefer Ticker.history.

## yf.Search
- `yf.Search(q, max_results, news_count=0, lists_count=0, recommended=0, include_cb=False, enable_fuzzy_query=True, timeout)` → `.quotes` (list of dicts).
- Always: symbol, shortname, exchange, exchDisp, quoteType, typeDisp, score, isYahooFinance. Sometimes: longname, sector, industry.
- Empty/garbage queries return []. Timeouts can still raise even with raise_errors=False → try/except.
- shortname truncated/padded (~31 chars). 'BRK.B' returns options; normalize class-share dots to '-'.

# Phase 2 — statements, ratio fields, peers (data-explorer, 2026-12-18)

## Statements (get_income_stmt / get_balance_sheet / get_cashflow)
- Pass `pretty=True` (default False gives CamelCase keys). Rows = Title Case line items listed BOTTOM-UP (Total Revenue near the end); cols = tz-naive period ends, newest first; float64; raw currency units in `financialCurrency`.
- Annual: 4 usable years + often a 77–99% NaN stub oldest column; quarterly: 5 real + 0–2 stub newest columns. Quarters can be missing (JPM, 7203.T): match periods by date, never by position.
- `freq="trailing"` gives one TTM column for income + cash flow (= sum of last 4 quarters); balance sheet has no TTM (raises ValueError).
- No plain "EBITDA" row for any ticker: use "Normalized EBITDA", else EBIT + "Reconciled Depreciation".
- Signs: Capital Expenditure, Cash Dividends Paid, Repurchase Of Capital Stock negative; Interest Expense positive (but can flip negative in a Toyota quarter).
- Banks (JPM): no Gross Profit, Operating Income, EBIT, Current Assets/Liabilities, Inventory, Capex; FCF == OCF (meaningless).
- AAPL: Interest Expense NaN from FY2024 on (not in TTM/quarterly) → N/A, never fall back to an old year.
- Net Debt = Total Debt − Cash And Cash Equivalents (ST investments NOT subtracted); absent for net-cash filers (SHOP, KLAR).
- KLAR: Total Revenue negative/NaN (Yahoo error) while Operating Revenue is sane → per-period fallback.
- Historical EPS / share counts ARE split-restated (NVDA FY2024 EPS 1.19): pair them with `history(auto_adjust=False)["Close"]` (split- but not dividend-adjusted).
- ETFs/indices/crypto/bad tickers: every statement is an empty (0,0) frame, no exception. Calls ~0.15–0.4 s.

## Ticker.info ratio fields (units!)
- PERCENT: `dividendYield` (0.33 = 0.33%), `fiveYearAvgDividendYield`, `debtToEquity` (84.3 = 0.84x).
- FRACTION: `trailingAnnualDividendYield`, margins, `returnOnEquity/Assets`, `revenueGrowth`/`earningsGrowth` (most-recent-quarter YoY), `payoutRatio`.
- `trailingPegRatio` always None → use `pegRatio`. Loss-makers lack trailingPE/pegRatio; forwardPE and enterpriseToEbitda can be negative.
- Banks: grossMargins/ebitdaMargins = 0.0 placeholders; no enterpriseToEbitda/currentRatio/debtToEquity.
- `marketCap` is in the quote's MAJOR unit (BP.L: GBP while price is GBp pence). ADRs: TSM marketCap correct in USD but statements count ordinary shares (5 per ADR). BRK-B: statement shares are class-A equivalents and Yahoo's priceToBook/bookValue are wrong (0.001).
- Yahoo's dividend yield for BP.L is wrong (pence/USD mix-up).

## Peers
- `yf.Industry(info["industryKey"]).top_companies`: index symbol, cols name/rating/market weight; includes the ticker itself; US-listed only; can be micro-caps (consumer-electronics: SONO, TBCH, FXHO). `yf.Sector(key).top_companies`: 50 rows, used as top-up.
- Bad key: prints a 404, returns None (no exception). Sequential `.info` calls are faster than threaded (rate limiting).
- Ticker.dividends: split-adjusted, tz-aware; empty object-dtype Series when none.
