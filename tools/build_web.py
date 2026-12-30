#!/usr/bin/env python3
"""Build the browser version of the dashboard into ``site/`` (for GitHub Pages).

    python3 tools/build_web.py [output_dir]

The site holds code only: the web shell (web/), the dashboard package as app.zip,
its assets, and the JavaScript bundles of the Dash component libraries. No data
file and no config ever goes in; the build refuses to continue if one would.
"""
from __future__ import annotations

import importlib
import shutil
import sys
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PACKAGE = ROOT / "dashboard"
# Python packages whose JavaScript the page loads from /_dash-component-suites/<package>/...
JS_PACKAGES = ["dash", "plotly", "dash_bootstrap_components", "dash_daq", "dash_loading_spinners"]
FORBIDDEN = (".csv", ".xlsx", ".xls", ".key", ".enc")


def _check_versions() -> None:
    """The copied bundles must match what the browser installs (web/requirements-web.txt)."""
    for line in (WEB / "requirements-web.txt").read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        name, want = line.split("==")
        have = metadata.version(name)
        if have != want:
            sys.exit(f"build_web: {name} is {have} here but web/requirements-web.txt pins {want}. "
                     f"Install the pinned version (pip install -r web/requirements-web.txt) or update the pin.")


def _copy_component_bundles(out: Path) -> int:
    count = 0
    for name in JS_PACKAGES:
        src = Path(importlib.import_module(name).__file__).parent
        for js in src.rglob("*.js"):
            rel = js.relative_to(src)
            if name == "plotly" and rel.parts[0] != "package_data":
                continue                      # only the plotly.js bundle that dcc.Graph loads
            if "node_modules" in rel.parts or js.name.endswith(".map"):
                continue
            dest = out / "_dash-component-suites" / name / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(js, dest)
            count += 1
    return count


def _zip_app(out: Path) -> int:
    count = 0
    with zipfile.ZipFile(out / "app.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(PACKAGE.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix in {".py", ".css", ".js", ".svg", ".ico"}:
                zf.write(path, path.relative_to(ROOT).as_posix())
                count += 1
    return count


def build(out: Path) -> None:
    _check_versions()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for path in WEB.iterdir():
        if path.is_file() and path.suffix != ".md":
            shutil.copyfile(path, out / path.name)
    shutil.copytree(PACKAGE / "assets", out / "assets")
    bundles = _copy_component_bundles(out)
    sources = _zip_app(out)
    (out / ".nojekyll").write_text("")          # GitHub Pages: serve folders that start with "_"

    leaked = [p for p in out.rglob("*") if p.is_file() and (p.suffix.lower() in FORBIDDEN or p.name.startswith(".config"))]
    if leaked:
        shutil.rmtree(out)
        sys.exit(f"build_web: refusing to publish data/config files: {[p.name for p in leaked]}")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 1e6
    print(f"built {out}: {sources} app files in app.zip, {bundles} component bundles, {size:.1f} MB")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "site")
