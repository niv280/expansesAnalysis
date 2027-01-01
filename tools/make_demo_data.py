#!/usr/bin/env python3
"""Create a small, made-up data folder to try the dashboard without bank logins.

    python3 tools/make_demo_data.py /tmp/finance-demo
    python3 tools/build_web.py
    python3 tools/web_dev_server.py /tmp/finance-demo      # then open http://127.0.0.1:8770/?dev

Everything is synthetic (fixed random seed): one bank account and two credit cards
over the current year, with categories already assigned to most descriptions. The
screenshots in the README are made from this data.
"""
from __future__ import annotations

import csv
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

HEADER = ["identifier", "date", "chargedAmount", "originalCurrency", "type", "category", "description", "status", "memo"]

# description -> (category, low, high, purchases per month)
CARD_A = {
    "FreshMarket Supermarket": ("Groceries", 180, 620, 6),
    "Corner Bakery": ("Groceries", 25, 90, 4),
    "Luna Trattoria": ("Food", 120, 380, 2),
    "Burger Yard": ("Food", 60, 160, 2),
    "City Fuel Station": ("Car", 220, 380, 2),
    "GoodHealth Pharmacy": ("Pharm", 40, 190, 1),
    "Little Steps Kids Store": ("Baby", 80, 420, 1),
}
CARD_B = {
    "StreamFlix": ("Bills", 55, 55, 1),
    "Tunes Premium": ("Bills", 24, 24, 1),
    "Mobile Plan": ("Bills", 79, 79, 1),
    "HomeBox Furniture": ("Home", 150, 1400, 0.4),
    "ByteShop Electronics": ("Electronics", 200, 2200, 0.3),
    "Metro Transit": ("Transportation", 12, 40, 3),
    "Urban Wear": (None, 120, 520, 0.5),          # left uncategorised on purpose
}
BANK_MONTHLY = [          # (day, description, amount, category, is_income)
    (1, "Salary - Acme Ltd", 18500, "Salary A", True),
    (10, "Salary - Northwind", 9800, "Salary B", True),
    (5, "Rent transfer", -6200, "Rent", False),
    (8, "Sunshine Kindergarten", -3100, "Kindergarten", False),
    (15, "Electric Company", -410, "Bills", False),
    (15, "Water Utility", -180, "Bills", False),
    (20, "Home Insurance", -260, "Bills", False),
]
TRIP = [("Hotel Lisboa", 2400, "EUR"), ("Airline Tickets", 3900, "EUR"), ("Cafe Rossio", 140, "EUR"),
        ("Museu Nacional", 95, "EUR"), ("Rent-a-Car Lisbon", 780, "EUR")]


def _row(rng, day: date, amount: float, description: str, currency: str = "ILS") -> list:
    return [rng.randrange(10**9, 10**10), f"{day.isoformat()}T21:00:00.000Z", round(amount, 2),
            currency, "normal", "", description, "completed", ""]


def _write(path: Path, rows: list[list]) -> None:
    rows.sort(key=lambda r: r[1])
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_NONNUMERIC)
        writer.writerow(HEADER)
        writer.writerows(rows)


def _card_rows(rng, spec: dict, year: int, last: date) -> list[list]:
    rows = []
    for month in range(1, 13):
        for description, (_cat, low, high, per_month) in spec.items():
            count = int(per_month) + (1 if rng.random() < per_month % 1 else 0)
            for _ in range(count):
                day = date(year, month, rng.randint(1, 28))
                if day <= last:
                    rows.append(_row(rng, day, -rng.uniform(low, high), description))
    return rows


def build(out: Path, today: date | None = None) -> None:
    today = today or date.today()
    year = today.year
    rng = random.Random(2024)
    out.mkdir(parents=True, exist_ok=True)

    bank = []
    for month in range(1, 13):
        for day, description, amount, _cat, _income in BANK_MONTHLY:
            when = date(year, month, day)
            if when <= today:
                wobble = 1 if abs(amount) > 5000 else rng.uniform(0.85, 1.2)
                bank.append(_row(rng, when, amount * wobble, description))
    bonus = date(year, 6, 1)
    if bonus <= today:
        bank.append(_row(rng, bonus, 12000, "Annual bonus - Acme Ltd"))

    card_a = _card_rows(rng, CARD_A, year, today)
    card_b = _card_rows(rng, CARD_B, year, today)
    start = date(year, 8, 11)
    for offset, (description, amount, currency) in enumerate(TRIP):
        when = start + timedelta(days=offset)
        if when <= today:
            card_b.append(_row(rng, when, -amount * 3.9, description, currency))   # charged in shekels, bought abroad

    _write(out / "transactions_leumi_demo_12345.csv", bank)
    _write(out / "transactions_visaCal_demo_4321.csv", card_a)
    _write(out / "transactions_max_demo_8765.csv", card_b)

    expense = {d: c for spec in (CARD_A, CARD_B) for d, (c, *_rest) in spec.items() if c}
    expense.update({d: c for _day, d, _a, c, income in BANK_MONTHLY if not income})
    income = {d: c for _day, d, _a, c, is_income in BANK_MONTHLY if is_income}
    income["Annual bonus - Acme Ltd"] = "Bonus"
    (out / "categories.json").write_text(
        json.dumps({"comments": {}, "expense": expense, "income": income}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "ignore_data.json").write_text(json.dumps({"categories": [], "transactions": []}, indent=2), encoding="utf-8")
    (out / "transaction_categories.json").write_text("{}", encoding="utf-8")
    (out / "transaction_comments.json").write_text("{}", encoding="utf-8")
    print(f"demo data written to {out}: {len(bank)} bank rows, {len(card_a) + len(card_b)} card rows")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(Path(sys.argv[1]).resolve())
