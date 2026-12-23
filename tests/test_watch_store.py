"""GistStore against a fake GitHub API (no network)."""
import io
import json
import urllib.error

from core.watch_store import FILENAME, GistStore

TOKEN = "test-token-not-real"


class FakeGitHub:
    """Minimal in-memory /gists API. Records requests; can be told to fail."""

    def __init__(self, gists=None, fail=None):
        self.gists = {g["id"]: g for g in (gists or [])}
        self.fail = fail            # HTTP status to raise on every call, or None
        self.calls = []

    def __call__(self, req, timeout=None):
        method, url = req.get_method(), req.full_url
        self.calls.append((method, url))
        assert req.get_header("Authorization") == f"Bearer {TOKEN}"
        if self.fail:
            raise urllib.error.HTTPError(url, self.fail, "err", {}, io.BytesIO(b""))
        path = url.split("api.github.com", 1)[1]
        body = json.loads(req.data) if req.data else None
        if method == "GET" and path.startswith("/gists?"):
            out = [{"id": g["id"], "files": {n: {"raw_url": "x"} for n in g["files"]}} for g in self.gists.values()]
        elif method == "GET":
            out = self.gists[path.split("/")[2]]
        elif method == "POST":
            gid = f"g{len(self.gists) + 1}"
            self.gists[gid] = {"id": gid, "public": body["public"], "files": body["files"]}
            out = self.gists[gid]
        else:   # PATCH
            gid = path.split("/")[2]
            self.gists[gid]["files"].update(body["files"])
            out = self.gists[gid]
        return io.BytesIO(json.dumps(out).encode())


def _entries(*syms):
    return [{"symbol": s, "name": s, "currency": "USD"} for s in syms]


def test_first_save_creates_secret_gist_then_patches():
    gh = FakeGitHub()
    store = GistStore(TOKEN, opener=gh)
    assert store.load() == []
    assert store.save(_entries("AAPL"))
    (gist,) = gh.gists.values()
    assert gist["public"] is False and FILENAME in gist["files"]
    assert store.save(_entries("AAPL", "MSFT"))
    assert gh.calls[-1][0] == "PATCH"
    assert [e["symbol"] for e in GistStore(TOKEN, opener=gh).load()] == ["AAPL", "MSFT"]


def test_load_finds_existing_gist_among_others():
    gh = FakeGitHub([{"id": "other", "files": {"notes.txt": {"content": "hi"}}},
                     {"id": "wl", "files": {FILENAME: {"content": json.dumps(_entries("NVDA", "NVDA", "bad sym!"))}}}])
    store = GistStore(TOKEN, opener=gh)
    assert [e["symbol"] for e in store.load()] == ["NVDA"]      # deduped, junk dropped
    assert store.gist_id == "wl"


def test_errors_return_none_and_never_leak_token():
    for code, word in ((401, "refused"), (404, "not found"), (500, "could not be reached")):
        store = GistStore(TOKEN, opener=FakeGitHub(fail=code))
        assert store.load() is None
        assert word in store.last_error and TOKEN not in store.last_error
        assert store.save(_entries("AAPL")) is False


def test_network_error_is_handled():
    def boom(req, timeout=None):
        raise urllib.error.URLError("offline")
    store = GistStore(TOKEN, opener=boom)
    assert store.load() is None and "could not be reached" in store.last_error
