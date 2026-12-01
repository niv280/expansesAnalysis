"""Fetch orchestration: work out per-account start dates, then run the scraper.

For each configured account we find the last transaction already on disk and
scrape only from the day after, so re-fetching is incremental. Brand-new
accounts are scraped from their configured ``startDate``.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path

import pandas as pd

from . import config


def _last_dates_by_scraper(data_dir: Path) -> dict[str, pd.Timestamp]:
    """Map ``companyId_username`` -> latest transaction date found on disk."""
    last: dict[str, pd.Timestamp] = {}
    for path in glob.glob(str(data_dir / config.TRANSACTION_GLOB)):
        name = Path(path).stem.replace("transactions_", "")
        parts = name.split("_")
        if len(parts) < 2:
            continue
        scraper = f"{parts[0]}_{parts[1]}"
        try:
            df = pd.read_csv(path, comment="#")
        except Exception as exc:
            print(f"Warning: could not read {path}: {exc}")
            continue
        if df.empty or "date" not in df.columns:
            continue
        dates = pd.to_datetime(df["date"], format="mixed", utc=True).dt.tz_localize(None)
        file_max = dates.max()
        if pd.notna(file_max) and (scraper not in last or file_max > last[scraper]):
            last[scraper] = file_max
    return last


def _plan_start_dates(cfg: dict, last_dates: dict[str, pd.Timestamp]) -> None:
    """Mutate ``cfg`` in place, setting a per-credential ``startDate``."""
    default_start = cfg.get("options", {}).get("startDate", "2023-12-28")
    print("\n" + "=" * 60)
    print("FETCH DATA - Scraping Configuration:")
    print("=" * 60)
    for cred in cfg["credentials"]:
        scraper = f"{cred['companyId']}_{cred['username']}"
        last = last_dates.get(scraper)
        if last is not None:
            start = (last + timedelta(days=1)).strftime("%Y-%m-%d")
            cred["startDate"] = start
            print(f"✓ {scraper:25s} | EXISTING | Last: {last:%Y-%m-%d} → from: {start}")
        else:
            cred.setdefault("startDate", default_start)
            print(f"⊕ {scraper:25s} | NEW      | Full history from: {cred['startDate']}")
    cfg.get("options", {}).pop("startDate", None)
    print("=" * 60 + "\n")


def _write_private_config(cfg: dict) -> Path:
    """Write the planned config (it holds live credentials) to a fresh 0600 temp file.

    The scraper is a separate Node process, so the config has to reach the disk;
    it goes to the system temp dir under a unique name, readable only by the
    current user, and ``run_fetch`` deletes it the moment the scrape ends. It is
    never placed in the project tree again: an earlier version wrote it to
    ``.config.tmp.json`` next to the code, and a copy of that file ended up in
    the repository's first commit.
    """
    fd, name = tempfile.mkstemp(prefix="finance-scrape-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=4)
    except Exception:
        os.unlink(name)
        raise
    return Path(name)


def _remove_legacy_tmp_config() -> None:
    """Delete the credential copy that earlier versions left in the project root."""
    legacy = config.PROJECT_ROOT / ".config.tmp.json"
    try:
        legacy.unlink()
        print(f"-I- Removed stale credential copy {legacy.name} from the project root")
    except FileNotFoundError:
        pass


def run_fetch(data_dir: Path = config.DATA_DIR) -> tuple[str, str]:
    """Back up data, plan start dates, run the Node scraper. Returns (stdout, stderr)."""
    cfg = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))

    last_dates = _last_dates_by_scraper(data_dir)
    _plan_start_dates(cfg, last_dates)

    # Back up the data directory before scraping.
    if config.DATA_BACKUP_DIR.exists():
        shutil.rmtree(config.DATA_BACKUP_DIR)
    shutil.copytree(data_dir, config.DATA_BACKUP_DIR)
    print(f"-I- Data directory backed up to {config.DATA_BACKUP_DIR}")

    _remove_legacy_tmp_config()
    cfg_path = _write_private_config(cfg)
    print("-I- Starting scraping process...\n")
    try:
        proc = subprocess.run(
            ["node", str(config.SCRAPER_ENTRY), str(cfg_path), str(data_dir)],
            cwd=str(config.PROJECT_ROOT), capture_output=True, text=True,
        )
    finally:
        cfg_path.unlink(missing_ok=True)
    print(proc.stdout, proc.stderr)
    print("\n===== END Fetch Data ==========")
    return proc.stdout, proc.stderr
