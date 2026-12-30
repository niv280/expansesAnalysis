#!/usr/bin/env python3
"""Local stand-in for GitHub Pages + OneDrive, to try the browser version offline.

    python3 tools/build_web.py
    python3 tools/web_dev_server.py <copy-of-data-dir> [port]
    open http://127.0.0.1:8770/?dev

Serves ``site/`` and exposes the given folder through the same list/read/write/
delete operations the page uses against OneDrive (with If-Match conflict checks).
Point it at a COPY of the data folder: the page writes into it.
"""
from __future__ import annotations

import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def _etag(path: Path) -> str:
    st = path.stat()
    return f'"{st.st_mtime_ns}-{st.st_size}"'


def make_handler(data: Path):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(SITE), **kw)

        def log_message(self, *args):  # quiet
            pass

        def _file(self) -> Path | None:
            rel = unquote(urlsplit(self.path).path.split("/__data/file/", 1)[1])
            target = (data / rel).resolve()
            return target if data in target.parents else None

        def _reply(self, status: int, body: bytes = b"", headers: dict | None = None):
            self.send_response(status)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path.endswith("/__data/list"):
                rows = [{"path": p.relative_to(data).as_posix(), "size": p.stat().st_size, "etag": _etag(p)}
                        for p in sorted(data.rglob("*")) if p.is_file()]
                return self._reply(200, json.dumps(rows).encode(), {"Content-Type": "application/json"})
            if "/__data/file/" in path:
                target = self._file()
                if not target or not target.is_file():
                    return self._reply(404)
                return self._reply(200, target.read_bytes(), {"ETag": _etag(target)})
            return super().do_GET()

        def _conflict(self, target: Path) -> bool:
            want = self.headers.get("If-Match")
            return bool(want and target.exists() and want != _etag(target))

        def do_PUT(self):
            target = self._file()
            if not target:
                return self._reply(400)
            if self._conflict(target):
                return self._reply(412)
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            self._reply(200, b"{}", {"ETag": _etag(target)})

        def do_DELETE(self):
            target = self._file()
            if not target:
                return self._reply(400)
            if self._conflict(target):
                return self._reply(412)
            target.unlink(missing_ok=True)
            self._reply(204)

    return Handler


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    data_dir = Path(sys.argv[1]).resolve()
    real = (ROOT / "data").resolve()
    if data_dir == real or real in data_dir.parents:
        sys.exit("web_dev_server: refusing to serve the live data folder; pass a copy.")
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8770
    print(f"http://127.0.0.1:{port}/?dev   (data: {data_dir})")
    ThreadingHTTPServer(("127.0.0.1", port), make_handler(data_dir)).serve_forever()
