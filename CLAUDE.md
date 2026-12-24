# Equity Research Terminal — working notes for Claude

Spec: `docs/SPEC.md` (read only the sections your phase needs). Progress/next step: `docs/PROGRESS.md`.
yfinance quirks: `docs/DATA_NOTES.md` (read before touching core/data*.py, normalize.py, statements.py or ratios).

## Stack
Python 3.12 venv in `.venv/`, Streamlit 1.68, pandas 3.1, numpy 2.5, Plotly 7.2, yfinance 1.9.0 (pinned in requirements.txt).

## Commands (PowerShell, from repo root)
- Run app: `.\.venv\Scripts\python -m streamlit run app.py` (preview config name: `terminal`, port 8501)
- Tests: `.\.venv\Scripts\python -m pytest -q` (offline; never hit the network in tests). `pytest.ini` sets `testpaths = tests`, so scratch/ scripts named `*_test.py` (live Playwright checks that edit data/watchlist.json) are never collected.
- Lint: `.\.venv\Scripts\ruff check core ui app.py tests --select F,E9,B --line-length 120`
- Live smoke scripts go in `scratch/` (git-ignored); set `$env:PYTHONPATH="."` and `$env:PYTHONIOENCODING="utf-8"`.

## Folder map
- `app.py` layout only: sidebar watchlist; macro bar → Tear sheet/Compare switch (`?view=compare`) → search → sticky nav → sections → footer. `SECTIONS` drives the nav; the summary slot (after price) is filled last so its inputs are cache hits. `_safe(anchor, fn, *args)` is the per-section error boundary (a muted card instead of a traceback); `@st.fragment` bodies (valuation, technicals, summary) guard themselves with `widgets.guarded` because fragment-only reruns bypass `_safe`.
- `core/` pure logic, no UI: `fetch.py` (retry/backoff/timeout → FetchResult), `prefetch.py` (background warm-up of one ticker's cached data in worker threads, so sections find cache hits), `data.py` + `data_fin.py` + `data_events.py` + `data_watch.py` (ONLY places that import yfinance; data_watch = one batched `yf.download` for watchlist rows; st.cache_data; data_fin = statements, dividends, unadjusted closes, FX, peers; data_events = raw earnings/ownership/news/analyst bundles), `yf_session.py` (shared session, exceptions, two raw Yahoo requests), `normalize.py` (raw → models), `models.py` (dataclasses incl. Financials, Ratio), `prices.py`, `fmt.py` (1.2B / 12.4% / N/A).
- Technicals/events: `technicals.py` (SMA, RSI, MACD, Bollinger, volume trend) + `risk.py` (windows, vol, Sharpe, drawdown, weekly beta) + `tech_read.py` (read-out chips); `earnings.py`, `ownership.py` (holders, insider classification), `news.py` (parse, relevance, keyword sentiment), `analyst.py` (distribution, targets, rating changes).
- Ratios: `statements.py` (clean frames oldest→newest, `row(df, key)` aliases, TTM sum, CAGR, YoY tables) → `ratio_context.py` (TTM/latest-BS/averages, FX + GBp, ADR share factor, FY market caps) → `ratios.py` (valuation/profitability/health/efficiency) + `ratios_extra.py` (growth, dividends, `attach_peers`) ; `peers.py` (Yahoo-basis peer metrics, median, verdict); `fundamentals.py` (`load_fundamentals(profile)` orchestrates all of it); `trends.py` (FY+TTM trend frame, cash bridge).
- Valuation: `dcf.py` (pure FCFF math, WACC, scenarios; constants/clamps at top) + `dcf_grid.py` (sensitivity grids, `steps`) ← `dcf_inputs.py` (`build_setup(ctx, info, rf)`: defaults + provenance + FCFF derivation) ; `comps.py` (peer stats, implied prices) ; `football.py` (ranges) ; `valuation.py` (glue: subject metrics, exit multiple, DCF range). `data.get_risk_free()` (^TNX from the macro cache), `data_fin.get_peer_snapshot()` (manually added peers).
- Phase 5: `summary_data.py` (`gather(profile, fund)` → one compact JSON-safe metrics dict, never raises; event metrics + `r4`/`px` rounding in `summary_events.py`) → `summary.py` (THRESHOLDS, `rule_based`) + `summary_rules.py` (section builders) ; `summary_ai.py` (MODEL constant, key from `ANTHROPIC_API_KEY`/secrets, cached per ticker/day) ; `watchlist.py` (JSON entries {symbol,name,currency} in `data/watchlist.json`, `parse`/`loads`/`dumps`, `parse_download`) ; `watch_store.py` (`GistStore`: the list in a secret GitHub gist when secrets `[watchlist] github_token` is set; `passcode` makes it view-only until unlocked; `ui/owner.is_owner()` also gates the paid Claude-mode summary; every edit re-reads the stored list first) ; `compare.py` (Yahoo-basis METRICS, best/worst, SCORE_ANCHORS, `perf_frame`).
- `ui/`: `theme.py` (palette, Plotly template "terminal", APP_CSS), `charts.py` (price figure), `fin_charts.py` (growth bars, margins, donut, waterfall), `stmt_table.py`, `val_charts.py` (bridge, FCF bars, heatmap, comps bars, football field), `dcf_tables.py`, `tech_charts.py`, `event_charts.py`, `analyst_charts.py`, `widgets.py` (HTML snippets, sparkline, badge), `compare_charts.py` (rebased lines, radar), `sections/*.py` (one `render()` per tear-sheet section; Phase 4 sections take only `profile` and fetch their own data).
- `tests/` pytest, fixtures are hand-built dicts/DataFrames shaped like real yfinance output.

## Conventions
- Public data functions return `FetchResult(value, error)` and never raise. Transient failures raise `DataUnavailable` *inside* the cached function so they are not cached. An *empty* answer may be an error yfinance hid, so it goes to a `fetch.BriefCache` (3 min), not the 1-hour cache.
- TTL: prices 300 s, fundamentals/search/news 3600 s. Partial bundles (some statements/event parts failed) raise `PartialData` inside the cached fn and come back uncached as `FetchResult(value=partial, error="partial: …")`.
- yfinance runs on ONE shared curl session (`data.ensure_shared_session`, DNS/TLS cache; per-thread handles stalled 2–8 s). Pass `session=yf_session()` to `yf.download` (session=None resets yfinance's singleton). Worker threads may call cached data fns but never `st.*` elements.
- `_info_cached` (not st-cached itself): valid full info is cached 1 h (`_full_info_cached`); when Yahoo answers empty (it does this to cloud IPs), chart-metadata basics + an estimated market cap (latest share count × price) come from `core/info_fallback.py` for THIN_RETRY_S, then the full info is asked again. `profile.basic_only` / `market_cap_estimated` drive the header notes. Basics-only with unknown reporting currency → no statements/ratios (never guess the currency). Profiles are built from the cached info each time; `fetched_at` is when Yahoo answered.
- Search (`ui/sections/search.py`): search-as-you-type in an `@st.fragment` (`text_input(live="400ms", type="search")`); suggestions are buttons (name, then ticker), best match first via `best_match_index`; a tap sets `?t=` and reruns the app; the loaded ticker always comes from the URL. "Open XYZ as typed" only when no hit is relevant. Streamlit button inner div needs `justify-content ... !important` to left-align. CRYPTOCURRENCY/CURRENCY/FUTURE are `is_fund`-like (no statements).
- Anthropic key: env `ANTHROPIC_API_KEY`, then `.env`, then `st.secrets` (`summary_ai.api_key`). Never log it.
- Public app, one process for all visitors: every `st.cache_data` needs `max_entries`; anything from a visitor or link goes through `normalize.clean_symbol`; all text in HTML through `esc` (also strips line breaks); edits and paid calls behind `ui/owner.is_owner()` (fails closed: secrets without a passcode = view-only; passcodes under 12 characters pause app-wide after 10 wrong tries).
- DCF: use `Result.meaningful` before quoting a fair value. Yahoo multiples mixing currencies are None (`yahoo_metrics`).
- Percentages are stored as fractions (0.012) and formatted at the edge with `fmt_pct`.
- Missing value = `None` → UI shows "N/A" + a small `.faint` note. Never crash on a missing field.
- Every chart: title, axis units, one-line takeaway via `widgets.caption()`. Derived numbers get a hover `title=` with the formula/source.
- `CompanyProfile.is_fund` is True for funds, indices AND non-company types (crypto, currencies, futures: `normalize.NON_COMPANY_TYPES`); word the 'does not apply' cards with `normalize.no_statements_reason` / `quote_type_label`, never the raw quoteType.
- One 1-year return everywhere: `prices.calendar_return` (the price chart's calendar 1Y), used by the summary, compare and the technicals 1Y tile. Growth/YoY: `trends.period_change` rules (|x| > GROWTH_PCT_CAP = n/m, < FLAT_PCT = flat and neutral).
- Currency shown wherever a price appears (`fmt_price(v, currency)`; sub-units print as "GBp 545.50"); market caps use the major unit (`quote_major`). Funds use net assets instead of market cap.
- Files under ~300 lines; type hints + docstrings on core functions.
- Ratios: computed from statements (TTM flows, latest BS, avg of latest + year-ago BS), never Yahoo's; valuation = market cap ÷ statement totals in the financial currency. n/m (negative base) → value None + note. Banks/insurers → `NM_BANK` note.
- Peer badges: subject value vs median of ≥3 peers' Yahoo `info` metrics (`peers.yahoo_metrics`); growth compares Yahoo MRQ for both (`peer_basis="yahoo"`); `"none"` = median shown, no verdict. Within ±5% = in line.
- Statement tables: only `stmt_table.GROWTH_ROWS` get green ▲/red ▼; other rows show a grey +/− with no arrow. Loss (negative) bars are always red.

## Color rules (strict; constants in ui/theme.py)
- GREEN (#2EBD85) only for gain/growth/beat/buy; RED (#F6465D) only for loss/decline/miss/sell.
- Neutral series: BLUE, AMBER, GRAY, VIOLET. Volume bars are neutral gray. Never color neutral data green/red.
- Always pair sign colors with ▲/▼ (`theme.arrow`, `widgets.change_span`) for color-blind readability.
- Macro bar follows "green up / red down" for every instrument (incl. VIX, yields); 10Y change shown in bp.

## Streamlit gotchas found
- Sticky elements: use `st.container(key=...)` and make its wrapper sticky via `div:has(> .st-key-...)`.
- Plotly ignores tz offsets: plot exchange-local naive times (`charts._local_naive`) and hide gaps with rangebreaks.
- Selectbox keyed by query (`pick::<query>`) so a new search resets the choice.
- Expanders lose their open state if the label changes: keep labels constant (put toggled info inside).
- Number inputs: round min/max to the display grid and clamp the default into them, or Streamlit raises.
- Resetting inputs: put a counter in the widget keys and bump it in an `on_click` callback (deleting keys does not refresh the browser).
- Valuation and technicals are each one `@st.fragment`: edits/radios rerun only that section.
- Plotly legends: put them in their own band between title and plot (top margin) or they collide with lines; data-colored traces (beat/miss bars) need dummy legend keys.
- Ratio cards are fixed column stacks (`ratios.LAYOUT_3` / `LAYOUT_2`, pairs chosen so heights balance) inside a container query on `.rwrap` (3 stacks at ≥1200 px section width, 2 below, 1 under 580 px); each `.rgroup` card is itself a container (`rcard`) so rows reflow when it is narrow.
