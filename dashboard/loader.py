"""Data layer: load the per-account transaction CSVs into clean frames.

CSVs remain the source of truth. This module replaces the old ``Transactions``
class and fixes two long-standing issues:

* Income rows no longer leak into the expense frame as ``NaN`` (which used to
  inflate transaction counts and averages).
* Dates are parsed exactly once into a tz-naive ``datetime`` column, so the rest
  of the app never re-parses strings with ``format="mixed"`` all over the place.
* A pending row is not counted next to its own settled version (see
  ``_drop_superseded_pending``).
"""
from __future__ import annotations

import glob
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import alignment, config

# Columns produced by the scraper (order matters for readability only).
STANDARD_COLUMNS = [
    "identifier", "date", "chargedAmount", "originalCurrency",
    "type", "category", "description", "status",
]


def _clean_name(path: str) -> str:
    """``transactions_visaCal_myuser_1234.csv`` -> ``visaCal myuser 1234``."""
    stem = Path(path).name
    m = re.match(r"transactions_(.*)\.csv", stem)
    return m.group(1).replace("_", " ") if m else stem


def _parse_dates(series: pd.Series) -> pd.Series:
    """Parse mixed ISO date strings into tz-naive datetimes.

    We keep the UTC wall-clock (``...Z`` at 22:00 stays the 28th, not the 29th)
    so month/year bucketing matches the historical behaviour of the old
    string-based ``date.str.contains('YYYY-MM')`` filter.
    """
    dt = pd.to_datetime(series, format="mixed", utc=True)
    return dt.dt.tz_localize(None)


def _load_csv(path: str | Path) -> pd.DataFrame:
    """Read one transactions CSV into a normalised frame with a ``datetime`` col."""
    df = pd.read_csv(path, comment="#")

    # The manual-entry file (added_data.csv) uses a different header.
    if "identified" in df.columns and "identifier" not in df.columns:
        df = df.rename(columns={"identified": "identifier"})
    if "category" not in df.columns:
        df["category"] = ""

    df["chargedAmount"] = pd.to_numeric(df["chargedAmount"], errors="coerce")
    df = df.dropna(subset=["chargedAmount"])          # drop blank/partial rows
    df = df[df["date"].notna()]
    df["datetime"] = _parse_dates(df["date"])
    df = df[df["datetime"].notna()].reset_index(drop=True)
    df["month_date"] = df["datetime"]              # the date month totals use; see alignment.py
    return df


# --- Pending rows -------------------------------------------------------------
# A provider lists a transaction as ``pending`` until it settles; the settled
# version usually comes with another date, sometimes another identifier or a
# slightly different amount. The scraper replaces stored pending rows on every
# fetch (src/scrape/mergeTransactions.js), but between fetches -- or when a
# login fails -- a pending row and its settled twin can sit side by side in the
# file. Counting both would double the charge, so the pending one is hidden here.
_TWIN_DAYS_BEFORE = 7        # the settled row may be dated this many days earlier...
_TWIN_DAYS_AFTER = 14        # ...or this many days later than the pending one
_REPEAT_DAYS = 10            # copies of one pending row lie at most this far apart
_NOT_FINAL_MEMO = "הסכום לא סופי"   # Cal: "the amount is not final"
_NOT_FINAL_TOLERANCE = 0.10  # such a row may settle up to 10% off...
_NOT_FINAL_DAYS = (-1, 10)   # ...within this many days


def _norm_description(text) -> str:
    return re.sub(r"[\s\"'.,\-]+", "", str(text)).lower()


def _similar_description(a: str, b: str) -> bool:
    """Same merchant: equal, or one is a cut-off form of the other."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 4 and long_.startswith(short)


def _drop_superseded_pending(df: pd.DataFrame) -> pd.DataFrame:
    """Drop pending rows that would count one transaction twice.

    * Repeated copies of one pending row (same identifier, amount and
      description within a few days -- Leumi re-lists a pending charge with a
      fresh timestamp on every scrape) collapse to the latest copy.
    * A pending row is dropped when a completed row of the same account has the
      same amount, the same merchant and a nearby date. Rows Cal marks as
      "amount not final" may differ by a few percent. Matching is one-to-one:
      one settled row hides one pending row, never two.

    Pending rows without a settled twin stay: they are real, upcoming charges.
    """
    if df.empty or "status" not in df.columns:
        return df
    is_pending = df["status"].astype(str).str.strip().str.lower() == "pending"
    if not is_pending.any():
        return df

    desc = df["description"].map(_norm_description)
    drop: set = set()

    # 1) repeated copies of the same pending row -> keep the latest
    pending = df[is_pending].sort_values("datetime")
    ident = pending["identifier"].map(lambda v: "" if pd.isna(v) else str(v).strip())
    groups = pending[ident != ""].groupby(
        [ident[ident != ""], pending["chargedAmount"].round(2), desc[pending.index]], sort=False)
    for _, group in groups:
        rows = list(group.itertuples())
        for earlier, later in zip(rows, rows[1:]):
            if (later.datetime - earlier.datetime).days <= _REPEAT_DAYS:
                drop.add(earlier.Index)

    # 2) pending rows whose settled twin is on file
    done = df[~is_pending]
    used: set = set()
    memo = df["memo"].astype(str) if "memo" in df.columns else pd.Series("", index=df.index)

    def twin(row, tolerance: float, days_before: float, days_after: float):
        amount = row.chargedAmount
        if amount == 0:
            return None
        delta = (done["datetime"] - row.datetime).dt.total_seconds() / 86400
        gap = (done["chargedAmount"] - amount).abs()
        ok = (delta >= -days_before) & (delta <= days_after) & ~done.index.isin(used)
        ok &= (gap < 0.005) if tolerance == 0 else ((gap <= abs(amount) * tolerance) & (done["chargedAmount"] * amount > 0))
        for idx in delta[ok].abs().sort_values().index:            # nearest in time first
            if _similar_description(desc[row.Index], desc[idx]):
                return idx
        return None

    for row in pending.itertuples():
        if row.Index in drop:
            continue
        match = twin(row, 0, _TWIN_DAYS_BEFORE, _TWIN_DAYS_AFTER)
        if match is None and _NOT_FINAL_MEMO in memo[row.Index]:
            match = twin(row, _NOT_FINAL_TOLERANCE, -_NOT_FINAL_DAYS[0], _NOT_FINAL_DAYS[1])
        if match is not None:
            used.add(match)
            drop.add(row.Index)

    return df.drop(index=list(drop)).reset_index(drop=True) if drop else df


@dataclass
class Account:
    """One bank/credit-card account, split into clean expense & income frames."""

    name: str
    all: pd.DataFrame = field(repr=False)       # every row, signed amount
    expenses: pd.DataFrame = field(repr=False)  # expense rows, positive magnitude
    income: pd.DataFrame = field(repr=False)    # income rows, positive amount

    @property
    def is_bank(self) -> bool:
        """True for bank accounts, False for credit-card accounts."""
        return not any(p in self.name.lower() for p in config.CREDIT_CARD_PROVIDERS)


def _account_from_frame(name: str, df: pd.DataFrame) -> Account:
    df = df.copy()
    df["account"] = name                        # tag every row with its source account/card
    expenses = df[df["chargedAmount"] < 0].copy()
    expenses["chargedAmount"] = expenses["chargedAmount"].abs()
    income = df[df["chargedAmount"] > 0].copy()
    return Account(name=name, all=df, expenses=expenses, income=income)


def _credit_card_ids(names) -> list[str]:
    """Account-number token used to strip credit-card settlement lines from banks.

    Mirrors the original heuristic: the 3rd whitespace token of each account key.
    """
    ids: list[str] = []
    for name in names:
        parts = name.split()
        if len(parts) >= 3:
            ids.append(parts[2])
    return ids


def _strip_double_counting(expenses: pd.DataFrame, cc_ids: list[str]) -> pd.DataFrame:
    """Remove credit-card settlement duplicates + internal transfers from banks."""
    exp = expenses
    for cc in cc_ids:
        pattern = ".*" + re.escape(str(cc)) + re.escape(config.CREDIT_CARD_SETTLEMENT_SUFFIX) + ".*"
        exp = exp[~exp["description"].str.contains(pattern, regex=True, na=False)]
    exp = exp[~exp["description"].str.contains(config.INTERNAL_TRANSFER_PATTERN, regex=True, na=False)]
    exp = exp[~exp["description"].str.contains(config.CARD_ISSUER_SETTLEMENT_PATTERN, case=False, regex=True, na=False)]
    exp = exp[~exp["description"].str.contains(config.BALANCE_MOVE_PATTERN, regex=True, na=False)]
    return exp


def _periods(df: pd.DataFrame) -> tuple[list[str], list[str]]:
    if df.empty:
        return [], []
    dates = alignment.month_dates(df)
    months = sorted({d.strftime("%m") for d in dates})
    years = sorted({d.strftime("%Y") for d in dates})
    return months, years


@dataclass
class Portfolio:
    """All accounts plus the combined, de-double-counted summary."""

    accounts: dict[str, Account]
    summary: Account
    credit_card_ids: list[str]
    months: list[str]
    years: list[str]

    def account_names(self) -> list[str]:
        return list(self.accounts.keys())


def _empty_account(name: str) -> Account:
    empty = pd.DataFrame(columns=STANDARD_COLUMNS + ["datetime", "account"])
    return Account(name=name, all=empty, expenses=empty.copy(), income=empty.copy())


def load_portfolio(data_dir: str | Path = config.DATA_DIR) -> Portfolio:
    """Load every ``transactions_*.csv`` and build the combined summary."""
    files = sorted(glob.glob(str(Path(data_dir) / config.TRANSACTION_GLOB)))

    keep_in_place = alignment.load_keep_in_place(Path(data_dir) / config.MONTH_ALIGNMENT_FILE.name)
    aligned: dict[str, pd.DataFrame] = {}          # what the month-alignment record is written from
    accounts: dict[str, Account] = {}
    for f in files:
        try:
            df = _load_csv(f)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"Warning: could not load {f}: {exc}")
            continue
        df = alignment.align(_drop_superseded_pending(df), keep_in_place)
        aligned[_clean_name(f)] = df
        accounts[_clean_name(f)] = _account_from_frame(_clean_name(f), df)

    cc_ids = _credit_card_ids(accounts.keys())

    if not accounts:
        return Portfolio({}, _empty_account("Summary"), cc_ids, [], [])

    all_df = pd.concat([a.all for a in accounts.values()], ignore_index=True)
    expenses = pd.concat([a.expenses for a in accounts.values()], ignore_index=True)
    income = pd.concat([a.income for a in accounts.values()], ignore_index=True)

    expenses = _strip_double_counting(expenses, cc_ids)
    income = income[~income["description"].str.contains(config.BALANCE_MOVE_PATTERN, regex=True, na=False)]

    # Fold in manually-added transactions (rent, cash, etc.) as expenses.
    if config.ADDED_DATA_FILE.exists():
        try:
            added = alignment.align(_load_csv(config.ADDED_DATA_FILE), keep_in_place)
            aligned["Manual entry"] = added
            added["chargedAmount"] = added["chargedAmount"].abs()
            added["account"] = "Manual entry"
            expenses = pd.concat([expenses, added], ignore_index=True)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"Warning: could not load added_data.csv: {exc}")

    if not config.WEB:                             # the browser version only reads the record
        alignment.write_record(aligned, Path(data_dir) / config.MONTH_ALIGNMENT_FILE.name)

    summary = Account(
        name="Summary",
        all=all_df,
        expenses=expenses.reset_index(drop=True),
        income=income.reset_index(drop=True),
    )
    months, years = _periods(summary.expenses)
    return Portfolio(accounts, summary, cc_ids, months, years)
