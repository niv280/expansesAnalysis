"""Month alignment: count a once-a-month payment in the month it belongs to.

A salary for March can arrive on 31 March or on 2 April; rent for February can
leave on 30 January. Counted by their own date, one month then shows the payment
twice and the month next to it not at all.

One rule, applied to every row of every account (no list of categories or
descriptions):

1. A month holds exactly two rows with the same description and the same sign,
   and the month directly before or after holds none.
2. The row nearest to that empty month lies within ``BOUNDARY_DAYS`` of it.
3. The description behaves like a monthly payment: of the ``SURROUNDING_MONTHS``
   nearest other months, at least ``MIN_REGULAR_MONTHS`` hold exactly one row,
   and the row is of the usual size for it (within ``AMOUNT_FACTOR`` times the
   typical amount of those months). This keeps a small one-off under a common
   description ("digital transfer") from being taken for the monthly payment.

Such a row is *counted* in the empty month. (When the month next door is not
empty but holds one row at the same edge -- a payment late two months running --
each of them shifts by one month, up to the first empty month.) Nothing about the row itself
changes: ``datetime`` stays the real date, and only ``month_date`` -- the column
the month and year totals use -- points into the other month. The scraper's
files are never touched; what was moved is written to ``month_alignment.json``
next to them, and that file is rebuilt from the data on every load.
"""
from __future__ import annotations

import calendar
import json
import re
from pathlib import Path

import pandas as pd

from . import config

BOUNDARY_DAYS = config.ALIGN_BOUNDARY_DAYS
SURROUNDING_MONTHS = config.ALIGN_SURROUNDING_MONTHS
MIN_REGULAR_MONTHS = config.ALIGN_MIN_REGULAR_MONTHS
AMOUNT_FACTOR = config.ALIGN_AMOUNT_FACTOR
MAX_CHAIN = 3          # a payment late this many months running is still followed


def _norm(text) -> str:
    return re.sub(r"[\s\"'.,\-]+", "", str(text)).lower()


def _surrounding(lo: pd.Period, hi: pd.Period, first: pd.Period, last: pd.Period) -> list[pd.Period]:
    """The nearest other months around the pair ``lo``/``hi``, inside the data."""
    before = [lo - i for i in range(1, SURROUNDING_MONTHS + 1) if lo - i >= first]
    after = [hi + i for i in range(1, SURROUNDING_MONTHS + 1) if hi + i <= last]
    half = SURROUNDING_MONTHS // 2
    take_before = min(len(before), max(half, SURROUNDING_MONTHS - len(after)))
    take_after = min(len(after), SURROUNDING_MONTHS - take_before)
    return before[:take_before] + after[:take_after]


def find_moves(df: pd.DataFrame, keep_in_place: frozenset[str] = frozenset()) -> dict:
    """Rows of one account to count in another month: ``{row index: Period}``."""
    if df.empty:
        return {}
    month = df["datetime"].dt.to_period("M")
    first, last = month.min(), month.max()
    sign = df["chargedAmount"].map(lambda v: "+" if v > 0 else "-")
    key = df["description"].map(_norm)
    moves: dict = {}

    for (name, _), group in df.groupby([key, sign], sort=False):
        if len(group) < MIN_REGULAR_MONTHS + 2 or name in keep_in_place:
            continue
        group = group.sort_values("datetime")
        counted = {idx: month[idx] for idx in group.index}          # month each row counts in

        def count(m):
            return sum(1 for v in counted.values() if v == m)

        def regular(a, b, idx):
            around = _surrounding(min(a, b), max(a, b), first, last)
            single = [m for m in around if count(m) == 1]
            if len(single) < MIN_REGULAR_MONTHS:
                return False
            # ...and the row is of the usual size for this payment.
            usual = group.loc[[i for i in group.index if counted[i] in single], "chargedAmount"].abs().median()
            size = abs(group.at[idx, "chargedAmount"])
            return usual > 0 and usual / AMOUNT_FACTOR <= size <= usual * AMOUNT_FACTOR

        def days_from_edge(idx, forward):
            when = group.at[idx, "datetime"]
            return (calendar.monthrange(when.year, when.month)[1] - when.day) if forward else when.day - 1

        def chain(m, idx, step):
            """Rows to shift one month in direction ``step`` so ``idx`` leaves ``m``.

            Normally just ``idx``, into the empty month next door. When that month
            holds one row which itself sits at the same edge (a payment that was
            late two months running), the shift carries on until an empty month.
            """
            rows, k = [idx], m + step
            while True:
                if rows[-1] in moves or days_from_edge(rows[-1], step > 0) >= BOUNDARY_DAYS:
                    return None
                if not first <= k <= last:
                    return None
                there = [i for i in group.index if counted[i] == k]
                if not there:
                    return rows if regular(m, k, idx) else None
                if len(there) != 1 or len(rows) >= MAX_CHAIN:
                    return None
                rows.append(there[0])
                k += step

        for m in sorted(set(counted.values())):                      # oldest month first
            here = [idx for idx in group.index if counted[idx] == m]
            if len(here) != 2:
                continue
            early, late = here
            # A late payment for the month before (the common case) is tried first.
            rows, step = chain(m, early, -1), -1
            if rows is None:
                rows, step = chain(m, late, +1), +1
            for idx in rows or []:
                counted[idx] = counted[idx] + step
                moves[idx] = counted[idx]
    return moves


def align(df: pd.DataFrame, keep_in_place: frozenset[str] = frozenset()) -> pd.DataFrame:
    """Add ``month_date`` (the date used for month totals) to one account's rows."""
    df = df.copy()
    df["month_date"] = df["datetime"]
    for idx, target in find_moves(df, keep_in_place).items():
        real = df.at[idx, "datetime"]
        # Earlier month: its last day. Later month: its first day.
        df.at[idx, "month_date"] = (target.end_time.normalize() if target < real.to_period("M")
                                    else target.start_time)
    return df


def month_dates(df: pd.DataFrame) -> pd.Series:
    """The date each row is counted under (its real date unless it was moved)."""
    return df["month_date"] if "month_date" in df.columns else df["datetime"]


def moved_rows(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "month_date" not in df.columns:
        return df.iloc[0:0]
    return df[df["month_date"] != df["datetime"]]


def note(row) -> str:
    """Text shown next to a moved row, '' for every other row."""
    real, counted = row.get("datetime"), row.get("month_date")
    if counted is None or pd.isna(counted) or counted == real:
        return ""
    return f"Counted in {counted.strftime('%b %Y')} (automatic month alignment)"


# --- the record next to the data ------------------------------------------------
def load_keep_in_place(path: Path = None) -> frozenset[str]:
    """Descriptions the user listed under ``keep_in_place``: never moved."""
    path = path or config.MONTH_ALIGNMENT_FILE
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return frozenset(_norm(d) for d in data.get("keep_in_place", []))
    except Exception:
        return frozenset()


def write_record(frames: dict[str, pd.DataFrame], path: Path = None) -> bool:
    """Write which rows were moved, and where to. True when the file changed.

    The file is a record of what the rule did with the current data, rebuilt on
    every load; only ``keep_in_place`` is the user's to edit. The browser version
    works the moves out the same way and does not write.
    """
    path = Path(path or config.MONTH_ALIGNMENT_FILE)
    keep: list = []
    try:
        keep = list(json.loads(path.read_text(encoding="utf-8")).get("keep_in_place", []))
    except Exception:
        pass
    moved = []
    for account, df in frames.items():
        for _, row in moved_rows(df).sort_values("datetime").iterrows():
            ident = row.get("identifier")
            moved.append({
                "account": account,
                "date": row["datetime"].strftime("%Y-%m-%d"),
                "description": str(row["description"]),
                "amount": round(float(row["chargedAmount"]), 2),
                "identifier": "" if pd.isna(ident) else str(ident),
                "counted_in": row["month_date"].strftime("%Y-%m"),
            })
    record = {
        "about": ("Rows counted in the month next to their own date, so that a once-a-month "
                  "payment shows once in every month. Written by the dashboard on every load; "
                  "the transaction files themselves keep the real dates. To stop a description "
                  "from being moved, add it to keep_in_place."),
        "rule": {"boundary_days": BOUNDARY_DAYS, "surrounding_months": SURROUNDING_MONTHS,
                 "min_regular_months": MIN_REGULAR_MONTHS, "amount_factor": AMOUNT_FACTOR},
        "keep_in_place": keep,
        "moved": moved,
    }
    text = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    try:
        if path.exists() and path.read_text(encoding="utf-8") == text:
            return False
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception as exc:                      # a record that cannot be written never blocks the app
        print(f"Warning: could not write {path.name}: {exc}")
        return False
