"""Categorisation engine + persistence for categories / ignore rules.

Categories are user-defined and stored in ``data/categories.json`` as
``{"description": {raw_description: category}}``. This module:

* loads/saves that file (and ``ignore_data.json``),
* maps each transaction's description to a category (exact match; unmapped
  descriptions keep their raw text so they remain visible + clickable to assign),
* canonicalises near-duplicate category names so totals don't fragment.
"""
from __future__ import annotations

import json
import re

import pandas as pd

from . import config

# Merge obvious duplicate category names into one canonical spelling.
CANONICAL_CATEGORIES: dict[str, str] = {
    "food": "Food",
    "groc": "Groceries",
    "gros": "Groceries",
    "Cloths": "Clothing",
    "gas": "Gas",
    "bills": "Bills",
    "kindergarten": "Kindergarten",
    "kindergarten ": "Kindergarten",
}


def canonical(category):
    """Return the canonical spelling of a category name (id for unknown ones)."""
    if not isinstance(category, str):
        return category
    return CANONICAL_CATEGORIES.get(
        category, CANONICAL_CATEGORIES.get(category.strip(), category)
    )


_NORMALISE_RE = re.compile(r"[\d\"'\-]+")


def _normalise_key(description) -> str:
    """Loose key for smart matching: drop digits/quotes/dashes, lowercase."""
    return _NORMALISE_RE.sub(" ", str(description)).strip().lower()


def tx_key(date_str, amount, description) -> str:
    """Stable per-transaction key (date + amount + description) for comment overrides."""
    try:
        amt = round(float(amount), 2)
    except (TypeError, ValueError):
        amt = amount
    return f"{date_str}␟{amt}␟{description}"


class Store:
    """In-memory + on-disk store for category and ignore rules."""

    def __init__(self) -> None:
        self.categories: dict = {"expense": {}, "income": {}, "comments": {}}
        self.ignore: dict = {"categories": [], "transactions": []}
        self.tx_comments: dict = {}
        self.tx_categories: dict = {}
        self.load()

    # -- loading -----------------------------------------------------------
    def load(self) -> None:
        self.categories = self._load_categories()
        self.ignore = self._load_ignore()
        self.tx_comments = self._load_tx_comments()
        self.tx_categories = self._load_tx_categories()
        self.dedupe_categories()  # clean any drift on startup

    def _load_tx_comments(self) -> dict:
        if config.TX_COMMENTS_FILE.exists():
            return json.loads(config.TX_COMMENTS_FILE.read_text(encoding="utf-8"))
        return {}

    def _load_tx_categories(self) -> dict:
        if config.TX_CATEGORIES_FILE.exists():
            return json.loads(config.TX_CATEGORIES_FILE.read_text(encoding="utf-8"))
        return {}

    def _load_categories(self) -> dict:
        if config.CATEGORIES_FILE.exists():
            data = json.loads(config.CATEGORIES_FILE.read_text(encoding="utf-8"))
        else:
            data = {}
        # Categories are typed: income and expense keep separate description->category
        # maps so the two never share a pool. Migrate the legacy flat {"description": …}
        # map (which was expense-oriented) into the expense bucket.
        legacy = data.pop("description", None)
        data.setdefault("expense", {})
        data.setdefault("income", {})
        data.setdefault("comments", {})
        if legacy:
            for desc, cat in legacy.items():
                data["expense"].setdefault(desc, cat)
        return data

    def _load_ignore(self) -> dict:
        if config.IGNORE_FILE.exists():
            data = json.loads(config.IGNORE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):  # legacy list-only format
                data = {"categories": data, "transactions": []}
        else:
            data = {"categories": [], "transactions": []}
        data.setdefault("categories", [])
        data.setdefault("transactions", [])
        return data

    # -- saving ------------------------------------------------------------
    def save_categories(self) -> None:
        # Normalise on every write so the file self-heals and never drifts back
        # into case/spelling duplicates, whatever the in-memory state was.
        self._normalise_categories_inplace()
        payload = json.dumps(self.categories, indent=4, sort_keys=True, ensure_ascii=False)
        config.CATEGORIES_FILE.write_bytes(payload.encode("utf-8"))

    def save_ignore(self) -> None:
        payload = json.dumps(self.ignore, indent=4, sort_keys=True, ensure_ascii=False)
        config.IGNORE_FILE.write_bytes(payload.encode("utf-8"))

    # -- mutations ---------------------------------------------------------
    def _cat_map(self, is_income: bool = False) -> dict:
        """The description->category map for the requested transaction type."""
        return self.categories["income" if is_income else "expense"]

    def _canonical_category(self, category: str, is_income: bool = False) -> str:
        """Normalise a typed category so near-duplicates never fork: apply the
        known-variant map + strip, reuse an existing category (of the same
        income/expense type) that differs only by case/whitespace, otherwise
        capitalise the first letter."""
        cat = canonical(str(category).strip())
        if not cat:
            return cat
        fold = cat.casefold()
        for existing in self.existing_categories(is_income):
            if existing.casefold() == fold:
                return existing
        return cat[0].upper() + cat[1:]

    def set_category(self, description: str, category: str, is_income: bool = False,
                     comment: str | None = None) -> None:
        self._cat_map(is_income)[description] = self._canonical_category(category, is_income)
        if comment and comment.strip():
            self.categories.setdefault("comments", {})[description] = comment.strip()
        self.save_categories()

    def clear_category(self, description: str, is_income: bool = False) -> bool:
        """Remove a category assignment so the transaction reverts to Uncategorized.
        Returns True if a mapping was actually removed."""
        if self._cat_map(is_income).pop(description, None) is not None:
            self.save_categories()
            return True
        return False

    def save_tx_comments(self) -> None:
        payload = json.dumps(self.tx_comments, indent=4, sort_keys=True, ensure_ascii=False)
        config.TX_COMMENTS_FILE.write_bytes(payload.encode("utf-8"))

    def set_tx_comment(self, key: str, comment: str) -> None:
        """Per-transaction comment override (seeded in the UI from the scraper memo)."""
        if comment and comment.strip():
            self.tx_comments[key] = comment.strip()
        else:
            self.tx_comments.pop(key, None)
        self.save_tx_comments()

    def save_tx_categories(self) -> None:
        payload = json.dumps(self.tx_categories, indent=4, sort_keys=True, ensure_ascii=False)
        config.TX_CATEGORIES_FILE.write_bytes(payload.encode("utf-8"))

    def set_tx_category(self, key: str, category: str, is_income: bool = False) -> None:
        """Per-transaction category override — wins over the per-description map for this
        one transaction only. 'Uncategorized'/blank marks just this transaction as
        uncategorised (overriding its description's category)."""
        cat = (category or "").strip()
        self.tx_categories[key] = "Uncategorized" if (not cat or cat == "Uncategorized") \
            else self._canonical_category(cat, is_income)
        self.save_tx_categories()

    def clear_tx_category(self, key: str) -> bool:
        """Drop a per-transaction override so the transaction follows its description again."""
        if self.tx_categories.pop(key, None) is not None:
            self.save_tx_categories()
            return True
        return False

    def existing_categories(self, is_income: bool = False) -> list[str]:
        return sorted({canonical(c) for c in self._cat_map(is_income).values()})

    def _normalise_categories_inplace(self) -> int:
        """Collapse category values differing only by known-variant/case/space into
        one canonical spelling in BOTH the income and expense maps (no save)."""
        return sum(self._normalise_map_inplace(self._cat_map(inc)) for inc in (False, True))

    @staticmethod
    def _normalise_map_inplace(desc: dict) -> int:
        from collections import Counter

        groups: dict[str, Counter] = {}
        for value in desc.values():
            norm = canonical(str(value).strip())
            groups.setdefault(norm.casefold(), Counter())[norm] += 1
        display = {}
        for key, counter in groups.items():
            best = max(counter, key=lambda s: (counter[s], s[:1].isupper(), s))
            display[key] = best[0].upper() + best[1:] if best[:1].islower() else best
        changed = 0
        for d, value in list(desc.items()):
            new = display[canonical(str(value).strip()).casefold()]
            if new != value:
                desc[d] = new
                changed += 1
        return changed

    def dedupe_categories(self) -> int:
        """Public: normalise all category spellings and persist if anything changed."""
        changed = self._normalise_categories_inplace()
        if changed:
            self.save_categories()
        return changed

    def add_ignore_category(self, name: str) -> bool:
        if name and name not in self.ignore["categories"]:
            self.ignore["categories"].append(name)
            self.save_ignore()
            return True
        return False

    def add_ignore_transaction(self, description: str, date: str, amount,
                               reason: str = "", save: bool = True) -> bool:
        exists = any(
            t["description"] == description and t["date"] == date
            and abs(float(t["amount"]) - float(amount)) < 0.01
            for t in self.ignore["transactions"]
        )
        if exists:
            return False
        entry = {"description": description, "date": date, "amount": amount}
        if reason:
            entry["reason"] = reason
        self.ignore["transactions"].append(entry)
        if save:
            self.save_ignore()
        return True


def categorize(df: pd.DataFrame, store: Store, *, is_income: bool = False,
               apply_foreign: bool = True) -> pd.DataFrame:
    """Add a ``category`` column derived from description + rules.

    Unmapped descriptions keep their raw text as the category value, so they
    still appear in charts and can be clicked to assign a category.
    """
    df = df.copy()
    if df.empty:
        df["category"] = pd.Series(dtype="object")
        return df

    mapping: dict[str, str] = store._cat_map(is_income)
    known_categories = set(mapping.values())

    def resolve(description):
        if description in mapping:
            return mapping[description]
        if config.SMART_MATCH:
            key = _normalise_key(description)
            for raw, cat in mapping.items():
                if _normalise_key(raw) == key:
                    return cat
        return description  # keep raw so it's visible/clickable

    df["category"] = df["description"].map(resolve).map(canonical)

    comments = store.categories.get("comments", {})
    df["comment"] = df["description"].map(comments).fillna("")

    if apply_foreign:
        foreign = ~df["originalCurrency"].astype(str).str.contains(
            config.LOCAL_CURRENCY_PATTERN, na=False
        )
        if config.FOREIGN_AS_VACATION:
            df.loc[foreign, "category"] = config.FOREIGN_CATEGORY
        else:
            known = {canonical(c) for c in known_categories} | set(CANONICAL_CATEGORIES.values())
            uncategorised = ~df["category"].isin(known)
            df.loc[foreign & uncategorised, "category"] = config.FOREIGN_CATEGORY

    # Per-transaction overrides win over the description map and the foreign rule.
    if store.tx_categories and "datetime" in df.columns:
        dates = df["datetime"].dt.strftime("%Y-%m-%d")
        keys = [tx_key(d, a, desc) for d, a, desc
                in zip(dates, df["chargedAmount"], df["description"])]
        override = pd.Series(keys, index=df.index).map(store.tx_categories)
        mask = override.notna()
        if mask.any():
            df.loc[mask, "category"] = override[mask].map(canonical)

    return df
