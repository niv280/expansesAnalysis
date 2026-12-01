"""Data layer: load the per-account transaction CSVs into clean frames.

CSVs remain the source of truth. This module replaces the old ``Transactions``
class and fixes two long-standing issues:

* Income rows no longer leak into the expense frame as ``NaN`` (which used to
  inflate transaction counts and averages).
* Dates are parsed exactly once into a tz-naive ``datetime`` column, so the rest
  of the app never re-parses strings with ``format="mixed"`` all over the place.
"""
from __future__ import annotations

import glob
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import config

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
    return df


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
    return exp


def _periods(df: pd.DataFrame) -> tuple[list[str], list[str]]:
    if df.empty:
        return [], []
    months = sorted({d.strftime("%m") for d in df["datetime"]})
    years = sorted({d.strftime("%Y") for d in df["datetime"]})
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

    accounts: dict[str, Account] = {}
    for f in files:
        try:
            df = _load_csv(f)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"Warning: could not load {f}: {exc}")
            continue
        accounts[_clean_name(f)] = _account_from_frame(_clean_name(f), df)

    cc_ids = _credit_card_ids(accounts.keys())

    if not accounts:
        return Portfolio({}, _empty_account("Summary"), cc_ids, [], [])

    all_df = pd.concat([a.all for a in accounts.values()], ignore_index=True)
    expenses = pd.concat([a.expenses for a in accounts.values()], ignore_index=True)
    income = pd.concat([a.income for a in accounts.values()], ignore_index=True)

    expenses = _strip_double_counting(expenses, cc_ids)

    # Fold in manually-added transactions (rent, cash, etc.) as expenses.
    if config.ADDED_DATA_FILE.exists():
        try:
            added = _load_csv(config.ADDED_DATA_FILE)
            added["chargedAmount"] = added["chargedAmount"].abs()
            added["account"] = "Manual entry"
            expenses = pd.concat([expenses, added], ignore_index=True)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"Warning: could not load added_data.csv: {exc}")

    summary = Account(
        name="Summary",
        all=all_df,
        expenses=expenses.reset_index(drop=True),
        income=income.reset_index(drop=True),
    )
    months, years = _periods(summary.expenses)
    return Portfolio(accounts, summary, cc_ids, months, years)
