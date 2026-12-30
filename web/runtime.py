"""Glue between the page and the Dash app when both run inside the browser tab.

``start()`` builds the app; ``handle()`` answers one Dash request the way the Flask
server would; ``changed_files()`` reports what the app wrote so the page can save
it back to OneDrive.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

APP_DIR = Path("/app")
DATA_DIR = APP_DIR / "data"
_SKIP = re.compile(r"(^|/)(_backups-[^/]*|[^/]*\.backup|[^/]*\.backup\.json|[^/]*\.tmp|\.config[^/]*)(/|$)")

_client = None
_baseline: dict[str, str] = {}


def _snapshot() -> dict[str, str]:
    out = {}
    for path in DATA_DIR.rglob("*"):
        rel = path.relative_to(DATA_DIR).as_posix()
        if path.is_file() and not _SKIP.search(rel):
            out[rel] = hashlib.sha1(path.read_bytes()).hexdigest()
    return out


def start(base_path: str) -> str:
    """Create the Dash app and return its index page (HTML)."""
    global _client, _baseline
    os.environ["FINANCE_WEB"] = "1"
    os.environ["DASH_REQUESTS_PATHNAME_PREFIX"] = base_path
    os.chdir(APP_DIR)
    import sys
    if str(APP_DIR) not in sys.path:
        sys.path.insert(0, str(APP_DIR))
    from dashboard import create_app

    app = create_app()
    _client = app.server.test_client()
    _baseline = _snapshot()          # start-up may tidy files; those are not user edits
    return _client.get("/").get_data(as_text=True)


def handle(method: str, path: str, body: str | None, content_type: str | None) -> str:
    """One request to the Dash app; returns JSON {status, type, body}."""
    reply = _client.open(path, method=method, data=body, content_type=content_type or "application/json")
    return json.dumps({"status": reply.status_code, "type": reply.content_type,
                       "body": reply.get_data(as_text=True)})


def changed_files() -> str:
    """Files written or deleted since the last call, as JSON {changed, removed}."""
    global _baseline
    now = _snapshot()
    changed = [rel for rel, digest in now.items() if _baseline.get(rel) != digest]
    removed = [rel for rel in _baseline if rel not in now]
    _baseline = now
    return json.dumps({"changed": changed, "removed": removed})
