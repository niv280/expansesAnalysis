"""Central configuration: paths, constants, and tunable behaviour flags.

Everything that used to be a magic string or a hardcoded relative path
(``./data``, ``./.config.json``, ``node ./src/index.js`` ...) lives here and is
resolved from the project root, so the app runs correctly from any working
directory.
"""
from __future__ import annotations

import os
from pathlib import Path

# --- Paths -----------------------------------------------------------------
# config.py lives in <root>/dashboard/, so the project root is two levels up.
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

# True when the app runs inside the browser (Pyodide) instead of on this machine:
# no bank scraping and no outgoing market-data requests there.
WEB: bool = os.environ.get("FINANCE_WEB") == "1"
DATA_DIR: Path = PROJECT_ROOT / "data"
CATEGORIES_FILE: Path = DATA_DIR / "categories.json"
IGNORE_FILE: Path = DATA_DIR / "ignore_data.json"
TX_COMMENTS_FILE: Path = DATA_DIR / "transaction_comments.json"
TX_CATEGORIES_FILE: Path = DATA_DIR / "transaction_categories.json"
ADDED_DATA_FILE: Path = DATA_DIR / "added_data.csv"

# Investment tracking: uploaded broker exports are normalised into these.
INVEST_DIR: Path = DATA_DIR / "investments"
INVEST_RAW_DIR: Path = INVEST_DIR / "raw"            # original uploads, kept for audit
INVEST_JOURNAL_FILE: Path = INVEST_DIR / "journal.csv"   # accumulated, de-duplicated
INVEST_SNAPSHOT_DIR: Path = INVEST_DIR / "snapshots"     # one holdings CSV per as-of date
QUOTE_CACHE_FILE: Path = INVEST_DIR / "quotes.json"

CONFIG_FILE: Path = PROJECT_ROOT / ".config.json"
# Encrypted copy of the same config (may be a link into OneDrive). Used in preference
# to the plain file; see scripts/config-vault.mjs. Keep it OUTSIDE the data folder:
# the browser version only ever lists and reads that folder. (With the app-folder
# permission its sign-in cannot reach the vault at all; with the whole-OneDrive
# permission it could, and the vault is then protected by its key alone, which
# never leaves this computer.)
CONFIG_VAULT_FILE: Path = Path(os.environ.get(
    "FINANCE_CONFIG_VAULT", str(PROJECT_ROOT / ".config.vault.json")))
CONFIG_VAULT_TOOL: Path = PROJECT_ROOT / "scripts" / "config-vault.mjs"

# --- Automatic Fetch (desktop only; see dashboard/autofetch.py) -------------------
# Once a day, at the first opportunity after AUTO_FETCH_HOUR while the computer is on.
# Turn off with FINANCE_AUTO_FETCH=0.
AUTO_FETCH: bool = os.environ.get("FINANCE_AUTO_FETCH", "1") == "1" and not WEB
AUTO_FETCH_HOUR: int = int(os.environ.get("FINANCE_AUTO_FETCH_HOUR", "7"))
# A login that failed this many times in a row is left out of automatic runs until a
# manual Fetch of it succeeds: repeated failed logins can get an account locked.
AUTO_FETCH_MAX_FAILURES: int = 2
# Outcome of the last Fetch, shown by both the desktop and the browser dashboard.
FETCH_STATUS_FILE: Path = DATA_DIR / "fetch_status.json"
# The per-fetch copy of the config (credentials + planned start dates) is written
# by scraper.run_fetch to a private temp file and deleted afterwards; it is never
# placed in the project tree.
DATA_BACKUP_DIR: Path = PROJECT_ROOT / "data.bu"

# Node scraper entry point (kept under src/ so node_modules resolves normally).
SCRAPER_ENTRY: Path = PROJECT_ROOT / "src" / "index.js"

TRANSACTION_GLOB = "transactions_*.csv"

# Fetch planning (dashboard/scraper.py). Every Fetch re-reads a little of what is
# already on file -- duplicates are skipped by src/scrape/mergeTransactions.js --
# so that a transaction posted late, or one that was still pending last time, is
# picked up with its final details.
FETCH_OVERLAP_DAYS = 7              # start this many days before the last settled transaction
PENDING_RECHECK_DAYS = 365          # stored pending rows younger than this are re-checked...
PENDING_RECHECK_MARGIN_DAYS = 7     # ...by starting this many days before the oldest of them

# --- Currency / locale -----------------------------------------------------
CURRENCY_SYMBOL = "₪"
LOCAL_CURRENCY_PATTERN = "ILS|₪"  # anything NOT matching this is "foreign"

# --- Double-counting removal ----------------------------------------------
# Bank statements contain a summary line for each credit-card settlement, and
# we already import the itemised credit-card transactions separately. These
# patterns strip the duplicates + internal transfers from bank accounts so the
# combined ("Summary") view is not double-counted.
CREDIT_CARD_SETTLEMENT_SUFFIX = " - כרטיסי אשראי לי"
INTERNAL_TRANSFER_PATTERN = "העברה מהחשבון|עפ.י הרשאה כאל"
# Some banks name the card company instead of the card number on the settlement
# line. American Express is itemised from its own login, so its monthly debit
# must not be counted again. (Amex Israel is run by Isracard; no other Isracard
# card is scraped here, so an Isracard debit is the Amex settlement too.)
CARD_ISSUER_SETTLEMENT_PATTERN = "אמריקן אקספרס|אמריקן אקספר|אמקס|ישראכרט|american express|amex|isracard"
# The bank moving the whole balance between two parts of the same account (for
# example when it re-registers the account). Money neither came in nor went out,
# so the line is left out of both income and expenses in the combined view.
BALANCE_MOVE_PATTERN = "ניוד יתרות"

# --- Month alignment (dashboard/alignment.py) -----------------------------------
# A once-a-month payment that lands just across a month boundary is counted in
# the month it belongs to. The real dates stay in the transaction files; what
# was moved is recorded in this file.
MONTH_ALIGNMENT_FILE: Path = DATA_DIR / "month_alignment.json"
ALIGN_BOUNDARY_DAYS = 5          # the row lies within this many days of the empty month
ALIGN_SURROUNDING_MONTHS = 6     # nearest other months looked at...
ALIGN_MIN_REGULAR_MONTHS = 4     # ...of which this many must hold exactly one such row
ALIGN_AMOUNT_FACTOR = 3          # the row is within this factor of the payment's usual amount

# A card/account name is treated as a *bank* account (as opposed to a credit
# card) when it contains none of these provider keywords.
CREDIT_CARD_PROVIDERS = ("max", "visa", "mastercard", "amex", "cal")

# --- Behaviour flags (documented; safe defaults preserve historical numbers)
# When True, ANY foreign-currency transaction is labelled "Vacation" while
# categorising (original behaviour). Set False to let manual categories win and
# only fall back to "Vacation" for otherwise-uncategorised foreign spend.
FOREIGN_AS_VACATION: bool = True
FOREIGN_CATEGORY = "Vacation"

# When True, uncategorised descriptions are matched against known rules using a
# normalised key (strips installment suffixes / digits / quotes). Off by default
# so it never silently changes trusted totals; flip on to auto-categorise more.
SMART_MATCH: bool = False

# --- Server ----------------------------------------------------------------
SERVER_HOST = os.environ.get("DASH_HOST", "127.0.0.1")
SERVER_PORT = int(os.environ.get("DASH_PORT", "8050"))
DEBUG = os.environ.get("DASH_DEBUG", "0") == "1"

# Net-value tracker: the hand-maintained Excel in OneDrive (Windows path seen from
# WSL). Re-read on every open of the "Net Value" tab. Override with NETWORTH_FILE=...
# The browser version (GitHub Pages) can only see the data folder, so the desktop
# dashboard keeps a copy of the tracker there and the browser reads that copy.
NETWORTH_MIRROR: Path = DATA_DIR / "networth" / "Finance_summary.xlsx"
NETWORTH_FILE = Path(os.environ.get(
    "NETWORTH_FILE",
    str(NETWORTH_MIRROR) if WEB else "/mnt/c/Users/nive/OneDrive/niv/Finance/Finance_summary.xlsx"))
# The sheet's Schwab stock buckets are re-valued at a LIVE NVDA price and USD/ILS
# rate (Yahoo, via quotes.py) instead of the two hand-typed cells at its top.
# The sheet tracks NVDA in pre-2024-split units (its price cell is ~10x the live
# post-split price); "auto" detects that factor from the ratio, or force a number.
NETWORTH_NVDA_UNIT_FACTOR = os.environ.get("NETWORTH_NVDA_UNIT_FACTOR", "auto")
NETWORTH_QUOTE_TTL_MIN = int(os.environ.get("NETWORTH_QUOTE_TTL_MIN", "10"))  # re-use live quotes this long
# Snapshots before this date are dropped: the sheet's early rows (Nov-2021..Oct-2022,
# before the Schwab stock was counted properly) are known to be inaccurate.
NETWORTH_START_DATE = os.environ.get("NETWORTH_START_DATE", "2022-11-01")      # "" = keep everything
# How far back the "net value re-priced along NVDA" chart looks (a Yahoo range: 1y/2y/5y/10y/max).
NETWORTH_NVDA_HISTORY_RANGE = os.environ.get("NETWORTH_NVDA_HISTORY_RANGE", "5y")

# The sheet's brokerage column is hand-typed. When the Investments tab has data
# of its own (a broker export), it is the better source: set this to "0" to go
# back to trusting the spreadsheet cell.
NETWORTH_INVEST_FROM_TAB = os.environ.get("NETWORTH_INVEST_FROM_TAB", "1") != "0"
NETWORTH_INVEST_COLUMN = os.environ.get("NETWORTH_INVEST_COLUMN", "invest account")
