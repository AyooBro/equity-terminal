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
- Bad key: prints a 404, returns None (no exception). Threaded `.info` calls used to be slower than sequential ones; the cause was each thread's curl handle resolving DNS at the same time (2-8 s stalls on Windows), not rate limiting. The shared CurlShare session (`core.data.yf_session`, DNS + TLS cache) removes it, so parallel fetches are fine.
- Ticker.dividends: split-adjusted, tz-aware; empty object-dtype Series when none.

# Phase 4 — earnings, ownership, news, analysts (data-explorer, 2026-12-18)
Fetched in `core/data_events.py` (raw bundles). ETF/index/bad ticker → `{}`, `None` or empty (0,0) frames plus a 404 printed by yfinance (logger silenced), never an exception.

## Earnings
- `calendar` dict: 'Earnings Date' = list[date] (1, or 2 for a range), 'Is Earnings Date Estimate', 'Earnings High/Low/Average' (EPS, financialCurrency; None for 7203.T), 'Revenue High/Low/Average'.
- `get_earnings_dates(limit≤100)` → None for funds. Cols 'EPS Estimate', 'Reported EPS', 'Surprise(%)' (**percent**, 5.8 = 5.8%). Index America/New_York for every exchange, newest first; row 0 = upcoming (NaN reported). Convert to exchange tz before taking the date (7203.T 23:00 NY = next day). Duplicate dates (CRWV), NaN reported with a surprise (BP.L 2020).
- `earnings_history`: always 4 rows oldest first, `surprisePercent` is a **fraction**. Never mix the two units.
- Estimates (`earnings_estimate`, `revenue_estimate`) are in the reporting currency (BP.L USD vs GBp quote).

## Ownership / insiders (one quoteSummary fetch feeds all)
- `major_holders` (4,1) col `Value`: insidersPercentHeld / institutionsPercentHeld / institutionsFloatPercentHeld (fractions), institutionsCount (float).
- `institutional_holders` / `mutualfund_holders` ≤10 rows: Date Reported, Holder, pctHeld (fraction), Shares, Value (= Shares × last price in QUOTE currency, GBp for BP.L), pctChange. Non-US institutional lists are junk (BP.L 3 rows, 7203.T pct 0).
- `insider_transactions` ≤150 rows newest first; column order varies (select by name); Shares always positive; `Transaction` and `URL` always ''. Direction only from `Text`: "Sale at price…", "Sold…", "Bought…", "Purchase at price…", "Buy Back…", "Stock Award(Grant)…", "Stock Gift…", "Conversion of Exercise…", "Exercise of Option…"; '' on ~28% of rows (Value NaN exactly then). BP.L Text prices don't match the GBp quote (value unreliable); 7203.T rows stale.
- `insider_purchases` uses nullable dtypes (pd.NA) and is empty/zero for non-US (not fetched by the app).

## News
- `get_news(count, tab="news")` → list of `{'id','content':{title, summary, pubDate ISO 'Z', provider.displayName, clickThroughUrl|None, canonicalUrl, contentType STORY|VIDEO}}`. NOT sorted (pinned old item first). Non-US tickers get the parent's English news; funds/indices get news; bad ticker [].

## Analysts
- `recommendations` (4,6): period '0m','-1m','-2m','-3m' + strongBuy…strongSell. Empty for funds.
- `upgrades_downgrades`: GradeDate index newest first; Firm, ToGrade, FromGrade, Action (main/reit/up/down/init), priceTargetAction, currentPriceTarget, priorPriceTarget (0.0 = missing). **US only** (BP.L, 7203.T empty).
- `analyst_price_targets` dict current/high/low/mean/median = info target*Price, in the QUOTE currency (BP.L pence). Targets need not bracket the price.
