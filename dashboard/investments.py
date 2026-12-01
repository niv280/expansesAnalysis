"""Investment account tracking: parse Israeli broker exports, derive metrics.

Two different exports are understood, and auto-detected from their header row:

``תנועות היסטוריות`` (historical movements)
    The account *journal* — every cash and security movement. Accumulated across
    uploads into :data:`config.INVEST_JOURNAL_FILE` (de-duplicated), so each new
    export extends the history instead of replacing it.

``נתוני חשבון`` / ``יתרות מקוונות`` (online balances)
    A *holdings snapshot* — current quantity, price, cost basis and weight per
    security. Stored one CSV per as-of date under
    :data:`config.INVEST_SNAPSHOT_DIR`, which lets the value-over-time chart grow
    as more snapshots are dropped in.

Why both: the journal only reaches back as far as the broker exports (3 years
here), but positions can be older, so the snapshot is the only trustworthy source
of cost basis. The journal is the only source of dividends, fees and cash flows.
"""
from __future__ import annotations

import base64
import io
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import config

# --- Column maps -----------------------------------------------------------
JOURNAL_COLUMNS = {
    "שם נייר": "name", "מספר נייר": "security_id", "פעולה": "action",
    "תאריך הזנה": "date_entry", "תאריך נכונות": "date_value", "כמות": "qty",
    "שער": "price", "שער המרה": "fx_rate", 'סכום מס בחו"ל': "tax_foreign",
    "סכום מס ישראל": "tax_israel", "אחוז מס": "tax_pct", "שווי כולל": "value",
    "שווי כולל בשקלים": "value_ils", "עמלה": "fee",
}
HOLDINGS_COLUMNS = {
    "שם נייר": "name", "מספר נייר": "security_id", "שער אחרון": "price",
    "כמות בתיק": "qty", "שווי אחזקה (₪)": "value_ils", "שווי במטבע": "value_ccy",
    "שינוי יומי %": "day_pct", "שינוי יומי במטבע": "day_ccy", "שער עלות": "cost_price",
    "שינוי מעלות %": "gain_pct", "שינוי מעלות במטבע": "gain_ccy",
    "שינוי מעלות (₪)": "gain_ils", "נתח מהתיק": "weight", "כמות מושאלת": "lent",
    "המלצת AI": "ai_call", "דרוג AI": "ai_score", "הערה אישית": "note",
}

# --- Journal semantics -----------------------------------------------------
# Pseudo-securities the broker uses for the cash/tax side of the double entry.
# Movements on these are internal bookkeeping, never a position we hold.
CASH_SECURITY_IDS = {
    "99028": "foreign-currency cash",
    "99218": "settlement liability",
    "99226": "settlement receivable",
    "9999905": "bank deposit",
    "9992983": "tax",
    "9992985": "deferred tax",
    "9993983": "tax shield",
}

ACTION_KINDS = {
    "העברה": "external",        # money into / out of the whole account
    "הפ/דיב": "dividend",       # dividend credited
    "מש/מסח": "dividend_tax",   # foreign withholding tax on that dividend
    "מש/עמל": "dividend_fee",   # collection commission on that dividend
    "ריבית": "interest",        # interest on the cash balance
    "עמלה": "fee",              # account management fee
    "מ/ע/סכ": "fee",            # ADR custody fee
    "ק/חול": "trade",           # buy/sell, foreign exchange
    "ק/רצף": "trade",           # buy/sell, Tel Aviv exchange
    "ק/מטח": "trade",           # foreign-currency money-market fund
    "מ/מטח": "trade",           # foreign-currency money-market fund
    "קניה": "trade",            # buy (local funds) — unless a cash pseudo-security
    "מכירה": "trade",           # sell (local funds) — unless a cash pseudo-security
    "הפקדה": "internal",        # cash leg of a settlement
    "משיכה": "internal",        # cash leg of a settlement
}

# A ``הפקדה`` naming a bank account ("123456/78/90") is a real transfer in.
BANK_ACCOUNT_NAME = re.compile(r"^\s*\d{4,}/\d+")

# Dividend/tax/fee rows name the security as "<prefix><TICKER> US".
DIVIDEND_PREFIXES = ("דיב/", "מסח/", "ע.חברה")

# --- Asset classification --------------------------------------------------
# Checked in order; first keyword hit wins. Keeps the allocation donut to a
# handful of slices instead of one per security.
ASSET_CLASS_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Money Market", ("כספית", "כספ ", "כספי", "MONEY MARKET")),
    ("Bonds", ("גוב", "צמודות", "אגח", "אג\"ח", "BOND", "TREASURY")),
    ("ETF", ("ETF", "VANGUARD", "ISHARES", "SPDR", "INVESCO", "MTF", "קסם",
             "אשס", "תכלית", "הראל סל", "מגדל סל", "UCITS", "INDEX")),
]
DEFAULT_ASSET_CLASS = "Stocks"


def _asset_class(name: str) -> str:
    upper = str(name).upper()
    for label, keywords in ASSET_CLASS_RULES:
        if any(k.upper() in upper for k in keywords):
            return label
    return DEFAULT_ASSET_CLASS


def _ticker_from_security_name(name: str) -> str:
    """``VANGUARD TO(VTI`` -> ``VTI``; ``VOO US`` -> ``VOO``; else ``""``."""
    text = str(name).strip()
    paren = re.search(r"\(([A-Z]{1,5})\)?\s*$", text)
    if paren:
        return paren.group(1)
    us = re.match(r"^([A-Z]{1,5})\s+US\b", text)
    if us:
        return us.group(1)
    return ""


def _ticker_from_dividend_name(name: str) -> str:
    """``דיב/VTI US`` / ``מסח/VTI US`` / ``ע.חברהVTI US`` -> ``VTI``."""
    text = str(name).strip()
    for prefix in DIVIDEND_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    else:
        return ""
    match = re.match(r"^([A-Z.]{1,6})", text.strip())
    return match.group(1).rstrip(".") if match else ""


# --- File reading ----------------------------------------------------------
def _read_raw(data: bytes, filename: str) -> pd.DataFrame:
    """Read an upload into a header-less frame (the real header is found later)."""
    suffix = Path(filename).suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls"):
        return pd.read_excel(io.BytesIO(data), header=None)
    for encoding in ("utf-8-sig", "cp1255", "utf-8", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(data), header=None, encoding=encoding)
        except (UnicodeDecodeError, pd.errors.ParserError):
            continue
    raise ValueError(f"could not decode {filename} as CSV or Excel")


def _find_header_row(raw: pd.DataFrame) -> int:
    """Index of the row holding ``שם נייר`` — the real column header."""
    for idx in range(min(len(raw), 40)):
        values = {str(v).strip() for v in raw.iloc[idx].tolist()}
        if "שם נייר" in values:
            return idx
    raise ValueError("no 'שם נייר' header row found — is this a broker export?")


def _preamble_meta(raw: pd.DataFrame, header_row: int) -> dict:
    """Account number and as-of date from the title block above the header."""
    meta: dict = {"account": None, "as_of": None}
    for idx in range(header_row):
        cell = str(raw.iat[idx, 0]) if raw.shape[1] else ""
        if account := re.search(r"חשבון:\s*([\d\-]+)", cell):
            meta["account"] = account.group(1)
        if as_of := re.search(r"תאריך נכונות הנתונים:\s*(\d{2}/\d{2}/\d{4})", cell):
            meta["as_of"] = pd.to_datetime(as_of.group(1), dayfirst=True)
    return meta


def _numeric(frame: pd.DataFrame, columns) -> pd.DataFrame:
    for column in columns:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def parse_export(data: bytes, filename: str) -> tuple[str, pd.DataFrame, dict]:
    """Detect and parse one broker export.

    Returns ``(kind, frame, meta)`` where ``kind`` is ``"journal"`` or
    ``"holdings"``.
    """
    raw = _read_raw(data, filename)
    header_row = _find_header_row(raw)
    meta = _preamble_meta(raw, header_row)

    frame = raw.iloc[header_row + 1:].copy()
    frame.columns = [str(c).strip() for c in raw.iloc[header_row].tolist()]
    frame = frame.loc[:, [c for c in frame.columns if c and c != "nan"]]
    frame = frame.dropna(how="all")

    if "פעולה" in frame.columns:
        frame = frame.rename(columns=JOURNAL_COLUMNS)
        frame = frame[frame["action"].notna()]
        return "journal", _normalise_journal(frame), meta
    if "כמות בתיק" in frame.columns:
        frame = frame.rename(columns=HOLDINGS_COLUMNS)
        frame = frame[frame["name"].notna()]
        return "holdings", _normalise_holdings(frame, meta), meta
    raise ValueError(
        f"{filename}: recognised a broker export but not which kind "
        "(expected a 'פעולה' or 'כמות בתיק' column)")


def _normalise_journal(frame: pd.DataFrame) -> pd.DataFrame:
    numeric = ["qty", "price", "fx_rate", "tax_foreign", "tax_israel",
               "tax_pct", "value", "value_ils", "fee"]
    frame = _numeric(frame, numeric)
    frame["security_id"] = frame["security_id"].astype(str).str.strip()
    frame["name"] = frame["name"].astype(str).str.strip()
    for column in ("date_entry", "date_value"):
        frame[column] = pd.to_datetime(frame[column], dayfirst=True, errors="coerce")
    frame["date"] = frame["date_value"].fillna(frame["date_entry"])
    frame = frame[frame["date"].notna()]
    return _classify_journal(frame).reset_index(drop=True)


def _classify_journal(frame: pd.DataFrame) -> pd.DataFrame:
    """Tag each row with a ``kind`` and a ``ticker`` where one is identifiable."""
    frame = frame.copy()
    frame["kind"] = frame["action"].map(ACTION_KINDS).fillna("other")

    is_cash_security = frame["security_id"].isin(CASH_SECURITY_IDS)
    # קניה/מכירה against a cash pseudo-security is an FX or tax booking, not a trade.
    frame.loc[frame["kind"].eq("trade") & is_cash_security, "kind"] = "internal"
    # A deposit naming a bank account is real money arriving from outside.
    frame.loc[frame["kind"].eq("internal")
              & frame["action"].eq("הפקדה")
              & frame["name"].str.match(BANK_ACCOUNT_NAME, na=False), "kind"] = "external"

    frame["ticker"] = ""
    dividend_kinds = frame["kind"].isin(["dividend", "dividend_tax", "dividend_fee"])
    frame.loc[dividend_kinds, "ticker"] = (
        frame.loc[dividend_kinds, "name"].map(_ticker_from_dividend_name))
    trades = frame["kind"].eq("trade")
    frame.loc[trades, "ticker"] = frame.loc[trades, "name"].map(_ticker_from_security_name)

    # Dividend tax and fees are money leaving; the broker reports them unsigned.
    outflow = frame["kind"].isin(["dividend_tax", "dividend_fee"])
    frame.loc[outflow, "value_ils"] = -frame.loc[outflow, "value_ils"].abs()
    return frame


def _normalise_holdings(frame: pd.DataFrame, meta: dict) -> pd.DataFrame:
    numeric = ["price", "qty", "value_ils", "value_ccy", "day_pct", "day_ccy",
               "cost_price", "gain_pct", "gain_ccy", "gain_ils", "weight", "lent"]
    frame = _numeric(frame, numeric)
    frame["security_id"] = frame["security_id"].astype(str).str.strip()
    frame["name"] = frame["name"].astype(str).str.strip()
    frame = frame[frame["qty"].fillna(0) != 0]

    frame["asset_class"] = frame["name"].map(_asset_class)
    frame["cost_ils"] = frame["value_ils"] - frame["gain_ils"]
    # value_ccy < value_ils means the position is priced in a foreign currency.
    frame["currency"] = ["USD" if abs(v - c) > 0.01 else "ILS"
                         for v, c in zip(frame["value_ils"].fillna(0),
                                         frame["value_ccy"].fillna(0))]
    frame["as_of"] = meta.get("as_of")
    return frame.reset_index(drop=True)


# --- Persistence -----------------------------------------------------------
JOURNAL_KEY = ["date_entry", "date_value", "name", "security_id", "action",
               "qty", "value_ils"]


def _ensure_dirs() -> None:
    for directory in (config.INVEST_DIR, config.INVEST_RAW_DIR, config.INVEST_SNAPSHOT_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def save_upload(filename: str, contents: str) -> dict:
    """Persist one uploaded file (Dash ``dcc.Upload`` base64 payload).

    Returns a status dict: ``{ok, kind, message, rows, added}``.
    """
    _ensure_dirs()
    try:
        _, _, payload = contents.partition(",")
        data = base64.b64decode(payload)
        kind, frame, meta = parse_export(data, filename)
    except Exception as exc:
        return {"ok": False, "kind": None, "message": f"{filename}: {exc}",
                "rows": 0, "added": 0}

    (config.INVEST_RAW_DIR / Path(filename).name).write_bytes(data)

    if kind == "journal":
        added = _merge_journal(frame)
        span = f"{frame['date'].min():%b %Y} – {frame['date'].max():%b %Y}"
        message = (f"Journal · {len(frame)} rows ({span}) · "
                   f"{added} new, {len(frame) - added} already known")
    else:
        as_of = meta.get("as_of") or datetime.today()
        path = config.INVEST_SNAPSHOT_DIR / f"holdings_{as_of:%Y-%m-%d}.csv"
        existed = path.exists()
        frame.to_csv(path, index=False)
        added = len(frame)
        message = (f"Holdings · {len(frame)} positions as of {as_of:%d %b %Y}"
                   f"{' (snapshot replaced)' if existed else ''}")

    return {"ok": True, "kind": kind, "message": message,
            "rows": len(frame), "added": added, "account": meta.get("account")}


def _merge_journal(frame: pd.DataFrame) -> int:
    """Append only rows we have not seen before. Returns the number added."""
    if config.INVEST_JOURNAL_FILE.exists():
        existing = _read_stored_journal()
        combined = pd.concat([existing, frame], ignore_index=True)
        before = len(existing)
    else:
        combined = frame
        before = 0
    combined = combined.drop_duplicates(subset=JOURNAL_KEY, keep="first")
    combined = combined.sort_values("date", ascending=False).reset_index(drop=True)
    combined.to_csv(config.INVEST_JOURNAL_FILE, index=False)
    return len(combined) - before


def _read_stored_journal() -> pd.DataFrame:
    frame = pd.read_csv(config.INVEST_JOURNAL_FILE)
    for column in ("date", "date_entry", "date_value"):
        if column in frame.columns:
            frame[column] = pd.to_datetime(frame[column], errors="coerce")
    frame["security_id"] = frame["security_id"].astype(str)
    frame["ticker"] = frame["ticker"].fillna("") if "ticker" in frame else ""
    return frame


def clear_investments() -> None:
    """Delete every stored investment file (raw uploads, journal, snapshots)."""
    if config.INVEST_DIR.exists():
        shutil.rmtree(config.INVEST_DIR)
    _ensure_dirs()


# --- Loaded model ----------------------------------------------------------
@dataclass
class InvestmentPortfolio:
    holdings: pd.DataFrame = field(default_factory=pd.DataFrame)
    journal: pd.DataFrame = field(default_factory=pd.DataFrame)
    snapshots: pd.DataFrame = field(default_factory=pd.DataFrame)
    as_of: datetime | None = None
    account: str | None = None

    @property
    def is_empty(self) -> bool:
        return self.holdings.empty and self.journal.empty


def load_investments() -> InvestmentPortfolio:
    """Load whatever has been uploaded so far."""
    _ensure_dirs()

    journal = pd.DataFrame()
    if config.INVEST_JOURNAL_FILE.exists():
        try:
            journal = _read_stored_journal()
        except Exception as exc:  # pragma: no cover - defensive
            print(f"Warning: could not load investment journal: {exc}")

    snapshot_files = sorted(config.INVEST_SNAPSHOT_DIR.glob("holdings_*.csv"))
    holdings, rows = pd.DataFrame(), []
    for path in snapshot_files:
        try:
            frame = pd.read_csv(path)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"Warning: could not load {path.name}: {exc}")
            continue
        frame["security_id"] = frame["security_id"].astype(str)
        as_of = pd.to_datetime(path.stem.removeprefix("holdings_"))
        rows.append({"date": as_of,
                     "value": frame["value_ils"].sum(),
                     "cost": frame["cost_ils"].sum()})
        holdings = frame  # snapshot_files is sorted, so the last one is newest

    snapshots = pd.DataFrame(rows).sort_values("date") if rows else pd.DataFrame()
    as_of = snapshots["date"].max() if not snapshots.empty else None
    account = None
    if not journal.empty and "account" in journal.columns:
        account = journal["account"].dropna().iloc[0] if journal["account"].notna().any() else None

    return InvestmentPortfolio(holdings=holdings, journal=journal,
                               snapshots=snapshots, as_of=as_of, account=account)


# --- Money-weighted return -------------------------------------------------
def xirr(flows: list[tuple[datetime, float]], *, guess_low=-0.999, guess_high=10.0) -> float | None:
    """Annualised money-weighted return for dated cash flows (bisection).

    ``flows`` are signed from the investor's point of view: money paid *in* is
    negative, money coming *out* (including the closing value) is positive.
    Returns ``None`` when the flows have no sign change, so no rate exists.
    """
    if len(flows) < 2:
        return None
    amounts = [amount for _, amount in flows]
    if not (min(amounts) < 0 < max(amounts)):
        return None

    flows = sorted(flows, key=lambda f: f[0])
    start = flows[0][0]
    years = [(date - start).days / 365.0 for date, _ in flows]

    def npv(rate: float) -> float:
        return sum(amount / (1.0 + rate) ** year for year, (_, amount) in zip(years, flows))

    low, high = guess_low, guess_high
    npv_low, npv_high = npv(low), npv(high)
    if npv_low * npv_high > 0:
        return None
    for _ in range(200):
        mid = (low + high) / 2
        value = npv(mid)
        if abs(value) < 1e-6:
            return mid
        if npv_low * value < 0:
            high, npv_high = mid, value
        else:
            low, npv_low = mid, value
    return (low + high) / 2


def _estimated_opening_value(portfolio: InvestmentPortfolio) -> float:
    """Cost basis of the shares already held when the journal window opens.

    Positions bought before the export window have no purchase rows, so their
    cost basis is the only proxy we have for their value at the window start.
    It understates market value, which flatters the return — hence every place
    this feeds into is labelled an estimate.
    """
    holdings, journal = portfolio.holdings, portfolio.journal
    if holdings.empty or journal.empty:
        return 0.0
    trades = journal[journal["kind"].eq("trade")]
    bought = trades.groupby("security_id")["qty"].sum() if not trades.empty else pd.Series(dtype=float)

    opening = 0.0
    for row in holdings.itertuples():
        qty = float(row.qty or 0.0)
        if qty <= 0:
            continue
        in_window = max(float(bought.get(row.security_id, 0.0)), 0.0)
        pre_existing_share = max(qty - in_window, 0.0) / qty
        # Scale the position's total cost rather than qty x cost_price: Tel Aviv
        # securities are quoted in agorot, so the per-unit price is not in ILS.
        opening += float(row.cost_ils or 0.0) * pre_existing_share
    return opening


# --- Metrics ---------------------------------------------------------------
def _sum(frame: pd.DataFrame, kind: str, column: str = "value_ils") -> float:
    if frame.empty or "kind" not in frame.columns:
        return 0.0
    return float(frame.loc[frame["kind"].eq(kind), column].sum())


def calculate_metrics(portfolio: InvestmentPortfolio, quotes: dict | None = None,
                      fx_rate: float | None = None, forecast: dict | None = None) -> dict:
    """Headline investment metrics. Every value is ILS unless the key says %.

    ``quotes``/``fx_rate`` are optional; when given, live-revalued figures are
    added alongside (never in place of) the snapshot ones.
    """
    holdings, journal = portfolio.holdings, portfolio.journal
    metrics: dict = {"has_holdings": not holdings.empty, "has_journal": not journal.empty}

    # --- position metrics (exact: straight from the snapshot) --------------
    total_value = float(holdings["value_ils"].sum()) if not holdings.empty else 0.0
    total_cost = float(holdings["cost_ils"].sum()) if not holdings.empty else 0.0
    metrics["total_value"] = total_value
    metrics["total_cost"] = total_cost
    metrics["unrealized_pl"] = total_value - total_cost
    metrics["unrealized_pct"] = ((total_value - total_cost) / total_cost * 100) if total_cost else 0.0
    metrics["num_holdings"] = int(len(holdings))

    # The broker's weights are a share of the *whole* account, so a shortfall
    # below 100% is the uninvested cash the holdings sheet does not list.
    weight_sum = float(holdings["weight"].sum()) if not holdings.empty else 0.0
    if 50.0 < weight_sum < 99.95:
        account_value = total_value / (weight_sum / 100.0)
        metrics["est_cash"] = account_value - total_value
        metrics["account_value"] = account_value
    else:
        metrics["est_cash"] = 0.0
        metrics["account_value"] = total_value

    # Live revaluation: a fresher view of the same positions, never a substitute
    # for the snapshot (see revalue() — Tel Aviv listings keep snapshot prices).
    live = revalue(holdings, quotes, fx_rate)
    metrics["has_live"] = live["priced"] > 0
    metrics["live_value"] = live["live_value"]
    metrics["live_coverage_pct"] = live["coverage_pct"]
    metrics["live_priced"] = live["priced"]
    metrics["live_drift"] = live["drift"]
    metrics["live_drift_pct"] = live["drift_pct"]
    metrics["live_account_value"] = live["live_value"] + metrics["est_cash"] if live["priced"] else 0.0
    metrics["live_unrealized_pl"] = live["live_value"] - total_cost if live["priced"] else 0.0

    if not holdings.empty:
        best = holdings.loc[holdings["gain_ils"].idxmax()]
        worst = holdings.loc[holdings["gain_ils"].idxmin()]
        metrics["best_name"], metrics["best_gain"] = best["name"], float(best["gain_ils"])
        metrics["best_pct"] = float(best["gain_pct"])
        metrics["worst_name"], metrics["worst_gain"] = worst["name"], float(worst["gain_ils"])
        metrics["worst_pct"] = float(worst["gain_pct"])

    # --- journal metrics ---------------------------------------------------
    metrics["dividends_gross"] = _sum(journal, "dividend")
    metrics["dividend_tax"] = _sum(journal, "dividend_tax")
    metrics["dividend_fees"] = _sum(journal, "dividend_fee")
    metrics["dividends_net"] = (metrics["dividends_gross"] + metrics["dividend_tax"]
                                + metrics["dividend_fees"])
    metrics["interest"] = _sum(journal, "interest")
    account_fees = _sum(journal, "fee")
    # Only positive fees: FX fund switches book the same commission twice, once
    # on each leg with opposite signs.
    trade_commission = float(journal["fee"].clip(lower=0).sum()) if not journal.empty and "fee" in journal else 0.0
    metrics["fees_total"] = abs(account_fees) + trade_commission + abs(metrics["dividend_fees"])

    external = journal[journal["kind"].eq("external")] if not journal.empty else pd.DataFrame()
    if not external.empty:
        metrics["deposits"] = float(external.loc[external["value_ils"] > 0, "value_ils"].sum())
        metrics["withdrawals"] = float(external.loc[external["value_ils"] < 0, "value_ils"].sum())
        metrics["net_deposits"] = metrics["deposits"] + metrics["withdrawals"]
        metrics["window_start"] = journal["date"].min()
        metrics["window_end"] = journal["date"].max()
    else:
        metrics["deposits"] = metrics["withdrawals"] = metrics["net_deposits"] = 0.0
        metrics["window_start"] = metrics["window_end"] = None

    # Trailing-twelve-month dividends, and the yield they represent today.
    metrics["dividends_ttm"] = 0.0
    metrics["dividend_yield_pct"] = 0.0
    if not journal.empty:
        cutoff = journal["date"].max() - pd.DateOffset(years=1)
        recent = journal[journal["date"] > cutoff]
        ttm = (_sum(recent, "dividend") + _sum(recent, "dividend_tax")
               + _sum(recent, "dividend_fee"))
        metrics["dividends_ttm"] = ttm
        if total_value:
            metrics["dividend_yield_pct"] = ttm / total_value * 100

    # --- forward dividend income (from live per-share payout data) ----------
    forecast = forecast or {}
    metrics["expected_dividends_net"] = forecast.get("annual_net", 0.0)
    metrics["expected_dividends_gross"] = forecast.get("annual_gross", 0.0)
    metrics["expected_monthly_net"] = forecast.get("monthly_avg_net", 0.0)
    metrics["expected_payers"] = forecast.get("payers", 0)
    metrics["expected_yield_pct"] = (
        forecast.get("annual_gross", 0.0) / total_value * 100 if total_value else 0.0)

    # --- total return: price change plus the income the journal shows -------
    # Return on cost counts price change only. Dividends and interest are cash
    # that never enters a position's value, so they are added separately here.
    income = metrics["dividends_net"] + metrics["interest"] - metrics["fees_total"]
    metrics["income_return"] = income
    metrics["total_return"] = metrics["unrealized_pl"] + income
    metrics["total_return_pct"] = (metrics["total_return"] / total_cost * 100) if total_cost else 0.0
    metrics["income_return_pct"] = (income / total_cost * 100) if total_cost else 0.0

    # --- money-weighted return (estimated) ---------------------------------
    metrics["xirr_pct"] = None
    metrics["opening_value"] = 0.0
    if not external.empty and total_value:
        opening = _estimated_opening_value(portfolio)
        metrics["opening_value"] = opening
        flows: list[tuple[datetime, float]] = []
        start = journal["date"].min()
        if opening > 0:
            flows.append((start, -opening))
        flows += [(row.date, -float(row.value_ils)) for row in external.itertuples()]
        flows.append((portfolio.as_of or journal["date"].max(), metrics["account_value"]))
        rate = xirr(flows)
        if rate is not None:
            metrics["xirr_pct"] = rate * 100

    return metrics


def summary_rows(metrics: dict, symbol: str = "₪") -> list[dict]:
    """Rows for the investment summary table."""
    def money(key: str) -> str:
        return f"{symbol}{metrics.get(key, 0):,.0f}"

    rows: list[dict] = []
    # Position rows need a holdings snapshot; without one they would all read ₪0.
    if metrics.get("has_holdings"):
        rows += [
            {"Metric": "Market value of positions", "Value": money("total_value")},
            {"Metric": "Cost basis", "Value": money("total_cost")},
            {"Metric": "Unrealised profit / loss", "Value": money("unrealized_pl")},
            {"Metric": "Total return on cost", "Value": f"{metrics.get('unrealized_pct', 0):.2f}%"},
            {"Metric": "Uninvested cash (derived from weights)", "Value": money("est_cash")},
            {"Metric": "Total account value", "Value": money("account_value")},
            {"Metric": "Positions held", "Value": f"{metrics.get('num_holdings', 0)}"},
        ]
    if metrics.get("has_journal"):
        start, end = metrics.get("window_start"), metrics.get("window_end")
        window = f"{start:%d %b %Y} – {end:%d %b %Y}" if start is not None and end is not None else "—"
        rows += [
            {"Metric": "— journal window —", "Value": window},
            {"Metric": "Deposits in", "Value": money("deposits")},
            {"Metric": "Withdrawals out", "Value": money("withdrawals")},
            {"Metric": "Net deposits", "Value": money("net_deposits")},
            {"Metric": "Dividends received (gross)", "Value": money("dividends_gross")},
            {"Metric": "Foreign withholding tax", "Value": money("dividend_tax")},
            {"Metric": "Dividends net of tax", "Value": money("dividends_net")},
            {"Metric": "Dividends last 12 months", "Value": money("dividends_ttm")},
        ]
        if metrics.get("has_holdings"):
            rows.append({"Metric": "Dividend yield on current value",
                         "Value": f"{metrics.get('dividend_yield_pct', 0):.2f}%"})
        rows += [
            {"Metric": "Interest on cash", "Value": money("interest")},
            {"Metric": "Fees and commissions", "Value": money("fees_total")},
        ]
    if metrics.get("expected_dividends_net"):
        rows += [
            {"Metric": "— expected dividend income —", "Value": ""},
            {"Metric": "Forward annual dividends (gross)", "Value": money("expected_dividends_gross")},
            {"Metric": "Forward annual dividends (net of tax)", "Value": money("expected_dividends_net")},
            {"Metric": "Average per month (net)", "Value": money("expected_monthly_net")},
            {"Metric": "Forward yield on current value",
             "Value": f"{metrics.get('expected_yield_pct', 0):.2f}%"},
            {"Metric": "Paying holdings", "Value": f"{metrics.get('expected_payers', 0)}"},
        ]
        if metrics.get("has_holdings"):
            rows += [
                {"Metric": "— total return —", "Value": ""},
                {"Metric": "Price change (return on cost)",
                 "Value": f"{metrics.get('unrealized_pct', 0):+.2f}%"},
                {"Metric": "Income after fees (dividends + interest)",
                 "Value": f"{metrics.get('income_return_pct', 0):+.2f}%"},
                {"Metric": "Total return on cost",
                 "Value": f"{metrics.get('total_return_pct', 0):+.2f}%"},
                {"Metric": "  ↳ in shekels", "Value": money("total_return")},
            ]
        if metrics.get("xirr_pct") is not None:
            rows.append({"Metric": "Annualised return (XIRR, estimated)",
                         "Value": f"{metrics['xirr_pct']:.2f}%"})
            rows.append({"Metric": "  ↳ assumed opening balance", "Value": money("opening_value")})
    return rows


# --- Freshness & live revaluation ------------------------------------------
# A holdings snapshot is a point-in-time file, so it goes out of date the moment
# the market moves. These bound how loudly we say so.
SNAPSHOT_FRESH_DAYS = 14
SNAPSHOT_STALE_DAYS = 45


def snapshot_status(portfolio: InvestmentPortfolio, today: datetime | None = None) -> dict:
    """How current the holdings snapshot is: ``missing``/``fresh``/``aging``/``stale``."""
    if portfolio.holdings.empty or portfolio.as_of is None:
        return {"level": "missing", "days": None, "as_of": None,
                "label": "No holdings snapshot",
                "message": "No holdings export imported yet — portfolio value, "
                           "allocation and profit/loss are unavailable."}

    as_of = pd.Timestamp(portfolio.as_of)
    days = max((pd.Timestamp(today or datetime.today()).normalize() - as_of.normalize()).days, 0)
    stamp = f"{as_of:%d %b %Y}"
    if days <= SNAPSHOT_FRESH_DAYS:
        level = "fresh"
        message = f"Holdings snapshot is current ({stamp}, {days} day{'s' * (days != 1)} old)."
    elif days <= SNAPSHOT_STALE_DAYS:
        level = "aging"
        message = (f"Holdings snapshot is {days} days old ({stamp}). Portfolio value "
                   "and profit/loss are as at that date — download a fresh "
                   "נתוני חשבון to bring them up to date.")
    else:
        level = "stale"
        message = (f"Holdings snapshot is {days} days old ({stamp}). Portfolio value, "
                   "allocation and profit/loss are badly out of date — download a "
                   "fresh נתוני חשבון export.")
    return {"level": level, "days": days, "as_of": as_of,
            "label": f"as of {stamp} · {days}d old", "message": message}


def journal_status(portfolio: InvestmentPortfolio, today: datetime | None = None) -> dict:
    """How far the imported movements reach — brokers post these with a lag."""
    if portfolio.journal.empty:
        return {"level": "missing", "days": None, "last": None,
                "message": "No movements export imported yet."}
    last = pd.Timestamp(portfolio.journal["date"].max())
    days = max((pd.Timestamp(today or datetime.today()).normalize() - last.normalize()).days, 0)
    level = "fresh" if days <= SNAPSHOT_STALE_DAYS else "aging"
    return {"level": level, "days": days, "last": last,
            "message": f"Latest movement {last:%d %b %Y} ({days} days ago)."}


def revalue(holdings: pd.DataFrame, quotes: dict | None, fx_rate: float | None) -> dict:
    """Re-price holdings at live prices where a quote exists.

    Foreign positions are re-valued as ``qty x live price x live USD/ILS``.
    Everything else — Tel Aviv listings, anything without a quote — keeps its
    snapshot value, so the result is a blend and ``coverage_pct`` says how much
    of it is actually live.
    """
    empty = {"live_value": 0.0, "coverage_pct": 0.0, "priced": 0,
             "drift": 0.0, "drift_pct": 0.0, "values": None}
    if holdings.empty or not quotes or not fx_rate:
        return empty

    values, priced_value, priced = [], 0.0, 0
    for row in holdings.itertuples():
        snapshot_value = float(row.value_ils or 0.0)
        quote = quotes.get(str(row.security_id))
        price = (quote or {}).get("price")
        # Only foreign positions: a TASE quote would be in agorot, not the
        # currency the position's own price column is quoted in.
        if quote and price and row.currency != "ILS":
            live = float(row.qty) * float(price) * fx_rate
            values.append(live)
            priced_value += snapshot_value
            priced += 1
        else:
            values.append(snapshot_value)

    if not priced:
        return empty

    snapshot_total = float(holdings["value_ils"].sum())
    live_total = float(sum(values))
    return {
        "live_value": live_total,
        "coverage_pct": priced_value / snapshot_total * 100 if snapshot_total else 0.0,
        "priced": priced,
        "drift": live_total - snapshot_total,
        "drift_pct": (live_total / snapshot_total - 1) * 100 if snapshot_total else 0.0,
        "values": pd.Series(values, index=holdings.index),
    }


def missing_export_hint(portfolio: InvestmentPortfolio) -> str:
    """Which of the two exports is still missing, and what it would unlock."""
    if portfolio.is_empty:
        return ""
    if portfolio.holdings.empty:
        return ("Movements imported. Add a holdings export (נתוני חשבון / יתרות מקוונות) "
                "to unlock portfolio value, allocation, profit/loss and XIRR — the "
                "movements file has no cost basis for positions opened before its window.")
    if portfolio.journal.empty:
        return ("Holdings imported. Add a movements export (תנועות היסטוריות) to unlock "
                "dividends, fees, interest, deposits and withdrawals.")
    return ""


def holdings_table_rows(holdings: pd.DataFrame, quotes: dict | None = None,
                        forecast: dict | None = None) -> list[dict]:
    """Rows for the holdings DataTable, formatted for reading.

    ``quotes`` optionally maps security id -> live quote (see :mod:`quotes`);
    ``forecast`` is the output of :func:`dividend_forecast`. Holdings without
    either simply leave those columns blank.
    """
    if holdings.empty:
        return []
    quotes = quotes or {}
    dividends = {h["security_id"]: h for h in (forecast or {}).get("by_holding", [])}
    frame = holdings.sort_values("value_ils", ascending=False)
    rows = []
    for _, row in frame.iterrows():
        quote = quotes.get(str(row["security_id"]), {})
        payout = dividends.get(str(row["security_id"]), {})
        rows.append({
            "Security": row["name"],
            "Class": row["asset_class"],
            "Ccy": row["currency"],
            "Qty": float(row["qty"]),
            "Price": float(row["price"]),
            "Cost": float(row["cost_price"]),
            "Value": float(row["value_ils"]),
            "P/L": float(row["gain_ils"]),
            "P/L %": float(row["gain_pct"]),
            "Weight %": float(row["weight"]),
            "Day %": quote.get("day_pct"),
            "vs 52w High %": quote.get("off_high_pct"),
            "Div/yr ₪": payout.get("annual_net"),
            "Div Yield %": payout.get("yield_on_value"),
        })
    return rows


MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def dividend_net_ratio(journal: pd.DataFrame) -> float | None:
    """What fraction of gross dividends actually reached the account.

    Derived from your own history rather than assumed, so it reflects the tax
    treaty rate the broker really applied plus any collection commission.
    """
    if journal.empty or "kind" not in journal.columns:
        return None
    gross = _sum(journal, "dividend")
    if gross <= 0:
        return None
    net = gross + _sum(journal, "dividend_tax") + _sum(journal, "dividend_fee")
    ratio = net / gross
    return ratio if 0 < ratio <= 1 else None


def dividend_forecast(holdings: pd.DataFrame, quotes: dict | None,
                      fx_rate: float | None, net_ratio: float | None = None) -> dict:
    """Forward dividend income implied by the positions held today.

    Each holding's trailing-twelve-month dividend *per share* is multiplied by
    the quantity currently held, so it answers "what would I receive over the
    next year if I changed nothing and payouts held". The month-by-month split
    reuses each security's actual payment months, which is why the result is
    lumpy rather than a flat twelfth of the annual figure.

    This is an estimate, not a promise: companies cut and raise dividends, and
    the trailing year may contain specials.
    """
    blank = {"annual_gross": 0.0, "annual_net": 0.0, "monthly_avg_net": 0.0,
             "monthly": [], "by_holding": [], "payers": 0, "net_ratio": net_ratio,
             "covered_value": 0.0, "uncovered": [], "has_forecast": False}
    if holdings.empty or not quotes or not fx_rate:
        return blank

    ratio = net_ratio if net_ratio else 1.0
    months = {m: 0.0 for m in range(1, 13)}
    by_holding, uncovered, covered_value = [], [], 0.0

    for row in holdings.itertuples():
        quote = quotes.get(str(row.security_id))
        # Israeli money-market and accumulating funds do not distribute at all,
        # so leaving them out is correct rather than a gap — but say which.
        if not quote or row.currency == "ILS":
            uncovered.append(row.name)
            continue
        per_share = quote.get("ttm_dividend") or 0.0
        qty = float(row.qty or 0.0)
        if per_share <= 0 or qty <= 0:
            continue

        annual_gross = qty * per_share * fx_rate
        for event in quote.get("dividends", []):
            months[event["month"]] += event["amount"] * qty * fx_rate
        covered_value += float(row.value_ils or 0.0)
        by_holding.append({
            "security_id": str(row.security_id),
            "name": row.name,
            "ticker": quote.get("symbol", ""),
            "qty": qty,
            "per_share": per_share,
            "annual_gross": annual_gross,
            "annual_net": annual_gross * ratio,
            "yield_on_value": (annual_gross / float(row.value_ils) * 100
                               if row.value_ils else 0.0),
            "yield_on_cost": (annual_gross / float(row.cost_ils) * 100
                              if row.cost_ils else 0.0),
        })

    if not by_holding:
        return blank

    annual_gross = sum(h["annual_gross"] for h in by_holding)
    monthly = [{"month": m, "label": MONTH_NAMES[m - 1],
                "gross": months[m], "net": months[m] * ratio} for m in range(1, 13)]
    by_holding.sort(key=lambda h: h["annual_gross"], reverse=True)
    return {
        "annual_gross": annual_gross,
        "annual_net": annual_gross * ratio,
        "monthly_avg_net": annual_gross * ratio / 12,
        "monthly": monthly,
        "by_holding": by_holding,
        "payers": len(by_holding),
        "net_ratio": net_ratio,
        "covered_value": covered_value,
        "uncovered": uncovered,
        "has_forecast": True,
    }


def flows_totals(journal: pd.DataFrame) -> dict:
    """In / out / net totals for the deposits-and-withdrawals table."""
    empty = {"count": 0, "deposits": 0.0, "withdrawals": 0.0, "net": 0.0}
    if journal.empty or "kind" not in journal.columns:
        return empty
    external = journal[journal["kind"].eq("external")]
    if external.empty:
        return empty
    amounts = external["value_ils"]
    return {
        "count": int(len(external)),
        "deposits": float(amounts[amounts > 0].sum()),
        "withdrawals": float(amounts[amounts < 0].sum()),
        "net": float(amounts.sum()),
    }


def return_breakdown(metrics: dict) -> list[dict]:
    """Total return split into where it actually came from.

    Capital appreciation is unrealised gain on today's positions; the income and
    cost items are whatever the imported journal covers. The two can span
    different periods, which is why the chart says so.
    """
    return [
        {"label": "Cost basis", "amount": metrics.get("total_cost", 0.0), "kind": "base"},
        {"label": "Capital appreciation", "amount": metrics.get("unrealized_pl", 0.0), "kind": "delta"},
        {"label": "Dividends (net of tax)", "amount": metrics.get("dividends_net", 0.0), "kind": "delta"},
        {"label": "Interest on cash", "amount": metrics.get("interest", 0.0), "kind": "delta"},
        {"label": "Fees & commissions", "amount": -abs(metrics.get("fees_total", 0.0)), "kind": "delta"},
        {"label": "Value + income", "amount": 0.0, "kind": "total"},
    ]


def flows_table_rows(journal: pd.DataFrame) -> list[dict]:
    """Every row the parser treated as external money in or out — auditable."""
    if journal.empty or "kind" not in journal.columns:
        return []
    external = journal[journal["kind"].eq("external")].sort_values("date", ascending=False)
    return [{
        "Date": row["date"].strftime("%Y-%m-%d"),
        "Action": row["action"],
        "Description": row["name"],
        "Amount": float(row["value_ils"]),
    } for _, row in external.iterrows()]
