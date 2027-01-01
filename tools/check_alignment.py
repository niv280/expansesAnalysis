"""Offline checks for dashboard/alignment.py (synthetic data only).

Run:  python3 tools/check_alignment.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from dashboard import alignment, filters, loader  # noqa: E402

PASSED = FAILED = 0


def check(name: str, ok: bool) -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
    else:
        FAILED += 1
        print(f"FAIL: {name}")


def frame(rows) -> pd.DataFrame:
    """rows: (date, amount, description)."""
    df = pd.DataFrame(rows, columns=["date", "chargedAmount", "description"])
    df["identifier"] = range(1, len(df) + 1)
    df["status"] = "completed"
    df["datetime"] = pd.to_datetime(df["date"])
    return df


def moved(df: pd.DataFrame) -> dict:
    out = alignment.align(df)
    return {r["datetime"].strftime("%Y-%m-%d"): r["month_date"].strftime("%Y-%m")
            for _, r in alignment.moved_rows(out).iterrows()}


def monthly(day: int, months, amount=-3000, name="Rent"):
    return [(f"{m}-{day:02d}", amount, name) for m in months]


MONTHS = ["2030-01", "2030-02", "2030-03", "2030-04", "2030-05", "2030-06",
          "2030-07", "2030-08", "2030-09", "2030-10", "2030-11", "2030-12"]
FILLER = [(f"{m}-15", -50, f"Shop {i}") for i, m in enumerate(MONTHS)]    # keeps every month in range


def without(rows, date):
    return [r for r in rows if r[0] != date]


# 1. A late payment: June's salary arrives on 2 July.
salary = without(monthly(28, MONTHS, 9000, "Salary"), "2030-06-28") + [("2030-07-02", 9100, "Salary")]
check("late salary is counted in the empty month before", moved(frame(salary + FILLER)) == {"2030-07-02": "2030-06"})

# 2. An early payment: August's rent leaves on 29 July.
rent = without(monthly(3, MONTHS), "2030-08-03") + [("2030-07-29", -3000, "Rent")]
check("early rent is counted in the empty month after", moved(frame(rent + FILLER)) == {"2030-07-29": "2030-08"})

# 3. Too far from the boundary: 7 July is more than 5 days in.
far = without(monthly(28, MONTHS, 9000, "Salary"), "2030-06-28") + [("2030-07-07", 9000, "Salary")]
check("a row 6 days into the month stays", moved(frame(far + FILLER)) == {})
edge = without(monthly(28, MONTHS, 9000, "Salary"), "2030-06-28") + [("2030-07-05", 9000, "Salary")]
check("a row on day 5 still moves", moved(frame(edge + FILLER)) == {"2030-07-05": "2030-06"})

# 4. Two in a month with both neighbours filled (a bonus): nothing moves.
bonus = monthly(28, MONTHS, 9000, "Salary") + [("2030-07-02", 4000, "Salary")]
check("a second payment with no empty neighbour stays", moved(frame(bonus + FILLER)) == {})

# 5. Not a monthly payment: a shop visited twice, with no once-a-month history.
shop = [("2030-07-02", -80, "Cafe"), ("2030-07-20", -60, "Cafe"), ("2030-03-11", -70, "Cafe")]
check("a description with no monthly history stays", moved(frame(shop + FILLER)) == {})

# 6. Frequent spending never qualifies.
groceries = [(f"{m}-{d:02d}", -200, "Market") for m in MONTHS for d in (2, 9, 16, 23)]
groceries = [r for r in groceries if not r[0].startswith("2030-06")]
check("many rows a month are left alone", moved(frame(groceries + FILLER)) == {})

# 7. A small one-off under a common description is not the monthly payment.
odd = without(monthly(20, MONTHS, -5000, "Transfer"), "2030-06-20") + [("2030-07-03", -120, "Transfer")]
check("a row far from the usual amount stays", moved(frame(odd + FILLER)) == {})

# 8. Income and expenses with one description are separate series.
mixed = monthly(10, MONTHS, -100, "Club") + [("2030-07-02", 100, "Club")]
check("a refund is not paired with the charges", moved(frame(mixed + FILLER)) == {})

# 9. A chain of late payments resolves month by month.
chain = [r for r in monthly(28, MONTHS, 9000, "Salary") if r[0][:7] not in ("2030-06", "2030-07")]
chain += [("2030-07-01", 9000, "Salary"), ("2030-08-01", 9000, "Salary")]
got = moved(frame(chain + FILLER))
check("two late months in a row are both fixed", got == {"2030-07-01": "2030-06", "2030-08-01": "2030-07"})

# 10. The empty month must lie inside the account's data.
start = monthly(28, MONTHS, 9000, "Salary") + [("2030-01-02", 9000, "Salary")]
check("nothing moves to before the data starts", moved(frame(start + FILLER)) == {})

# 11. The real date is untouched and only month totals change.
out = alignment.align(frame(salary + FILLER))
row = out[out["date"] == "2030-07-02"].iloc[0]
check("real date kept", row["datetime"] == pd.Timestamp("2030-07-02"))
check("counted on the last day of June", row["month_date"] == pd.Timestamp("2030-06-30"))
june = filters.filter_period(out, "2030", "06")
july = filters.filter_period(out, "2030", "07")
check("June now holds one salary", (june["description"] == "Salary").sum() == 1)
check("July now holds one salary", (july["description"] == "Salary").sum() == 1)
check("note names the month", alignment.note(row) == "Counted in Jun 2030 (automatic month alignment)")
check("no note on an ordinary row", alignment.note(out.iloc[0]) == "")

# 12. Year boundary.
ny = without(monthly(28, MONTHS, 9000, "Salary"), "2030-12-28")
ny += [("2031-01-02", 9000, "Salary"), ("2031-01-28", 9000, "Salary"), ("2031-01-15", -50, "Shop x")]
got = alignment.align(frame(ny + FILLER))
row = got[got["date"] == "2031-01-02"].iloc[0]
check("a January row can count in December", row["month_date"] == pd.Timestamp("2030-12-31"))
check("year filter follows the counted month",
      (filters.filter_period(got, "2030", "All")["description"] == "Salary").sum() == 12)

# 13. keep_in_place switches a description off.
keep = frozenset({alignment._norm("Salary")})
check("keep_in_place is honoured", alignment.moved_rows(alignment.align(frame(salary + FILLER), keep)).empty)

# 14. The record: written next to the data, stable, and the data file is unchanged.
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    csv = tmp / "transactions_bank_user_1.csv"
    lines = ["identifier,date,chargedAmount,originalCurrency,type,category,description,status,memo"]
    for i, (date, amount, name) in enumerate(salary + FILLER):
        lines.append(f"{i},{date}T10:00:00.000Z,{amount},ILS,normal,,{name},completed,")
    csv.write_text("\n".join(lines), encoding="utf-8")
    before = csv.read_bytes()
    portfolio = loader.load_portfolio(tmp)
    record_path = tmp / "month_alignment.json"
    check("record file written", record_path.exists())
    record = json.loads(record_path.read_text(encoding="utf-8"))
    check("record lists the moved row", [(m["date"], m["counted_in"], m["amount"]) for m in record["moved"]]
          == [("2030-07-02", "2030-06", 9100.0)])
    check("record names the account", record["moved"][0]["account"] == "bank user 1")
    check("data file untouched", csv.read_bytes() == before)
    stamp = record_path.stat().st_mtime_ns
    loader.load_portfolio(tmp)
    check("an unchanged record is not rewritten", record_path.stat().st_mtime_ns == stamp)
    income = portfolio.summary.income
    check("summary income carries the counted month",
          (filters.filter_period(income, "2030", "06")["description"] == "Salary").sum() == 1)

    # The user's keep_in_place survives a rewrite and takes effect.
    record["keep_in_place"] = ["Salary"]
    record_path.write_text(json.dumps(record), encoding="utf-8")
    loader.load_portfolio(tmp)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    check("keep_in_place kept in the file", record["keep_in_place"] == ["Salary"])
    check("keep_in_place empties the moved list", record["moved"] == [])

print(f"OK: {PASSED}/{PASSED + FAILED}" if not FAILED else f"{FAILED} FAILED of {PASSED + FAILED}")
sys.exit(1 if FAILED else 0)
