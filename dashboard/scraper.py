"""Fetch orchestration: work out per-account start dates, then run the scraper.

Fetching is incremental. For each configured login we look at what is already
on disk and start a few days before the last *settled* transaction; when
pending rows are stored, the start moves back to the oldest of them, so their
settled versions are fetched and the scraper can retire the pending rows.
Whatever is fetched twice is recognised and skipped by the scraper. Brand-new
accounts are scraped from their configured ``startDate``.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from . import config


@dataclass
class FetchResult:
    """Raw outcome of one Fetch: the plan that was run and what the scraper printed."""
    stdout: str
    stderr: str
    returncode: int
    plan: list[dict]          # one entry per configured login, in scrape order
    started: datetime
    finished: datetime


def _fetch_anchors(data_dir: Path, today: pd.Timestamp | None = None) -> dict[str, dict]:
    """What is on disk per login (``companyId_username``), to plan the next fetch.

    ``last``: date of the latest settled transaction (of any row when nothing has
    settled yet). ``first_pending`` / ``pending``: the oldest stored pending row
    that is recent enough to be worth re-checking, and how many there are.
    """
    today = today or pd.Timestamp.now().normalize()
    horizon = today - timedelta(days=config.PENDING_RECHECK_DAYS)
    anchors: dict[str, dict] = {}
    for path in glob.glob(str(data_dir / config.TRANSACTION_GLOB)):
        parts = Path(path).stem.replace("transactions_", "").split("_")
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
        dates = pd.to_datetime(df["date"], format="mixed", utc=True, errors="coerce").dt.tz_localize(None)
        if "status" in df.columns:
            pending = df["status"].astype(str).str.strip().str.lower() == "pending"
        else:
            pending = pd.Series(False, index=df.index)
        settled = dates[~pending].max()
        last = settled if pd.notna(settled) else dates.max()
        if pd.isna(last):
            continue
        recheck = dates[pending & (dates >= horizon)]
        anchor = anchors.setdefault(scraper, {"last": last, "first_pending": None, "pending": 0})
        anchor["last"] = max(anchor["last"], last)
        if len(recheck):
            first = recheck.min()
            anchor["first_pending"] = first if anchor["first_pending"] is None else min(anchor["first_pending"], first)
            anchor["pending"] += int(len(recheck))
    return anchors


def _plan_start_dates(cfg: dict, anchors: dict[str, dict]) -> list[dict]:
    """Mutate ``cfg`` in place, setting a per-credential ``startDate``.

    Returns the plan, one dict per login in scrape order: ``name`` (the
    ``companyId_username`` tag the scraper prefixes its output with), ``company``,
    ``user``, ``kind`` (``existing`` / ``new``), ``last`` (latest settled date on
    disk or ``None``), ``start`` (first day that will be requested) and
    ``pending`` (stored pending rows this fetch goes back for).
    """
    default_start = cfg.get("options", {}).get("startDate", "2023-12-28")
    plan: list[dict] = []
    print("\n" + "=" * 60)
    print("FETCH DATA - Scraping Configuration:")
    print("=" * 60)
    for cred in cfg["credentials"]:
        # ``username`` doubles as the label in the data file's name, so providers that
        # log in with other fields (amex / isracard: id + card6Digits) need one too.
        label = str(cred.get("username") or "")
        if not label or "_" in label:
            raise ValueError(
                f"The {cred.get('companyId', '?')} entry in .config.json needs a \"username\" without underscores. "
                "For providers that log in with other fields (e.g. amex, isracard) any short label will do; "
                "it only names the data file.")
        scraper = f"{cred['companyId']}_{label}"
        anchor = anchors.get(scraper)
        last = anchor["last"] if anchor else None
        n_pending = 0
        if anchor:
            start = last - timedelta(days=config.FETCH_OVERLAP_DAYS)
            if anchor["first_pending"] is not None:
                recheck_from = anchor["first_pending"] - timedelta(days=config.PENDING_RECHECK_MARGIN_DAYS)
                if recheck_from < start:
                    start, n_pending = recheck_from, anchor["pending"]
            cred["startDate"] = start.strftime("%Y-%m-%d")
            why = f" (re-checking {n_pending} pending)" if n_pending else ""
            print(f"✓ {scraper:25s} | EXISTING | Last: {last:%Y-%m-%d} → from: {cred['startDate']}{why}")
        else:
            cred.setdefault("startDate", default_start)
            print(f"⊕ {scraper:25s} | NEW      | Full history from: {cred['startDate']}")
        plan.append({
            "name": scraper, "company": cred["companyId"], "user": cred["username"],
            "kind": "existing" if anchor else "new",
            "last": f"{last:%Y-%m-%d}" if last is not None else None,
            "start": str(cred["startDate"]),
            "pending": n_pending,
        })
    cfg.get("options", {}).pop("startDate", None)
    print("=" * 60 + "\n")
    return plan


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


def _ensure_cal_login_fix() -> None:
    """Re-apply the visaCal login fix if a package install wiped it.

    The fix lives inside ``node_modules`` and is normally restored by this
    project's ``postinstall`` script. npm only runs that script for a plain
    ``npm install``: ``npm install <package>`` replaces the library and leaves the
    fix out, after which the Cal login hangs. The script does nothing when the fix
    is already there, so it is simply run before every scrape.
    """
    script = config.PROJECT_ROOT / "scripts" / "apply-cal-login-fix.cjs"
    if not script.exists():
        return
    try:
        proc = subprocess.run(["node", str(script)], cwd=str(config.PROJECT_ROOT),
                              capture_output=True, text=True, timeout=30)
        print("-I- " + ((proc.stdout + proc.stderr).strip() or "cal-login-fix: no output"))
    except Exception as exc:                                  # never block a fetch over this
        print(f"Warning: could not check the Cal login fix: {exc}")


_NOT_SECRET = ("companyId", "username", "startDate")


def _redact(text: str, cfg: dict) -> str:
    """Blank out credential values in scraper output before it is logged or shown.

    The scraper library sometimes quotes the request it sent in an error message
    (Amex: the ID number and card digits), followed by the provider's whole HTML
    error page. Neither belongs in a log file or a pop-up.
    """
    secrets = {str(value) for cred in cfg.get("credentials", []) for key, value in cred.items()
               if key not in _NOT_SECRET and len(str(value)) >= 4}
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, "[redacted]")
    # An HTML page dumped into the output: keep its <title>, drop the rest.
    def _page(match: re.Match) -> str:
        title = re.search(r"<title>(.*?)</title>", match.group(0), re.S | re.I)
        return f"[HTML page: {title.group(1).strip() if title else 'no title'}]"
    return re.sub(r"<!(?:DOCTYPE|--\[if).*?</html>", _page, text, flags=re.S | re.I)


def load_login_config() -> dict:
    """The bank-login config: the encrypted vault if there is one, else ``.config.json``.

    The decrypted text only ever exists in memory here; nothing is logged.
    """
    if config.CONFIG_VAULT_FILE.exists():
        proc = subprocess.run(
            ["node", str(config.CONFIG_VAULT_TOOL), "decrypt", str(config.CONFIG_VAULT_FILE)],
            cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
        if proc.returncode != 0:
            raise ValueError("Could not open the encrypted login config: "
                             + (proc.stderr.strip().splitlines() or ["unknown error"])[-1])
        return json.loads(proc.stdout)
    if config.CONFIG_FILE.exists():
        return json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))
    raise ValueError(f"No login config found ({config.CONFIG_VAULT_FILE.name} or {config.CONFIG_FILE.name}).")


def run_fetch(data_dir: Path = config.DATA_DIR, skip: set[str] | frozenset[str] = frozenset()) -> FetchResult:
    """Back up data, plan start dates, run the Node scraper.

    ``skip`` names logins (``companyId_username``) to leave out of this run.
    """
    started = datetime.now()
    cfg = load_login_config()
    if skip:
        cfg = {**cfg, "credentials": [c for c in cfg.get("credentials", [])
                                      if f"{c.get('companyId')}_{c.get('username')}" not in skip]}

    plan = _plan_start_dates(cfg, _fetch_anchors(data_dir))

    # Back up the data directory before scraping.
    if config.DATA_BACKUP_DIR.exists():
        shutil.rmtree(config.DATA_BACKUP_DIR)
    shutil.copytree(data_dir, config.DATA_BACKUP_DIR)
    print(f"-I- Data directory backed up to {config.DATA_BACKUP_DIR}")

    _remove_legacy_tmp_config()
    _ensure_cal_login_fix()
    cfg_path = _write_private_config(cfg)
    print("-I- Starting scraping process...\n")
    try:
        proc = subprocess.run(
            ["node", str(config.SCRAPER_ENTRY), str(cfg_path), str(data_dir)],
            cwd=str(config.PROJECT_ROOT), capture_output=True, text=True,
        )
    finally:
        cfg_path.unlink(missing_ok=True)
    out, err = _redact(proc.stdout or "", cfg), _redact(proc.stderr or "", cfg)
    print(out, err)
    print("\n===== END Fetch Data ==========")
    return FetchResult(out, err, proc.returncode, plan, started, datetime.now())


# --- Turning the scraper's output into a per-account report -------------------
# src/scrape/scrapeWrapper.js prefixes every line with the login's
# ``companyId_username`` tag; these patterns match what follows that prefix.
_FOUND_RE = re.compile(r"found (\d+) transactions for account number (\S+) \((.*)\)\s*$")
_NEW_RE = re.compile(r"(\d+) new, (\d+) duplicates skipped")
_CLEARED_RE = re.compile(r"(\d+) pending cleared")
_RETRY_RE = re.compile(r"attempt (\d+)/(\d+) failed")
_FAIL_MARK = "scraping failed for the following reason:"

# israeli-bank-scrapers error types -> something a person can act on.
_ERROR_LABELS = {
    "INVALID_PASSWORD": "Wrong username or password",
    "CHANGE_PASSWORD": "The provider asks for a password change",
    "ACCOUNT_BLOCKED": "The account is blocked",
    "TIMEOUT": "Login timed out",
    "TWO_FACTOR_RETRIEVER_MISSING": "A two-factor code is required",
    "GENERIC": "Scraper error",
    "GENERAL_ERROR": "Scraper error",
}
# Signs that the provider's bot protection answered instead of the provider.
_BLOCKED_MARKS = ("cloudflare", "you have been blocked", "captcha page", "radware")


def _clip(text: str, limit: int = 300) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def summarize_fetch(result: FetchResult) -> dict:
    """Per-login / per-account report of one Fetch, built from the scraper output.

    ``logins`` holds one entry per configured login with ``status``
    (``ok`` / ``failed`` / ``not_run``), ``attempts``, an ``error`` label plus
    ``error_detail`` when it failed, and ``accounts``: one row per card or bank
    account with ``found`` / ``new`` / ``duplicates`` counts and ``pending_cleared``
    (stored pending rows the provider no longer lists). ``totals`` adds them up
    and ``fatal`` is set when the scraper process itself died.
    """
    lines = result.stdout.splitlines() + result.stderr.splitlines()
    logins: list[dict] = []
    for item in result.plan:
        prefix = item["name"] + " - "
        entry = {**item, "status": "not_run", "attempts": 1, "error": None,
                 "error_detail": None, "accounts": []}
        if any(line.strip() == f"Working on - {item['name']}" for line in lines):
            entry["status"] = "ok"
        for number, line in enumerate(lines):
            if not line.startswith(prefix):
                continue
            rest = line[len(prefix):]
            found = _FOUND_RE.match(rest)
            if found:
                n_found, account, detail = int(found.group(1)), found.group(2), found.group(3)
                new_dup = _NEW_RE.search(detail)
                if new_dup:
                    n_new, n_dup = int(new_dup.group(1)), int(new_dup.group(2))
                elif "new file" in detail:
                    n_new, n_dup = n_found, 0
                else:                                   # "all duplicates, nothing added"
                    n_new, n_dup = 0, n_found
                cleared = _CLEARED_RE.search(detail)
                entry["accounts"].append({"account": account, "found": n_found, "new": n_new,
                                          "duplicates": n_dup, "created": "new file" in detail,
                                          "pending_cleared": int(cleared.group(1)) if cleared else 0})
                entry["status"] = "ok"
                continue
            retry = _RETRY_RE.match(rest)
            if retry:
                entry["attempts"] = max(entry["attempts"], int(retry.group(1)) + 1)
                continue
            if rest.startswith(_FAIL_MARK):
                reason = rest[len(_FAIL_MARK):].strip()
                code, _, message = reason.partition(":")
                code = code.strip()
                known = code in _ERROR_LABELS or code.isupper()
                entry["status"] = "failed"
                entry["error"] = _ERROR_LABELS.get(code, code.replace("_", " ").capitalize()) if known else "Scraper error"
                detail = _clip(message if known else reason)
                context = " ".join(lines[number:number + 12]).lower()   # the error plus what follows it
                if any(mark in context for mark in _BLOCKED_MARKS):
                    entry["error"] = "Blocked by the provider's bot protection"
                entry["error_detail"] = None if detail.lower() in ("", "undefined", "null") else detail
        logins.append(entry)

    accounts = [a for login in logins for a in login["accounts"]]
    totals = {
        "logins": len(logins),
        "ok": sum(login["status"] == "ok" for login in logins),
        "failed": sum(login["status"] == "failed" for login in logins),
        "not_run": sum(login["status"] == "not_run" for login in logins),
        "accounts": len(accounts),
        "found": sum(a["found"] for a in accounts),
        "new": sum(a["new"] for a in accounts),
        "pending_cleared": sum(a["pending_cleared"] for a in accounts),
    }
    fatal = None
    if result.returncode != 0 or (logins and totals["not_run"] == len(logins)):
        tail = [line for line in result.stderr.splitlines() if line.strip()][-3:]
        fatal = _clip(" / ".join(tail)) or f"The scraper exited with code {result.returncode}."
    return {
        "started": result.started.strftime("%Y-%m-%d %H:%M"),
        "duration_s": max(0, int((result.finished - result.started).total_seconds())),
        "logins": logins, "totals": totals, "fatal": fatal,
    }


def failed_fetch_summary(exc: Exception) -> dict:
    """Summary for a Fetch that could not even start (config unreadable, node missing...)."""
    return {
        "started": datetime.now().strftime("%Y-%m-%d %H:%M"), "duration_s": 0, "logins": [],
        "totals": {"logins": 0, "ok": 0, "failed": 0, "not_run": 0, "accounts": 0, "found": 0, "new": 0,
                   "pending_cleared": 0},
        "fatal": _clip(f"{type(exc).__name__}: {exc}"),
    }
