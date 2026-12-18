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
