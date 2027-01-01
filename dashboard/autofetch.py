"""Automatic daily Fetch, plus the record of the last Fetch shown in the dashboard.

The desktop dashboard starts one background thread (``start``). Once a day, at the
first opportunity after ``config.AUTO_FETCH_HOUR`` while the computer is on, it runs
the same Fetch the button runs. Two rules keep it from harming an account:

* at most one automatic attempt per day, whatever the outcome (no retry loops);
* a login that failed ``config.AUTO_FETCH_MAX_FAILURES`` times in a row is left out
  of automatic runs until a manual Fetch of it succeeds, because repeated failed
  logins are what gets a bank account locked.

The outcome of every Fetch, manual or automatic, is written to
``data/fetch_status.json`` so both the desktop and the browser dashboard can show it.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta

from . import config
from .scraper import failed_fetch_summary, run_fetch, summarize_fetch

_LOCK = threading.Lock()          # one Fetch at a time, manual or automatic
_CHECK_EVERY_S = 300


class FetchBusy(RuntimeError):
    """Another Fetch is already running."""


# --- the status file ------------------------------------------------------------
def load_status() -> dict:
    try:
        status = json.loads(config.FETCH_STATUS_FILE.read_text(encoding="utf-8"))
        return status if isinstance(status, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_status(status: dict) -> None:
    tmp = config.FETCH_STATUS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(config.FETCH_STATUS_FILE)


def record(summary: dict, trigger: str, now: datetime | None = None, previous: dict | None = None) -> dict:
    """Fold one Fetch summary into the status: totals plus per-login failure streaks."""
    now = now or datetime.now()
    previous = load_status() if previous is None else previous
    logins = dict(previous.get("logins", {}))
    for login in summary["logins"]:
        old = logins.get(login["name"], {})
        entry = {"status": login["status"], "error": login.get("error"),
                 "new": sum(a["new"] for a in login["accounts"]),
                 "failures": old.get("failures", 0), "last_ok": old.get("last_ok")}
        if login["status"] == "ok":
            entry["failures"], entry["last_ok"] = 0, now.isoformat(timespec="minutes")
        elif login["status"] == "failed":
            entry["failures"] += 1
        logins[login["name"]] = entry
    status = {
        "last_attempt": now.isoformat(timespec="minutes"), "trigger": trigger,
        "totals": summary["totals"], "fatal": summary["fatal"],
        "skipped": sorted(summary.get("skipped", [])), "logins": logins,
    }
    return status


def paused_logins(status: dict) -> set[str]:
    """Logins left out of automatic runs after too many failures in a row."""
    return {name for name, entry in status.get("logins", {}).items()
            if entry.get("failures", 0) >= config.AUTO_FETCH_MAX_FAILURES}


def is_due(status: dict, now: datetime | None = None) -> bool:
    """True when today's automatic Fetch has not been attempted yet and the hour has come."""
    now = now or datetime.now()
    if not config.AUTO_FETCH or now.hour < config.AUTO_FETCH_HOUR:
        return False
    last = status.get("last_attempt")
    try:
        return not last or datetime.fromisoformat(last).date() < now.date()
    except ValueError:
        return True


# --- running a Fetch ------------------------------------------------------------
def fetch_once(trigger: str) -> dict:
    """Run one Fetch and record it. ``trigger`` is ``"manual"`` or ``"auto"``.

    A manual Fetch tries every login; an automatic one leaves out paused logins.
    Raises ``FetchBusy`` if a Fetch is already in progress.
    """
    if not _LOCK.acquire(blocking=False):
        raise FetchBusy("A Fetch is already running. Wait for it to finish.")
    try:
        before = load_status()
        skip = paused_logins(before) if trigger == "auto" else set()
        try:
            summary = summarize_fetch(run_fetch(skip=skip))
        except Exception as exc:  # config unreadable, node missing, backup failed...
            summary = failed_fetch_summary(exc)
        summary["skipped"] = sorted(skip)
        try:
            _save_status(record(summary, trigger, previous=before))
        except OSError as exc:
            print(f"[auto-fetch] could not write {config.FETCH_STATUS_FILE.name}: {exc}")
        return summary
    finally:
        _LOCK.release()


def _loop(state) -> None:
    time.sleep(60)                                    # let the server finish starting
    tried_on = None                                   # second guard: never twice a day, even if
    while True:                                       # the status file cannot be written
        try:
            if tried_on != datetime.now().date() and is_due(load_status()):
                tried_on = datetime.now().date()
                print(f"[auto-fetch] starting the daily Fetch at {datetime.now():%Y-%m-%d %H:%M}")
                summary = fetch_once("auto")
                state.reload()
                state.detect_transfers()
                totals = summary["totals"]
                print(f"[auto-fetch] done: {totals['ok']}/{totals['logins']} logins ok, {totals['new']} new"
                      + (f", fatal: {summary['fatal']}" if summary["fatal"] else ""))
        except FetchBusy:
            pass                                      # a manual Fetch is running; it counts for today
        except Exception as exc:  # noqa: BLE001 - the thread must survive anything
            print(f"[auto-fetch] skipped: {type(exc).__name__}: {exc}")
        time.sleep(_CHECK_EVERY_S)


def start(state) -> None:
    """Start the background thread (desktop only; a no-op when disabled)."""
    if config.AUTO_FETCH:
        threading.Thread(target=_loop, args=(state,), name="auto-fetch", daemon=True).start()
        print(f"[auto-fetch] enabled: once a day, first chance after {config.AUTO_FETCH_HOUR:02d}:00")


# --- what the dashboard shows ---------------------------------------------------
def _when(stamp: str, now: datetime) -> str:
    moment = datetime.fromisoformat(stamp)
    if moment.date() == now.date():
        return f"today {moment:%H:%M}"
    if moment.date() == now.date() - timedelta(days=1):
        return f"yesterday {moment:%H:%M}"
    return f"{moment:%d %b %H:%M}"


def status_line(status: dict | None = None, now: datetime | None = None) -> tuple[str, bool]:
    """One line about the last Fetch, and whether it needs attention."""
    status = load_status() if status is None else status
    now = now or datetime.now()
    if not status.get("last_attempt"):
        if config.WEB:
            return "No Fetch recorded yet. Fetch runs on the home computer.", False
        return (f"Automatic Fetch is on: once a day, first chance after {config.AUTO_FETCH_HOUR:02d}:00."
                if config.AUTO_FETCH else "Automatic Fetch is off."), False
    totals = status.get("totals", {})
    kind = "automatic" if status.get("trigger") == "auto" else "manual"
    parts = [f"Last Fetch: {_when(status['last_attempt'], now)} ({kind})"]
    failed = [f"{name.split('_')[0]} ({entry.get('error') or 'failed'})"
              for name, entry in status.get("logins", {}).items() if entry.get("status") == "failed"]
    if status.get("fatal") and not totals.get("ok"):
        parts.append("did not run")
    else:
        tried = totals.get("logins", 0)
        parts.append(f"{totals.get('ok', 0)}/{tried} logins OK")
        parts.append(f"{totals.get('new', 0)} new")
    if failed:
        parts.append("failed: " + ", ".join(failed))
    paused = sorted(paused_logins(status))
    if paused:
        parts.append("paused for automatic runs: " + ", ".join(p.split("_")[0] for p in paused)
                     + " (press Fetch to retry)")
    age_days = (now.date() - datetime.fromisoformat(status["last_attempt"]).date()).days
    if age_days >= 3:
        parts.append(f"{age_days} days ago")
    attention = bool(failed or paused or age_days >= 3 or (status.get("fatal") and not totals.get("ok")))
    return " · ".join(parts), attention
