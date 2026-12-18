# Equity Research Terminal — working notes for Claude

Spec: `docs/SPEC.md` (read only the sections your phase needs). Progress/next step: `docs/PROGRESS.md`.
yfinance quirks: `docs/DATA_NOTES.md` (read before touching core/data.py or normalize.py).

## Stack
Python 3.12 venv in `.venv/`, Streamlit 1.68, pandas 3.1, numpy 2.5, Plotly 7.2, yfinance 1.9.0 (pinned in requirements.txt).

## Commands (PowerShell, from repo root)
- Run app: `.\.venv\Scripts\python -m streamlit run app.py` (preview config name: `terminal`, port 8501)
- Tests: `.\.venv\Scripts\python -m pytest -q` (offline; never hit the network in tests)
- Lint: `.\.venv\Scripts\ruff check core ui app.py tests --select F,E9,B --line-length 120`
- Live smoke scripts go in `scratch/` (git-ignored); set `$env:PYTHONPATH="."` and `$env:PYTHONIOENCODING="utf-8"`.

## Folder map
- `app.py` layout only: macro bar → search → sticky nav → sections → footer. `SECTIONS` list drives the nav.
- `core/` pure logic, no UI: `fetch.py` (retry/backoff/timeout → FetchResult), `data.py` (ONLY place that imports yfinance; st.cache_data), `normalize.py` (raw → models), `models.py` (dataclasses), `prices.py` (ranges, resample, rebase, session gaps), `technicals.py`, `fmt.py` (1.2B / 12.4% / N/A).
- `ui/`: `theme.py` (palette, Plotly template "terminal", APP_CSS), `charts.py` (every figure), `widgets.py` (HTML snippets), `sections/*.py` (one `render()` per tear-sheet section).
- `tests/` pytest, fixtures are hand-built dicts/DataFrames shaped like real yfinance output.

## Conventions
- Public data functions return `FetchResult(value, error)` and never raise. Transient failures raise `DataUnavailable` *inside* the cached function so they are not cached; "not found" (None) is cached.
- TTL: prices 300 s, fundamentals/search/news 3600 s.
- Percentages are stored as fractions (0.012) and formatted at the edge with `fmt_pct`.
- Missing value = `None` → UI shows "N/A" + a small `.faint` note. Never crash on a missing field.
- Every chart: title, axis units, one-line takeaway via `widgets.caption()`. Derived numbers get a hover `title=` with the formula/source.
- Currency shown wherever a price appears (`fmt_price(v, currency)`); funds use net assets instead of market cap.
- Files under ~300 lines; type hints + docstrings on core functions.

## Color rules (strict; constants in ui/theme.py)
- GREEN (#2EBD85) only for gain/growth/beat/buy; RED (#F6465D) only for loss/decline/miss/sell.
- Neutral series: BLUE, AMBER, GRAY, VIOLET. Volume bars are neutral gray. Never color neutral data green/red.
- Always pair sign colors with ▲/▼ (`theme.arrow`, `widgets.change_span`) for color-blind readability.
- Macro bar follows "green up / red down" for every instrument (incl. VIX, yields); 10Y change shown in bp.

## Streamlit gotchas found
- Sticky elements: use `st.container(key=...)` and make its wrapper sticky via `div:has(> .st-key-...)`.
- Plotly ignores tz offsets: plot exchange-local naive times (`charts._local_naive`) and hide gaps with rangebreaks.
- Selectbox keyed by query (`pick::<query>`) so a new search resets the choice.
