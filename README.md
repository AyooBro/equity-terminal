# Equity Research Terminal

A single-page, Bloomberg-style equity research tear sheet built with Streamlit, Plotly and yfinance.
Start typing a company name (or a ticker), tap a suggestion, and get one scrolling page with live market data, price charts, key ratios,
financial trends, a DCF and comps valuation, technicals and risk, earnings and ownership, news, analyst consensus, and an
analyst-style summary. A sidebar watchlist and a compare mode cover several tickers at once.

![Tear sheet: header, price chart and summary](docs/screenshots/overview.png)

> **Educational tool, not financial advice.** Data comes from Yahoo Finance through the unofficial `yfinance` library and can
> be delayed, incomplete or wrong. **You use this tool entirely at your own risk and are solely responsible for any decision
> you make with it.** The software is provided "as is", with no warranty, and the author accepts no liability for any loss.
> Read the full [DISCLAIMER](DISCLAIMER.md) before using it.

## Features

| Area | What you get |
|---|---|
| **Macro bar** | S&P 500, Nasdaq, VIX, US 10-year yield (change in basis points), US dollar index. |
| **Search** | Search as you type: company name or ticker (typos tolerated), suggestions show the name then the ticker; tap one to load it. The ticker is kept in the URL (`?t=MSFT`), so links can be shared. |
| **Header card** | Price and daily change, market cap (net assets for funds), volume, 52-week range bar, business description. Flags for funds, banks/insurers, recent IPOs and non-USD currencies. |
| **Price chart** | Candles or line with volume, ranges 1D to Max, SMA 50/200, S&P 500 overlay rebased to 100. Weekends, holidays and overnight gaps are removed. |
| **Summary** | An analyst-style write-up: business snapshot, growth, profitability, balance-sheet health, valuation vs peers and vs DCF, technical posture, key risks, what to watch. **Rule-based** by default; with an API key, a **Claude** toggle writes it from the same numbers (see below). |
| **Key ratios** | 28 ratios in six groups. Each has its formula on hover, a fiscal-year sparkline, and a better/worse badge against the peer median. |
| **Financials** | Revenue, net income and free-cash-flow bars, margin trends, capital-structure and cash-flow donuts, a cash bridge, and full statements (annual or quarterly) with YoY/QoQ columns. |
| **Valuation** | Five-year FCFF DCF with editable drivers, Bear/Base/Bull scenarios, WACC build-up, two sensitivity heatmaps, comparable companies with implied prices, and a football field. |
| **Technicals & risk** | RSI, MACD, Bollinger bands and volume trend with a plain-English read-out. Beta, volatility, Sharpe ratio, max drawdown and CAGR over 1, 3 and 5 years, with drawdown and rolling-volatility charts. |
| **Earnings & owners** | Next earnings date, EPS actual vs estimate (beat/miss), ownership split, top institutional and fund holders, insider buying and selling. |
| **News** | Company-relevant headlines with an approximate keyword sentiment tag. |
| **Analysts** | Rating distribution over five months, price-target range vs price, recent upgrades and downgrades. |
| **Watchlist** | Sidebar list saved to `data/watchlist.json`, or, on the cloud, to a secret GitHub gist (see below). Each row shows price, daily % and a one-month sparkline; click a row to load it. With a passcode set, visitors can view it but only the owner can edit. |
| **Compare mode** | 2–4 tickers: performance rebased to 100, a side-by-side ratio table with the best value in each row green ▲ and the worst red ▼, and a radar of valuation, growth, profitability and health scores. |

### Screenshots

| | |
|---|---|
| ![Analyst-style summary](docs/screenshots/summary.png) | ![Key ratios](docs/screenshots/ratios.png) |
| ![Valuation: DCF, heatmaps](docs/screenshots/valuation.png) | ![Technicals and risk](docs/screenshots/technicals.png) |
| ![Compare mode](docs/screenshots/compare.png) | |

### Design rules

Dark terminal theme with monospace numbers. **Green means gain, growth, beat, buy or best; red means loss, decline, miss, sell
or worst, and nothing else.** Every green or red value also carries ▲ or ▼, so the page reads the same without color. Neutral
data uses blue, amber, gray or violet. Every chart has a title, units and a one-line takeaway. Derived numbers show their
formula and source on hover.

## Run it locally

Requires Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m streamlit run app.py
```

The app opens at http://localhost:8501. Tests (offline, no network needed):

```powershell
.\.venv\Scripts\python -m pytest -q
```

### Optional: Claude mode for the summary

The app works fully without any key. To turn on the **Claude mode** toggle in the Summary section, give it an Anthropic API
key in **one** of these places:

- an environment variable: `$env:ANTHROPIC_API_KEY = "sk-ant-..."` before `streamlit run`;
- a `.env` file in the repo root (copy `.env.example`);
- `.streamlit/secrets.toml` (copy `.streamlit/secrets.toml.example`).

`.env` and `secrets.toml` are git-ignored. Create a key in the [Claude Console](https://console.anthropic.com/); usage is billed
to your Console organization. The model is set once in `core/summary_ai.py` (`MODEL = "claude-opus-5-5"`).

## Deploy to Streamlit Community Cloud

1. Push this repository to GitHub (public or private).
2. Go to [share.streamlit.io](https://share.streamlit.io), choose **Create app → Deploy a public app from GitHub**, and pick
   the repo, branch `main` and main file `app.py`.
3. Under **Advanced settings**, choose Python **3.12**. If you want Claude mode, paste this into **Secrets**:
   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   ```
4. Click **Deploy**. Dependencies are installed from `requirements.txt`, and the theme comes from `.streamlit/config.toml`.

Notes for the cloud:

- Streamlit Community Cloud resets the app's disk on restart, so a watchlist file would be lost. To keep it, add a
  `[watchlist]` table to the app's Secrets with `github_token` (a fine-grained GitHub token whose only permission is the
  account permission "Gists: Read and write") and `passcode`. The list then lives in a secret gist named
  `equity-terminal-watchlist.json` (created on the first save) and is shared by all your devices. Visitors can see it
  but can only change it after entering the passcode. See `.streamlit/secrets.toml.example`.
- Yahoo Finance sometimes rate-limits shared cloud IP addresses. The app retries with backoff and shows "Yahoo Finance is not
  responding" instead of crashing; wait a minute and reload the page.

## How the data and the numbers work

**Data layer.** Only `core/data*.py` talk to Yahoo. Every public data function returns a `FetchResult(value, error)` and never
raises. Calls have a timeout, three retries with backoff, and Streamlit caching (prices 5 minutes; fundamentals, search and
news 1 hour). Failures are not cached, and neither are partial results. When a ticker loads, its independent requests (price
history, statements, peers, earnings, ownership, news and analysts) start in background threads, so the sections below
mostly find their data already cached.

**Ratios** are computed from the financial statements, not copied from Yahoo. Income and cash-flow items use the trailing
twelve months, balance-sheet items use the latest balance sheet, and returns and turnover use the average of the latest and
year-earlier balance sheets. Valuation multiples are market cap divided by statement totals, converted to the statements'
currency. This handles ADRs (TSM), class shares (BRK-B), pence-quoted UK stocks (BP.L) and Canadian listings of US filers.
Banks and insurers show "not meaningful" for the ratios that don't apply to them.

**Peers** are the largest US-listed companies in the same Yahoo industry, topped up with sector leaders when the industry is
thin. Peer medians come from Yahoo's own ratio fields, which keeps peer loading to a couple of seconds.

**DCF.** Free cash flow to the firm = operating income × (1 − tax) + D&A − capex − change in working capital, projected five
years and discounted at year end. Defaults come from the company's own history and are clamped: revenue growth starts at the
3-year CAGR and tapers to terminal growth; margin, capex and D&A use recent averages. WACC uses CAPM with the live 10-year
yield, a 5% equity risk premium and Yahoo's beta clamped to 0.6–2.0. Terminal growth defaults to 2.5%, capped at the risk-free
rate minus 0.5pp. Equity value = enterprise value − debt (incl. leases) + cash − minority interest − preferred stock +
equity-method investments; per-share value = price × equity value ÷ market cap. Every driver is editable, every default shows
where it came from, and the verdict uses a ±15% margin of safety. Banks and insurers get a warning instead of a DCF.

**Comps** apply the peers' 25th percentile, median and 75th percentile multiples to the company's own TTM figures. Methods with a
negative base and implausible peer outlier multiples are excluded, with the reason shown.

**Summary.** `core/summary_data.py` collects one compact set of the numbers already on the page. The rule-based mode turns
it into sentences using fixed thresholds kept in a config dict (`core/summary.py`, `THRESHOLDS`). Claude mode sends the same
compact JSON (about 2 KB, not raw data) with instructions to use only those numbers, keep facts apart from interpretation,
give a bull case, a bear case and key risks, and end with a not-financial-advice line. The answer is cached per ticker per
day. If the call fails, the page falls back to the rule-based text and says so. A label always shows which mode wrote the
text.

**Technicals.** RSI(14) uses Wilder smoothing; MACD is 12/26/9; Bollinger bands are 20-day ± 2σ. Beta is computed from weekly
returns against the S&P 500 (at least 26 weeks), and the Sharpe ratio uses the live 10-year yield as the risk-free rate.

**Verification.** The core math was checked against independently computed values: 102 hand-calculated ratios for AAPL, KO and
JPM; a full independent re-derivation of KO's DCF; and RSI, MACD, Bollinger bands, volatility, drawdown, Sharpe ratio and beta
for four tickers. The offline test suite has 745 tests.

## Limitations

- yfinance is unofficial: Yahoo can change or throttle it at any time, and some fields are missing or odd for small or
  non-US companies.
- DCF defaults are mechanical, so they can be far from the market for companies in heavy-investment years or with one-off
  earnings. The page flags a terminal value above 75% and a gap above 100% to the price. Edit the drivers.
- Peers are US-listed even for non-US companies, so cross-border multiples are not like-for-like.
- News sentiment is a keyword heuristic and is labeled approximate. The analyst consensus score is our own weighted
  average and can differ from Yahoo's.
- Insider and rating-change data are effectively US-only.
- Ratio-card peer medians use Yahoo's figures for every peer, including extreme ones (a loss-making peer with a 2,000x P/E
  pulls the median up); the comps section trims such outliers, the ratio badges do not.
- The watchlist is a single list for one owner (local JSON file, or a secret gist on the cloud; see the cloud note above).

## Project layout

```
app.py                 layout only (sidebar watchlist, macro bar, view switch, sections)
core/                  pure logic and the data layer (no UI)
ui/                    theme, charts, one module per tear-sheet section in ui/sections/
tests/                 offline pytest suite with hand-built yfinance-shaped fixtures
docs/                  SPEC.md (spec), PROGRESS.md (decisions log), DATA_NOTES.md (yfinance quirks), screenshots/
```

Design decisions are logged in `docs/PROGRESS.md`; yfinance quirks are in `docs/DATA_NOTES.md`.

## License and disclaimer

Code: [MIT License](LICENSE). Use: subject to the [DISCLAIMER](DISCLAIMER.md): not financial advice, no warranty, no
liability, and you alone are responsible for how you use it.

---
Data: Yahoo Finance via `yfinance`. **Educational tool, not financial advice.**
