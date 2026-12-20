"""Section 12: footer (data source, timestamp, disclaimer)."""
from __future__ import annotations

from datetime import datetime

from ui.widgets import esc, fmt_time, html_block


def render(fetched_at: datetime | None) -> None:
    """Footer with data source, fetch timestamp and the not-financial-advice note."""
    as_of = f"Data as of {esc(fmt_time(fetched_at))}. " if fetched_at else ""
    html_block(
        '<div class="footer">'
        "Data: Yahoo Finance via the open-source <span class='mono'>yfinance</span> library "
        "(unofficial; may be delayed or incomplete). "
        f"{as_of}Prices cached 5 min, fundamentals 1 h.<br>"
        "<b>Educational tool, not financial advice.</b> Numbers may contain errors; "
        "verify before making any investment decision.<br>"
        "Provided &quot;as is&quot;, without warranty of any kind. You use this tool at your own risk and are "
        "solely responsible for any decision you make with it; the author accepts no liability for any loss. "
        "<a href='https://github.com/AyooBro/equity-terminal/blob/main/DISCLAIMER.md' target='_blank'>"
        "Full disclaimer</a>."
        "</div>"
    )
