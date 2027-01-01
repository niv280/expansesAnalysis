#!/usr/bin/env python3
"""Offline checks for the automatic Fetch (no bank login, no real data touched).

    python3 tools/check_autofetch.py
"""
from __future__ import annotations

import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dashboard import autofetch, config, scraper  # noqa: E402

FAILED: list[str] = []
TOTAL = 0


def check(name: str, ok: bool) -> None:
    global TOTAL
    TOTAL += 1
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        FAILED.append(name)


def summary(statuses: dict[str, str], new: int = 0) -> dict:
    logins = [{"name": n, "status": s, "error": "Invalid password" if s == "failed" else None,
               "accounts": [{"new": new}] if s == "ok" else []} for n, s in statuses.items()]
    return {"logins": logins, "fatal": None,
            "totals": {"logins": len(logins), "ok": sum(s == "ok" for s in statuses.values()),
                       "failed": sum(s == "failed" for s in statuses.values()), "not_run": 0, "new": new}}


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="autofetch-check-"))
    config.FETCH_STATUS_FILE = tmp / "fetch_status.json"
    config.AUTO_FETCH, config.AUTO_FETCH_HOUR, config.AUTO_FETCH_MAX_FAILURES = True, 7, 2
    day = datetime(2027, 1, 5, 9, 0)

    # --- when is the daily run due ---
    check("due when nothing was ever fetched", autofetch.is_due({}, day))
    check("not due before the configured hour", not autofetch.is_due({}, day.replace(hour=6)))
    check("not due when a Fetch was already attempted today",
          not autofetch.is_due({"last_attempt": "2027-01-05T00:30"}, day))
    check("due when the last attempt was yesterday", autofetch.is_due({"last_attempt": "2027-01-04T23:50"}, day))
    config.AUTO_FETCH = False
    check("never due when switched off", not autofetch.is_due({}, day))
    config.AUTO_FETCH = True

    # --- failure streaks and pausing ---
    st = autofetch.record(summary({"leumi_a": "ok", "max_b": "failed"}, new=3), "auto", day, previous={})
    check("one failure does not pause a login", autofetch.paused_logins(st) == set())
    st = autofetch.record(summary({"leumi_a": "ok", "max_b": "failed"}), "auto", day, previous=st)
    check("two failures in a row pause that login only", autofetch.paused_logins(st) == {"max_b"})
    st3 = autofetch.record(summary({"leumi_a": "ok"}), "auto", day, previous=st)          # max_b was skipped
    check("a skipped login stays paused", autofetch.paused_logins(st3) == {"max_b"})
    st4 = autofetch.record(summary({"leumi_a": "ok", "max_b": "ok"}), "manual", day, previous=st3)
    check("a successful manual Fetch lifts the pause", autofetch.paused_logins(st4) == set())

    # --- fetch_once: what is skipped, what is recorded, one at a time ---
    calls: list[set] = []
    real_run, real_sum = autofetch.run_fetch, autofetch.summarize_fetch
    autofetch.run_fetch = lambda skip=frozenset(): calls.append(set(skip)) or "result"
    autofetch.summarize_fetch = lambda result: summary({"leumi_a": "ok"}, new=1)
    try:
        autofetch._save_status(st)                                   # max_b is paused on disk
        autofetch.fetch_once("auto")
        check("an automatic Fetch leaves out the paused login", calls[-1] == {"max_b"})
        saved = autofetch.load_status()
        check("the outcome is written to the status file",
              saved.get("trigger") == "auto" and saved.get("skipped") == ["max_b"] and saved["totals"]["new"] == 1)
        autofetch.fetch_once("manual")
        check("a manual Fetch tries every login", calls[-1] == set())
        autofetch._LOCK.acquire()
        try:
            try:
                autofetch.fetch_once("manual")
                busy = False
            except autofetch.FetchBusy:
                busy = True
        finally:
            autofetch._LOCK.release()
        check("a second Fetch is refused while one is running", busy and len(calls) == 2)

        def boom(skip=frozenset()):
            raise ValueError("no config")
        autofetch.run_fetch = boom
        out = autofetch.fetch_once("auto")
        check("a Fetch that cannot start is recorded, not raised",
              bool(out["fatal"]) and autofetch.load_status().get("fatal") == out["fatal"])
    finally:
        autofetch.run_fetch, autofetch.summarize_fetch = real_run, real_sum

    # --- run_fetch(skip=...) really drops those logins before anything else happens ---
    seen: dict = {}

    class Stop(Exception):
        pass

    def fake_plan(cfg, anchors):
        seen["names"] = [f"{c['companyId']}_{c['username']}" for c in cfg["credentials"]]
        raise Stop
    real_load, real_plan = scraper.load_login_config, scraper._plan_start_dates
    scraper.load_login_config = lambda: {"options": {}, "credentials": [
        {"companyId": "leumi", "username": "a"}, {"companyId": "max", "username": "b"}]}
    scraper._plan_start_dates = fake_plan
    try:
        try:
            scraper.run_fetch(data_dir=tmp, skip={"max_b"})
        except Stop:
            pass
    finally:
        scraper.load_login_config, scraper._plan_start_dates = real_load, real_plan
    check("skipped logins never reach the scraper", seen.get("names") == ["leumi_a"])

    # --- the line shown in the dashboard ---
    text, attention = autofetch.status_line({}, day)
    check("status line before any Fetch", "once a day" in text and not attention)
    text, attention = autofetch.status_line(autofetch.record(summary({"leumi_a": "ok"}, new=4), "auto", day, previous={}), day)
    check("status line after a clean automatic Fetch",
          text == "Last Fetch: today 09:00 (automatic) · 1/1 logins OK · 4 new" and not attention)
    text, attention = autofetch.status_line(st, day)
    check("status line names a failed and paused login", "failed: max (Invalid password)" in text
          and "paused for automatic runs: max" in text and attention)
    text, attention = autofetch.status_line({"last_attempt": "2027-01-01T08:00", "trigger": "auto",
                                             "totals": {"logins": 1, "ok": 1, "new": 0}, "logins": {}}, day)
    check("status line flags stale data", "4 days ago" in text and attention)

    print(f"\n{'OK' if not FAILED else 'FAILED'}: {TOTAL - len(FAILED)}/{TOTAL}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
