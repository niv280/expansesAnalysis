"""Financial metric calculations for the KPI cards and summary table.

Operates on already-filtered expense/income frames (each carrying a ``label``
column). Because the expense frame no longer contains stray income ``NaN`` rows,
counts and averages are now correct.
"""
from __future__ import annotations

import os
import re
from datetime import datetime

import pandas as pd

from . import config
from .alignment import month_dates

VACATION_LABEL = "Vacation"

# Days since the last transaction beyond which an account's data looks stale.
FRESH_DAYS = 45
STALE_DAYS = 90

_SCRAPE_TS = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})")
_SCRAPE_COUNTS = re.compile(r"(\d+)\s+found,\s*(\d+)\s+new")


def _read_scrape_meta(path) -> dict:
    """Parse the audit ``# ...`` comment lines the scraper writes into each CSV
    (``# scrape … | … | N found, M new, …`` / ``# full re-scrape merge …``).
    Returns the most-recent scrape's timestamp + found/new counts if present."""
    if not os.path.exists(path):
        return {}
    entries = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.startswith("#"):
                continue
            ts_m = _SCRAPE_TS.search(line)
            cnt_m = _SCRAPE_COUNTS.search(line)
            entries.append((
                f"{ts_m.group(1)} {ts_m.group(2)}" if ts_m else "",
                (int(cnt_m.group(1)), int(cnt_m.group(2))) if cnt_m else (None, None),
            ))
    if not entries:
        return {}
    entries.sort(key=lambda e: e[0])
    ts, (found, new) = entries[-1]
    zero_found = sum(1 for _, (f, _n) in entries if f == 0)
    return {"last_scrape": ts or None, "last_found": found, "last_new": new,
            "n_scrapes": len(entries), "zero_found_scrapes": zero_found}


def _detect_gap_months(df) -> list[tuple[str, int]]:
    """Internal months whose transaction count is anomalously low (< 40% of the
    account's median) *and* are bounded by active months on both sides — i.e. likely
    scraping holes, not a leading/trailing decline in activity. Catches partial-month
    holes (e.g. beinleumi Jan-2025 has a couple of rows but is missing the rest)."""
    if df.empty:
        return []
    counts = df.groupby(df["datetime"].dt.to_period("M")).size()
    counts = counts.reindex(pd.period_range(counts.index.min(), counts.index.max(), freq="M"),
                            fill_value=0)
    if len(counts) < 3:
        return []
    nz = counts[counts > 0]
    thr = max(1.0, (float(nz.median()) if len(nz) else 0) * 0.4)
    low = (counts < thr).tolist()
    months = [str(m) for m in counts.index]
    out, i, n = [], 0, len(months)
    while i < n:
        if low[i]:
            j = i
            while j + 1 < n and low[j + 1]:
                j += 1
            if i > 0 and not low[i - 1] and j < n - 1 and not low[j + 1]:  # bounded by active months
                out += [(months[k], int(counts.iloc[k])) for k in range(i, j + 1)]
            i = j + 1
        else:
            i += 1
    return out


def _format_gaps(gaps: list[tuple[str, int]]) -> str:
    if not gaps:
        return "—"
    months = [m for m, _ in gaps]
    shown = ", ".join(months[:6])
    return f"⚠️ {shown}" + (f" +{len(months) - 6} more" if len(months) > 6 else "")


def account_status_rows(portfolio, today: datetime | None = None) -> list[dict]:
    """Per-account data-status for the Data Status tab, enriched with the scraper's
    audit comments. Combines *last transaction* with *last scrape* so we can tell:

    * ✅ Active — scraped recently, transactions recent.
    * 💤 Inactive (obsolete?) — still scrapes, but no recent transactions → an old
      card that's on the site but unused (its scrapes keep finding 0/old data).
    * ⚠️ Not fetched lately — last scrape is old → re-fetch to know its real state.
    """
    today = today or datetime.today()
    rows: list[dict] = []
    for name, acc in portfolio.accounts.items():
        df = acc.all
        typ = "🏦 Bank" if acc.is_bank else "💳 Credit Card"
        meta = _read_scrape_meta(config.DATA_DIR / f"transactions_{name.replace(' ', '_')}.csv")
        last_scrape = meta.get("last_scrape")
        scrape_days = None
        if last_scrape:
            try:
                scrape_days = (today - datetime.strptime(last_scrape[:10], "%Y-%m-%d")).days
            except ValueError:
                pass
        if meta.get("last_found") is not None:
            result = f"{meta['last_found']} found, {meta['last_new']} new"
        else:
            result = "full re-scrape" if last_scrape else "—"

        if df.empty:
            rows.append({"Account": name, "Type": typ, "Transactions": 0, "Last txn": "—",
                         "Last scraped": last_scrape or "—", "Last result": result,
                         "Days since txn": 99999, "Status": "❌ No data", "Data gaps": "—"})
            continue

        txn_days = (today - df["datetime"].max()).days
        if scrape_days is None or scrape_days > STALE_DAYS:
            status = "⚠️ Not fetched lately"
        elif txn_days <= FRESH_DAYS:
            status = "✅ Active"
        elif txn_days > STALE_DAYS:
            status = "💤 Inactive (obsolete?)"
        else:
            status = "🟡 Quiet"

        rows.append({"Account": name, "Type": typ, "Transactions": len(df),
                     "Last txn": df["datetime"].max().strftime("%Y-%m-%d"),
                     "Last scraped": last_scrape or "—", "Last result": result,
                     "Days since txn": txn_days, "Status": status,
                     "Data gaps": _format_gaps(_detect_gap_months(df))})
    rows.sort(key=lambda r: r["Days since txn"], reverse=True)
    return rows


def calculate_metrics(expenses: pd.DataFrame, income: pd.DataFrame, month) -> dict:
    """Return the headline financial metrics for the current selection."""
    metrics: dict = {}

    if month == "All":
        total_months = month_dates(expenses).dt.to_period("M").nunique() if not expenses.empty else 1
    else:
        total_months = 1
    total_months = max(total_months, 1)

    metrics["total_expenses"] = expenses["chargedAmount"].sum()
    metrics["total_income"] = income["chargedAmount"].sum()

    # Vacation is tracked separately and excluded from the monthly average.
    if "label" in expenses.columns:
        vacation_mask = expenses["label"] == VACATION_LABEL
    else:
        vacation_mask = pd.Series(False, index=expenses.index)
    metrics["vacation_expenses"] = expenses.loc[vacation_mask, "chargedAmount"].sum()
    non_vacation_expenses = metrics["total_expenses"] - metrics["vacation_expenses"]
    non_vacation_count = int((~vacation_mask).sum())

    metrics["net_savings"] = metrics["total_income"] - metrics["total_expenses"]
    metrics["savings_rate"] = (
        metrics["net_savings"] / metrics["total_income"] * 100
        if metrics["total_income"] > 0 else 0
    )

    metrics["avg_expense_per_month"] = non_vacation_expenses / total_months
    metrics["avg_income_per_month"] = metrics["total_income"] / total_months

    metrics["num_transactions"] = len(expenses)
    metrics["avg_transaction"] = (
        non_vacation_expenses / non_vacation_count if non_vacation_count > 0 else 0
    )

    if not expenses.empty:
        by_label = expenses.groupby("label")["chargedAmount"].sum()
        metrics["largest_expense"] = expenses["chargedAmount"].max()
        metrics["top_category"] = by_label.idxmax()
        metrics["top_category_amount"] = by_label.max()
    else:
        metrics["largest_expense"] = 0
        metrics["top_category"] = "N/A"
        metrics["top_category_amount"] = 0

    return metrics


def summary_rows(metrics: dict, symbol: str = "₪") -> list[dict]:
    """Rows for the summary DataTable."""
    return [
        {"Metric": "Total Income", "Value": f"{symbol}{metrics['total_income']:,.2f}"},
        {"Metric": "Total Expenses", "Value": f"{symbol}{metrics['total_expenses']:,.2f}"},
        {"Metric": "Net Savings", "Value": f"{symbol}{metrics['net_savings']:,.2f}"},
        {"Metric": "Savings Rate", "Value": f"{metrics['savings_rate']:.1f}%"},
        {"Metric": "Avg Monthly Expense (excl. vacation)", "Value": f"{symbol}{metrics['avg_expense_per_month']:,.2f}"},
        {"Metric": "Vacation Spending", "Value": f"{symbol}{metrics['vacation_expenses']:,.2f}"},
        {"Metric": "Average Transaction", "Value": f"{symbol}{metrics['avg_transaction']:,.2f}"},
        {"Metric": "Number of Transactions", "Value": f"{metrics['num_transactions']}"},
        {"Metric": "Largest Single Expense", "Value": f"{symbol}{metrics['largest_expense']:,.2f}"},
    ]
