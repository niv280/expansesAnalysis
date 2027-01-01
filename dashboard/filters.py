"""One canonical filtering pipeline.

The old dashboard repeated the same date-filter / categorise / ignore logic in
four places (main charts, per-account chart, and two click handlers), each
subtly different. This is the single implementation everything now calls.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from . import config
from .alignment import month_dates
from .categorize import Store, categorize, tx_key


def default_year(portfolio) -> str:
    """Year the page opens on: this year once it has real activity, otherwise the
    latest earlier year with data.

    Early in January the new year is empty, or holds only a pending charge the
    provider has dated a few days ahead; opening on it would show a blank page.
    """
    current = str(datetime.today().year)
    years = sorted(getattr(portfolio, "years", []) or [])
    if not years:
        return current
    if current in years:
        now = pd.Timestamp.now()
        for frame in (portfolio.summary.expenses, portfolio.summary.income):
            if frame.empty:
                continue
            settled = frame["status"].astype(str).str.lower() != "pending" if "status" in frame.columns else True
            if ((month_dates(frame).dt.year == int(current)) & (frame["datetime"] <= now) & settled).any():
                return current
    earlier = [y for y in years if y < current]
    return max(earlier) if earlier else max(years)


def filter_period(df: pd.DataFrame, year, month) -> pd.DataFrame:
    """Filter by year and/or month, on the month each row is counted in."""
    year, month = year or "All", month or "All"      # an empty selection means "no filter"
    if df.empty or (year == "All" and month == "All"):
        return df
    mask = pd.Series(True, index=df.index)
    if year != "All":
        mask &= month_dates(df).dt.year == int(year)
    if month != "All":
        mask &= month_dates(df).dt.month == int(month)
    return df[mask]


def apply_ignore(df: pd.DataFrame, store: Store, label_col: str = "label") -> pd.DataFrame:
    """Drop ignored categories and specifically-ignored transactions."""
    if df.empty:
        return df
    ignore = store.ignore

    # Ignore by category / label.
    df = df[~df[label_col].isin(ignore["categories"])]

    # Ignore specific transactions (raw description + date + approx amount).
    transactions = ignore.get("transactions", [])
    if transactions and not df.empty:
        norm_date = df["datetime"].dt.strftime("%Y-%m-%d")
        remove = pd.Series(False, index=df.index)
        for t in transactions:
            remove |= (
                (df["description"] == t["description"])
                & (norm_date == t["date"])
                & ((df["chargedAmount"] - t["amount"]).abs() < 0.01)
            )
        df = df[~remove]
    return df


def apply_filters(
    df: pd.DataFrame,
    *,
    year,
    month,
    categorized: bool,
    ignore: bool,
    store: Store,
    is_income: bool = False,
) -> pd.DataFrame:
    """Filter -> categorise -> ignore, returning a frame with a ``label`` column.

    ``label`` is the grouping key used by every chart: the category when
    categorisation is on, otherwise the raw description.
    """
    out = df.copy()
    if out.empty:
        out["label"] = pd.Series(dtype="object")
        return out

    out = filter_period(out, year, month)

    if categorized:
        out = categorize(out, store, is_income=is_income, apply_foreign=not is_income)
        out["label"] = out["category"]
    else:
        out["label"] = out["description"]

    if ignore:
        out = apply_ignore(out, store)

    return out


def detect_internal_transfers(portfolio, window_days: int = 1) -> list[tuple[dict, dict]]:
    """Find bank↔bank transfers where BOTH accounts are scraped: an outgoing in one
    bank matched to an incoming of the same amount in another bank within a few days.
    Returns a list of (outgoing, incoming) dicts. Card accounts are excluded, so a
    coincidental same-amount card purchase can't masquerade as a transfer."""
    from collections import defaultdict

    txns: list[dict] = []
    for name, acc in portfolio.accounts.items():
        if not acc.is_bank:
            continue
        for _, r in acc.all.iterrows():
            txns.append({"acct": name, "dt": r["datetime"],
                         "amt": round(float(r["chargedAmount"]), 2), "desc": str(r["description"])})

    by_amt: dict[float, list[dict]] = defaultdict(list)
    for t in txns:
        by_amt[abs(t["amt"])].append(t)

    pairs, used = [], set()
    for amt, group in by_amt.items():
        if amt < 1:
            continue
        outs = sorted((t for t in group if t["amt"] < 0), key=lambda t: t["dt"])
        ins = [t for t in group if t["amt"] > 0]
        for o in outs:
            ok = (o["acct"], o["dt"], o["desc"])
            if ok in used:
                continue
            for i in ins:
                ik = (i["acct"], i["dt"], i["desc"])
                if i["acct"] == o["acct"] or ik in used:
                    continue
                if abs((o["dt"] - i["dt"]).days) <= window_days:
                    pairs.append((o, i))
                    used.add(ok)
                    used.add(ik)
                    break
    return pairs


def add_internal_transfers_to_ignore(portfolio, store, window_days: int = 1) -> tuple[int, int]:
    """Detect internal transfers and add both sides to the ignore list (with a
    reason). Returns (newly_added_entries, pairs_found)."""
    pairs = detect_internal_transfers(portfolio, window_days)
    added = 0
    for out, inc in pairs:
        out_bank, in_bank = out["acct"].split()[0], inc["acct"].split()[0]
        added += store.add_ignore_transaction(
            out["desc"], out["dt"].strftime("%Y-%m-%d"), abs(out["amt"]),
            reason=f"Internal transfer → {in_bank}", save=False)
        added += store.add_ignore_transaction(
            inc["desc"], inc["dt"].strftime("%Y-%m-%d"), abs(inc["amt"]),
            reason=f"Internal transfer ← {out_bank}", save=False)
    if added:
        store.save_ignore()
    return added, len(pairs)


def _memo_lookup(portfolio) -> dict:
    """(date, description, amount) -> scraper memo, so the Ignored modal can surface the
    auto-assigned comment (manual overrides + per-description comments layer on top)."""
    lookup: dict = {}
    for src in (portfolio.summary.expenses, portfolio.summary.income):
        if src.empty or "memo" not in src.columns:
            continue
        sub = src[src["memo"].notna() & (src["memo"].astype(str).str.strip() != "")]
        for date, desc, amt, memo in zip(
                sub["datetime"].dt.strftime("%Y-%m-%d"), sub["description"].astype(str),
                sub["chargedAmount"], sub["memo"].astype(str)):
            lookup[(date, desc, round(float(amt), 2))] = memo
    return lookup


def ignored_transactions_rows(portfolio, store) -> list[dict]:
    """Every currently-ignored transaction with its reason + its comment (a manual
    override, else the scraper memo, else a per-description comment), for the modal."""
    memo_of = _memo_lookup(portfolio)
    per_desc = store.categories.get("comments", {})

    def comment_for(date, desc, amt):
        override = store.tx_comments.get(tx_key(date, amt, desc))
        if override is not None:
            return override
        return memo_of.get((date, desc, amt), "") or per_desc.get(desc, "") or ""

    rows, seen = [], set()
    ig_cats = set(store.ignore.get("categories", []))
    for src, is_income in [(portfolio.summary.expenses, False), (portfolio.summary.income, True)]:
        if src.empty:
            continue
        df = categorize(src.copy(), store, is_income=is_income, apply_foreign=not is_income)
        for _, r in df[df["category"].isin(ig_cats)].iterrows():
            key = (r["datetime"].strftime("%Y-%m-%d"), str(r["description"]), round(float(r["chargedAmount"]), 2))
            if key in seen:
                continue
            seen.add(key)
            rows.append({"date": key[0], "description": key[1], "chargedAmount": key[2],
                         "reason": f"category: {r['category']}", "comment": comment_for(*key)})
    for t in store.ignore.get("transactions", []):
        key = (t["date"], t["description"], round(float(t["amount"]), 2))
        if key in seen:
            continue
        seen.add(key)
        rows.append({"date": t["date"], "description": t["description"],
                     "chargedAmount": float(t["amount"]),
                     "reason": t.get("reason", "manually ignored"),
                     "comment": comment_for(*key)})
    rows.sort(key=lambda r: r["date"], reverse=True)
    return rows
