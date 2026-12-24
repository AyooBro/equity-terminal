"""Cloud storage for the watchlist: one file in a secret GitHub gist (no Streamlit here).

Streamlit Community Cloud has no lasting disk, so data/watchlist.json is lost on every restart. With a
GitHub token that may only read/write gists (fine-grained token, account permission "Gists: read and
write"), the list is kept in a secret gist named FILENAME, found by that file name or created on the
first save. Stdlib HTTP only. Every call returns a value instead of raising, and the token is never
logged or put in an error message.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any, Callable

from core import watchlist as wl

log = logging.getLogger(__name__)

API = "https://api.github.com"
FILENAME = "equity-terminal-watchlist.json"
DESCRIPTION = "Equity Research Terminal watchlist (saved by the app; edit in the app)"
TIMEOUT_S = 10

Opener = Callable[..., Any]     # urllib.request.urlopen-compatible (swapped out in tests)


class GistStore:
    """Load/save the watchlist entries in the token owner's secret gist."""

    def __init__(self, token: str, opener: Opener | None = None) -> None:
        self._token = token
        self._open = opener or urllib.request.urlopen
        self.gist_id: str | None = None
        self.last_error: str | None = None

    # ------------------------------------------------------------ http
    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """JSON request; raises OSError/ValueError (urllib errors are OSErrors) for callers to catch."""
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "equity-terminal",
            **({"Content-Type": "application/json"} if data is not None else {}),
        })
        req.add_unredirected_header("Authorization", f"Bearer {self._token}")   # never follows a redirect
        with self._open(req, timeout=TIMEOUT_S) as resp:
            raw = resp.read()
        return json.loads(raw.decode("utf-8")) if raw else None

    def _fail(self, what: str, exc: Exception) -> None:
        code = exc.code if isinstance(exc, urllib.error.HTTPError) else None
        if code in (401, 403):
            msg = "the GitHub key was refused (expired, or missing the Gists permission)"
        elif code == 404:
            msg = "the saved watchlist was not found on GitHub"
        else:
            msg = f"GitHub could not be reached ({type(exc).__name__}{f' {code}' if code else ''})"
        self.last_error = msg
        log.warning("watchlist %s failed: %s", what, msg)

    # ------------------------------------------------------------ gist lookup
    def _find(self) -> dict[str, Any] | None:
        """The newest gist of this user holding FILENAME (checks the first 300 gists), else None."""
        for page in (1, 2, 3):
            gists = self._call("GET", f"/gists?per_page=100&page={page}") or []
            for g in gists:
                if FILENAME in (g.get("files") or {}):
                    return g
            if len(gists) < 100:
                break
        return None

    def _content(self, gist: dict[str, Any]) -> str | None:
        f = (gist.get("files") or {}).get(FILENAME) or {}
        if f.get("truncated") and f.get("raw_url"):
            return None    # far beyond MAX_ITEMS entries: treat as unreadable rather than guess
        return f.get("content")

    # ------------------------------------------------------------ public
    def load(self) -> list[wl.Entry] | None:
        """Saved entries ([] when no gist exists yet); None when GitHub failed or the file is damaged
        (do NOT overwrite then)."""
        self.last_error = None
        try:
            gist = self._call("GET", f"/gists/{self.gist_id}") if self.gist_id else self._find()
        except (OSError, ValueError) as exc:
            self._fail("load", exc)
            return None
        if gist is None:
            return []
        self.gist_id = gist.get("id")
        text = self._content(gist)
        if text is None and self.gist_id and FILENAME in (gist.get("files") or {}):
            try:                                     # list endpoint omits content: fetch the gist itself
                text = self._content(self._call("GET", f"/gists/{self.gist_id}") or {})
            except (OSError, ValueError) as exc:
                self._fail("load", exc)
                return None
        entries = wl.parse_strict(text)
        if entries is None:      # damaged or oversized file: empty would let the next save erase it
            self.last_error = "the saved watchlist on GitHub is damaged"
            log.warning("watchlist load failed: %s", self.last_error)
        return entries

    def save(self, entries: list[wl.Entry]) -> bool:
        """Write the entries (creating the secret gist the first time). False on failure."""
        self.last_error = None
        files = {FILENAME: {"content": wl.dumps(entries)}}
        try:
            if self.gist_id is None:
                found = self._find()
                self.gist_id = found.get("id") if found else None
            if self.gist_id is None:
                created = self._call("POST", "/gists", {"description": DESCRIPTION, "public": False, "files": files})
                self.gist_id = (created or {}).get("id")
                return self.gist_id is not None
            self._call("PATCH", f"/gists/{self.gist_id}", {"files": files})
            return True
        except (OSError, ValueError) as exc:
            self._fail("save", exc)
            return False
