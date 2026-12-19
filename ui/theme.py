"""Single source of truth for colors, fonts, the shared Plotly template and app CSS.

Color rules (strict):
- GREEN only for gain / growth / positive / beat / buy.
- RED only for decline / loss / negative / miss / sell.
- Neutral series use BLUE / GRAY / AMBER, never green or red.
"""
from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

# ---------------------------------------------------------------- palette
BG = "#0B0E14"          # page background (near-black)
PANEL = "#131823"       # card panels
PANEL_2 = "#1A2030"     # raised elements / hover
BORDER = "#262E3F"      # subtle borders
GRID = "#1E2533"        # faint chart gridlines
TEXT = "#D8DEE9"        # primary text
MUTED = "#8A94A7"       # secondary text / labels
FAINT = "#5B6578"       # tertiary text

GREEN = "#2EBD85"       # positive ONLY
RED = "#F6465D"         # negative ONLY
RED_FILL = "rgba(246,70,93,0.15)"

BLUE = "#4C9AFF"        # primary neutral series
BLUE_SOFT = "rgba(76,154,255,0.35)"
AMBER = "#F5A623"       # terminal accent (headings, secondary neutral series)
GRAY = "#7B8BA8"        # tertiary neutral series
VIOLET = "#A78BFA"      # quaternary neutral series (e.g. SMA 200)
VOLUME = "rgba(123,139,168,0.35)"

NEUTRAL_SERIES = [BLUE, AMBER, GRAY, VIOLET, "#38BDF8"]

FONT_SANS = "Inter, 'Segoe UI', system-ui, -apple-system, sans-serif"
FONT_MONO = "'JetBrains Mono', 'IBM Plex Mono', Consolas, 'Courier New', monospace"

UP_ARROW = "▲"
DOWN_ARROW = "▼"
FLAT_MARK = "■"


def signed_color(value: float | None) -> str:
    """Return GREEN for >0, RED for <0, MUTED for zero / missing."""
    if value is None or value != value:  # NaN check
        return MUTED
    if value > 0:
        return GREEN
    if value < 0:
        return RED
    return MUTED


def arrow(value: float | None) -> str:
    """Arrow glyph so sign is readable without relying on hue."""
    if value is None or value != value:
        return ""
    if value > 0:
        return UP_ARROW
    if value < 0:
        return DOWN_ARROW
    return FLAT_MARK


# ---------------------------------------------------------------- plotly
TEMPLATE_NAME = "terminal"


def _build_template() -> go.layout.Template:
    axis = dict(
        gridcolor=GRID, zerolinecolor=BORDER, linecolor=BORDER,
        tickfont=dict(family=FONT_MONO, size=11, color=MUTED),
        title=dict(font=dict(size=11, color=MUTED)),
        showspikes=True, spikecolor=FAINT, spikethickness=1, spikedash="dot",
    )
    return go.layout.Template(
        layout=go.Layout(
            paper_bgcolor=PANEL,
            plot_bgcolor=PANEL,
            font=dict(family=FONT_SANS, size=12, color=TEXT),
            title=dict(font=dict(size=14, color=TEXT), x=0.01, xanchor="left"),
            colorway=NEUTRAL_SERIES,
            xaxis=axis,
            yaxis=axis,
            legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=11, color=MUTED),
                        orientation="h", yanchor="bottom", y=1.0, x=1, xanchor="right"),
            hoverlabel=dict(bgcolor=PANEL_2, bordercolor=BORDER,
                            font=dict(family=FONT_MONO, size=12, color=TEXT)),
            margin=dict(l=10, r=10, t=40, b=10),
            hovermode="x unified",
        )
    )


pio.templates[TEMPLATE_NAME] = _build_template()


# ---------------------------------------------------------------- CSS
APP_CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;600&display=swap');
html, body, [class*="css"] {{ font-family: {FONT_SANS}; }}
.block-container {{ padding-top: 2.6rem; padding-bottom: 2rem; max-width: 1400px; }}
.mono {{ font-family: {FONT_MONO}; font-variant-numeric: tabular-nums; }}
.up {{ color: {GREEN}; }} .down {{ color: {RED}; }} .flat {{ color: {MUTED}; }}
.muted {{ color: {MUTED}; }} .faint {{ color: {FAINT}; font-size: 0.78rem; }}

/* macro bar */
.macro-bar {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 1px; background: {BORDER}; border: 1px solid {BORDER}; border-radius: 6px; overflow: hidden; }}
.macro-cell {{ background: {PANEL}; padding: 6px 10px; }}
.macro-label {{ color: {AMBER}; font-size: 0.70rem; letter-spacing: .06em; text-transform: uppercase; }}
.macro-value {{ font-family: {FONT_MONO}; font-size: 0.9rem; color: {TEXT}; white-space: nowrap; }}
.macro-chg {{ font-family: {FONT_MONO}; font-size: 0.75rem; margin-left: 6px; white-space: nowrap; display: inline-block; }}

/* cards */
.card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; padding: 14px 18px; }}
.card-title {{ color: {AMBER}; font-size: 0.75rem; letter-spacing: .08em; text-transform: uppercase; margin-bottom: 6px; }}
.hdr-name {{ font-size: 1.55rem; font-weight: 600; color: {TEXT}; line-height: 1.2; }}
.hdr-ticker {{ font-family: {FONT_MONO}; color: {AMBER}; font-size: 1.0rem; margin-left: 8px; }}
.hdr-meta {{ color: {MUTED}; font-size: 0.82rem; margin-top: 2px; }}
.hdr-price {{ font-family: {FONT_MONO}; font-size: 2.0rem; font-weight: 600; color: {TEXT}; }}
.hdr-chg {{ font-family: {FONT_MONO}; font-size: 1.0rem; margin-left: 10px; }}
.hdr-desc {{ color: {MUTED}; font-size: 0.86rem; margin-top: 10px; }}
.kv {{ display: flex; flex-direction: column; }}
.kv-k {{ color: {MUTED}; font-size: 0.72rem; text-transform: uppercase; letter-spacing: .05em; }}
.kv-v {{ font-family: {FONT_MONO}; font-size: 1.0rem; color: {TEXT}; white-space: nowrap; }}
.chip {{ display: inline-block; padding: 1px 8px; border: 1px solid {BORDER}; border-radius: 10px;
  color: {MUTED}; font-size: 0.72rem; margin-right: 6px; background: {PANEL_2}; }}

/* 52-week range bar */
.rng-wrap {{ margin-top: 4px; }}
.rng-track {{ position: relative; height: 6px; background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 3px; }}
.rng-fill {{ position: absolute; left: 0; top: 0; bottom: 0; background: {BLUE_SOFT}; border-radius: 3px; }}
.rng-dot {{ position: absolute; top: -4px; width: 3px; height: 12px; background: {TEXT}; border-radius: 1px; }}
.rng-labels {{ display: flex; justify-content: space-between; font-family: {FONT_MONO}; font-size: 0.75rem; color: {MUTED}; }}

/* sticky section nav */
/* Streamlit wraps keyed containers in a same-height div, so the wrapper must be sticky. */
div:has(> .st-key-secnav) {{ position: sticky; top: 0; z-index: 990; background: {BG}; padding-bottom: 8px; }}
.st-key-secnav {{ background: {BG}; border-bottom: 1px solid {BORDER}; padding: 14px 0 8px 0; }}
header[data-testid="stHeader"] {{ background: transparent; pointer-events: none; }}
header[data-testid="stHeader"] * {{ pointer-events: auto; }}
.secnav {{ background: {BG}; }}
.secnav a {{ color: {MUTED}; text-decoration: none; font-size: 0.78rem; margin-right: 16px;
  text-transform: uppercase; letter-spacing: .05em; }}
.secnav a:hover {{ color: {AMBER}; }}
.sec-anchor {{ scroll-margin-top: 3.5rem; }}
.section-h {{ color: {TEXT}; font-size: 1.05rem; font-weight: 600; border-left: 3px solid {AMBER};
  padding-left: 8px; margin: 18px 0 8px 0; }}
.caption {{ color: {MUTED}; font-size: 0.80rem; margin-top: -6px; }}

/* skeleton loader */
.skel {{ background: linear-gradient(90deg, {PANEL} 25%, {PANEL_2} 50%, {PANEL} 75%);
  background-size: 200% 100%; animation: skel 1.2s infinite; border-radius: 6px; }}
@keyframes skel {{ 0% {{ background-position: 200% 0; }} 100% {{ background-position: -200% 0; }} }}

/* ratio dashboard */
/* Fixed column stacks (pairs chosen so row counts balance). The column count follows the width of the
   section itself (container query), not the viewport, because the sidebar takes ~300 px of the viewport:
   3 stacks only when every card fits a one-line row (~390 px), 2 stacks below that, 1 when narrow. */
.rwrap {{ container: rwrap / inline-size; }}
.rgrid {{ display: grid; gap: 10px; align-items: start; }}
.rg3 {{ grid-template-columns: repeat(3, minmax(0, 1fr)); display: none; }}
.rg2 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.rcol {{ display: flex; flex-direction: column; gap: 10px; min-width: 0; }}
@container rwrap (min-width: 1200px) {{ .rg3 {{ display: grid; }} .rg2 {{ display: none; }} }}
@container rwrap (max-width: 579px) {{ .rg2 {{ grid-template-columns: minmax(0, 1fr); }} }}
.rgroup {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; padding: 10px 14px 6px 14px;
  container: rcard / inline-size; min-width: 0; }}
/* Label keeps >= 96 px; value / sparkline / badge columns have fixed minimums. A card narrower than the
   sum (~372 px inner) moves the sparkline and badge onto a second line instead of squeezing the label. */
.rrow {{ display: grid; grid-template-columns: minmax(96px,1.3fr) minmax(64px,0.8fr) 92px minmax(88px,104px);
  grid-template-areas: "lbl val spk peer"; align-items: center; gap: 2px 8px; padding: 4px 0;
  border-top: 1px solid {GRID}; }}
.rrow > .r-lbl {{ grid-area: lbl; min-width: 0; overflow-wrap: break-word; }}
.rrow > .r-val {{ grid-area: val; min-width: 0; }}
.rrow > .r-spk {{ grid-area: spk; min-width: 0; }}
.rrow > .r-pk {{ grid-area: peer; min-width: 0; }}
@container rcard (max-width: 371px) {{
  .rrow {{ grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "lbl val" "spk peer"; }}
  .rrow > .r-pk {{ justify-self: end; }}
  .rrow.r-1l > .r-spk {{ display: none; }}   /* N/A row without history: no empty second line */
}}
.rrow:first-of-type {{ border-top: none; }}
.r-lbl {{ color: {MUTED}; font-size: 0.78rem; line-height: 1.25; }}
.r-val {{ font-family: {FONT_MONO}; font-size: 0.92rem; color: {TEXT}; text-align: right; white-space: nowrap; }}
.r-note {{ color: {FAINT}; font-size: 0.66rem; display: block; line-height: 1.2; }}
.r-basis {{ color: {FAINT}; font-size: 0.66rem; display: block; text-align: right; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }}
.r-peer {{ text-align: right; line-height: 1.15; }}
.r-med {{ color: {FAINT}; font-family: {FONT_MONO}; font-size: 0.66rem; display: block; white-space: nowrap; }}
.spark {{ display: block; }}
.badge {{ display: inline-block; font-family: {FONT_MONO}; font-size: 0.68rem; padding: 0 6px;
  border: 1px solid; border-radius: 9px; white-space: nowrap; }}

/* statement tables */
.stmt-wrap {{ overflow-x: auto; }}
/* Wide tables: a shadow at the edge that still has hidden columns (scroll hint; CSS-only scroll shadows). */
.stmt-wrap.xscroll {{ background:
  linear-gradient(to right, {BG}, {BG}) left / 24px 100% no-repeat local,
  linear-gradient(to left, {BG}, {BG}) right / 24px 100% no-repeat local,
  radial-gradient(farthest-side at 0 50%, rgba(0,0,0,0.6), transparent) left / 14px 100% no-repeat scroll,
  radial-gradient(farthest-side at 100% 50%, rgba(0,0,0,0.6), transparent) right / 14px 100% no-repeat scroll; }}
table.stmt.cmp th {{ white-space: normal; vertical-align: bottom; min-width: 44px; }}
table.stmt.cmp td, table.stmt.cmp th {{ padding-left: 6px; padding-right: 6px; }}
table.stmt.cmp .cmp-name {{ display: block; max-width: 170px; overflow: hidden; text-overflow: ellipsis;
  font-size: 0.68rem; }}
table.stmt {{ border-collapse: collapse; width: 100%; font-size: 0.78rem; }}
table.stmt th {{ color: {AMBER}; font-weight: 500; text-align: right; padding: 4px 8px; border-bottom: 1px solid {BORDER};
  position: sticky; top: 0; background: {PANEL}; white-space: nowrap; }}
table.stmt th:first-child, table.stmt td:first-child {{ text-align: left; position: sticky; left: 0; background: {PANEL}; }}
table.stmt td {{ font-family: {FONT_MONO}; text-align: right; padding: 3px 8px; border-bottom: 1px solid {GRID};
  color: {TEXT}; white-space: nowrap; }}
table.stmt td:first-child {{ font-family: {FONT_SANS}; color: {MUTED}; }}
table.stmt tr.key td {{ font-weight: 600; }} table.stmt tr.key td:first-child {{ color: {TEXT}; }}
table.stmt td.yoy {{ font-size: 0.72rem; }}
table.stmt th.yoy {{ color: {FAINT}; }}
div.vt table.stmt td:first-child, table.stmt td.txt {{ white-space: normal; }}
table.stmt td.txt {{ text-align: left; font-family: {FONT_SANS}; color: {MUTED}; min-width: 160px; }}
table.stmt tr.tgt td {{ background: {PANEL_2}; color: {TEXT}; font-weight: 600; }}
table.stmt tr.tgt td:first-child {{ box-shadow: inset 3px 0 0 {BLUE}; color: {TEXT}; }}
table.stmt tr.stat td {{ color: {AMBER}; border-top: 1px solid {BORDER}; }}

.vkpi {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin: 6px 0 10px; }}
.vkpi .kv {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; padding: 8px 12px; min-width: 0; }}
.vkpi .kv-v {{ white-space: normal; overflow-wrap: anywhere; }}   /* long values wrap inside the card, never clip */
.kv-sub {{ color: {FAINT}; font-size: 0.72rem; line-height: 1.3; }}
.kv-line {{ display: block; }}
.vgrid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 10px; margin: 6px 0; }}
.sub-h {{ color: {AMBER}; font-size: 0.95rem; font-weight: 600; margin: 18px 0 4px; letter-spacing: .02em; }}
.warn {{ border: 1px solid {AMBER}; border-left-width: 3px; border-radius: 6px; padding: 8px 12px; color: {TEXT};
         font-size: 0.82rem; margin: 6px 0; }}

.footer {{ color: {FAINT}; font-size: 0.75rem; border-top: 1px solid {BORDER}; margin-top: 28px; padding-top: 10px; }}
div[data-testid="stPlotlyChart"] {{ border: 1px solid {BORDER}; border-radius: 6px; overflow: hidden; }}
</style>
"""
