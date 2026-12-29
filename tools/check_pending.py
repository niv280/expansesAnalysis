"""Offline checks for the pending-transaction handling (synthetic data only).

Covers the loader safety net, the fetch planner and the Fetch-summary parser.
Run:  python3 tools/check_pending.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard import config, loader, scraper  # noqa: E402

HEADER = "identifier,date,chargedAmount,originalCurrency,type,category,description,status,memo"


def frame(rows: list[tuple]) -> pd.DataFrame:
    """rows: (identifier, date, amount, description, status[, memo])"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "transactions_x_y_1.csv"
        write_csv(path, rows)
        return loader._load_csv(path)


def write_csv(path: Path, rows: list[tuple]) -> None:
    lines = [HEADER, "# scrape 2030-03-01 10:00 | requested 2030-01-01..2030-03-01 | data none | 0 found, 0 new, 0 duplicates"]
    for row in rows:
        ident, date, amount, desc, status = row[:5]
        memo = row[5] if len(row) > 5 else ""
        lines.append(f'{ident},{date},{amount},ILS,normal,,"{desc}",{status},{memo}')
    path.write_text("\n".join(lines), encoding="utf-8")


def kept(df: pd.DataFrame) -> list[tuple]:
    out = loader._drop_superseded_pending(df)
    return sorted((str(r.date)[:10], float(r.chargedAmount), r.status) for r in out.itertuples())


class LoaderSafetyNet(unittest.TestCase):
    def test_settled_twin_hides_the_pending_row(self):
        df = frame([
            ("", "2030-03-05T13:55:14.000Z", -215, "MOBILE CO", "pending", "הסכום לא סופי"),
            (5551, "2030-03-09T11:58:10.000Z", -215, "MOBILE CO", "completed"),
            (5552, "2030-03-10T08:00:00.000Z", -40, "Bakery", "completed"),
        ])
        self.assertEqual(kept(df), [("2030-03-09", -215.0, "completed"), ("2030-03-10", -40.0, "completed")])

    def test_cut_off_description_still_matches(self):
        df = frame([
            ("", "2030-03-01T21:00:00.000Z", 946, "415Insurance Co o", "pending"),
            (63, "2030-03-01T21:00:00.000Z", 946, "415 Insurance Co one-off", "completed"),
        ])
        self.assertEqual(kept(df), [("2030-03-01", 946.0, "completed")])

    def test_one_settled_row_hides_only_one_pending_row(self):
        df = frame([
            ("", "2030-03-01T01:31:45.000Z", -3250, "Kindergarten", "pending"),
            ("", "2030-03-01T01:57:11.000Z", -3250, "Kindergarten", "pending"),
            (9, "2030-03-02T09:00:00.000Z", -3250, "Kindergarten", "completed"),
        ])
        self.assertEqual([status for _, _, status in kept(df)], ["pending", "completed"])

    def test_pending_without_a_twin_stays(self):
        df = frame([
            ("", "2030-03-01T07:36:37.000Z", -14, "Cafe A", "pending"),
            (1, "2030-02-25T09:12:58.000Z", -14, "Bakery B", "completed"),      # same amount, other merchant
            (2, "2030-01-01T09:00:00.000Z", -14, "Cafe A", "completed"),        # same merchant, months earlier
        ])
        self.assertEqual(len(kept(df)), 3)

    def test_repeated_copies_of_one_pending_row_collapse(self):
        df = frame([(105, f"2030-03-02T0{h}:17:59.000Z", -723.64, "Card bill", "pending") for h in range(6)]
                   + [(105, "2030-07-02T08:54:51.000Z", -361.5, "Card bill", "pending")])
        out = loader._drop_superseded_pending(df)
        self.assertEqual(sorted(out["chargedAmount"]), [-723.64, -361.5])
        self.assertEqual(str(out.loc[out["chargedAmount"] == -723.64, "date"].iloc[0])[:13], "2030-03-02T05")

    def test_amount_not_final_may_settle_a_little_off(self):
        rows = [
            ("", "2030-03-01T19:41:08.000Z", -336.29, "Grocer online", "pending", "הסכום לא סופי"),
            (7, "2030-03-03T06:44:23.000Z", -328.39, "Grocer online", "completed"),
            (8, "2030-03-11T09:38:56.000Z", -312.97, "Grocer online", "completed"),
        ]
        self.assertEqual([s for _, _, s in kept(frame(rows))], ["completed", "completed"])
        # without Cal's "not final" note the amounts must agree exactly
        plain = [rows[0][:5], rows[1], rows[2]]
        self.assertEqual(len(kept(frame(plain))), 3)
        # and a difference beyond the tolerance is another purchase
        far = [rows[0], (7, "2030-03-03T06:44:23.000Z", -250, "Grocer online", "completed")]
        self.assertEqual(len(kept(frame(far))), 2)

    def test_frames_without_pending_rows_are_untouched(self):
        df = frame([(1, "2030-03-02T10:00:00.000Z", -10, "Shop", "completed")])
        self.assertIs(loader._drop_superseded_pending(df), df)


class FetchPlanner(unittest.TestCase):
    TODAY = pd.Timestamp("2030-03-20")

    def plan(self, files: dict[str, list[tuple]], creds: list[tuple[str, str]]):
        with tempfile.TemporaryDirectory() as tmp:
            for name, rows in files.items():
                write_csv(Path(tmp) / f"transactions_{name}.csv", rows)
            anchors = scraper._fetch_anchors(Path(tmp), today=self.TODAY)
        cfg = {"options": {"startDate": "2029-01-01"},
               "credentials": [{"companyId": c, "username": u} for c, u in creds]}
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            plan = scraper._plan_start_dates(cfg, anchors)
        return plan, cfg

    def test_overlap_before_the_last_settled_transaction(self):
        plan, cfg = self.plan({"bank_me_1": [(1, "2030-03-10T21:00:00.000Z", -10, "Shop", "completed")]}, [("bank", "me")])
        self.assertEqual(plan[0]["start"], "2030-03-03")          # 7 days before the 10th
        self.assertEqual((plan[0]["kind"], plan[0]["last"], plan[0]["pending"]), ("existing", "2030-03-10", 0))
        self.assertEqual(cfg["credentials"][0]["startDate"], "2030-03-03")
        self.assertNotIn("startDate", cfg["options"])

    def test_a_pending_row_pulls_the_start_back_and_is_not_the_anchor(self):
        plan, _ = self.plan({
            "card_me_1": [(1, "2030-03-10T10:00:00.000Z", -10, "Shop", "completed"),
                          ("", "2030-03-18T10:00:00.000Z", -20, "Late", "pending")],      # newer than any settled row
            "card_me_2": [(2, "2030-03-01T10:00:00.000Z", -10, "Shop", "completed"),
                          ("", "2030-01-15T10:00:00.000Z", -3250, "Old", "pending")],
        }, [("card", "me")])
        self.assertEqual(plan[0]["last"], "2030-03-10")           # the settled row, not the pending one
        self.assertEqual(plan[0]["start"], "2030-01-08")          # 7 days before the oldest pending row
        self.assertEqual(plan[0]["pending"], 2)

    def test_very_old_pending_rows_are_ignored(self):
        plan, _ = self.plan({"card_me_1": [(1, "2030-03-10T10:00:00.000Z", -10, "Shop", "completed"),
                                           ("", "2027-09-19T09:16:06.000Z", 0, "Ancient", "pending")]}, [("card", "me")])
        self.assertEqual((plan[0]["start"], plan[0]["pending"]), ("2030-03-03", 0))

    def test_an_entry_without_a_usable_label_is_refused_with_a_clear_message(self):
        for creds in ([{"companyId": "amex", "id": "1", "card6Digits": "2", "password": "x"}],
                      [{"companyId": "amex", "username": "my_card"}]):
            with self.assertRaisesRegex(ValueError, "amex entry .* needs a \"username\""):
                scraper._plan_start_dates({"options": {}, "credentials": creds}, {})

    def test_new_login_uses_its_configured_start(self):
        plan, cfg = self.plan({}, [("bank", "new")])
        self.assertEqual((plan[0]["kind"], plan[0]["start"], plan[0]["last"]), ("new", "2029-01-01", None))


class FetchSummary(unittest.TestCase):
    def test_pending_cleared_is_reported(self):
        plan = [{"name": "card_me", "company": "card", "user": "me", "kind": "existing",
                 "last": "2030-03-10", "start": "2030-01-08", "pending": 2}]
        out = "\n".join([
            "Working on - card_me",
            "card_me - found 9 transactions for account number 1111 (3 new, 6 duplicates skipped, 2 pending cleared)",
            "card_me - found 4 transactions for account number 2222 (all duplicates, nothing added, 1 pending cleared)",
            "card_me - found 5 transactions for account number 3333 (2 new, 3 duplicates skipped)",
            "card_me - found 1 transactions for account number 4444 (new file created)",
        ])
        result = scraper.FetchResult(out, "", 0, plan, datetime(2030, 3, 20, 10), datetime(2030, 3, 20, 10, 2))
        summary = scraper.summarize_fetch(result)
        accounts = {a["account"]: a for a in summary["logins"][0]["accounts"]}
        self.assertEqual([(a["found"], a["new"], a["duplicates"], a["pending_cleared"]) for a in accounts.values()],
                         [(9, 3, 6, 2), (4, 0, 4, 1), (5, 2, 3, 0), (1, 1, 0, 0)])
        self.assertEqual((summary["totals"]["new"], summary["totals"]["pending_cleared"]), (6, 3))
        self.assertEqual(scraper.failed_fetch_summary(RuntimeError("x"))["totals"]["pending_cleared"], 0)


if __name__ == "__main__":
    assert config.FETCH_OVERLAP_DAYS == 7 and config.PENDING_RECHECK_MARGIN_DAYS == 7, "tests assume the default windows"
    unittest.main(verbosity=1)
