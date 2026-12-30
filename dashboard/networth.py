"""Net-value tracker: reads the hand-maintained ``Finance_summary.xlsx`` (OneDrive)
and re-values its Schwab stock buckets at a LIVE NVDA price and USD/ILS rate.

``Sheet1`` holds one row per snapshot (irregular dates): the individual liquid
accounts (Pepper, Mizrahi, Gemel, study fund, …), the four roll-up buckets
``Liquid Sum`` / ``Vested`` / ``Unvested`` / ``pension fund`` and their
``Total Sum``. Two parameter cells above the header — ``Shekel2dollar`` (₪ per $)
and ``NVDA`` (price) — drive the stock buckets: most rows are formulas such as
``=1108.7*$B$3*$B$2``. Rather than trusting those hand-typed cells, we fetch the
live price and rate (through :mod:`quotes`, i.e. Yahoo) and rescale every row
whose formula references them; rows that are hardcoded numbers are left alone.

Unit caveat: the sheet tracks NVDA in pre-June-2024-split units (its price cell
is ~10x the live post-split price), so the live price is multiplied by an
auto-detected unit factor before it stands in for the sheet's value.

The workbook is re-read on every render so edits made in Excel show up without
restarting; a missing/unreadable file or an offline quote source degrades to a
visible message instead of breaking the tab.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import shutil

import openpyxl
import pandas as pd

from . import config, quotes

BUCKETS = ["Liquid Sum", "Vested", "Unvested", "pension fund"]
STOCK = ["Vested", "Unvested"]                       # the USD (Schwab) buckets
BUCKET_LABELS = {
    "Liquid Sum": "Liquid (bank · gemel · study fund)",
    "Vested": "Vested stock (Schwab)",
    "Unvested": "Unvested stock (Schwab)",
    "pension fund": "Pension fund",
}
TOTAL = "Total Sum"
RATE_PARAM, NVDA_PARAM = "Shekel2dollar", "NVDA"      # the parameter labels in column A
NVDA_SYMBOL = "NVDA"
_UNIT_CANDIDATES = (1, 2, 4, 10, 20, 40)             # NVDA split 4:1 (2021) and 10:1 (2024)
_NON_ACCOUNT = set(BUCKETS) | {TOTAL, "date"}


@dataclass
class Market:
    """Live NVDA price + USD/ILS rate — or, when offline, a marker to use the sheet's."""
    nvda: float | None = None            # live post-split USD price
    rate: float | None = None            # live ₪ per $
    nvda_day_pct: float | None = None
    unit_factor: float = 1.0             # live price × this = the sheet's price units
    fetched_at: datetime | None = None
    live: bool = False
    note: str | None = None
    nvda_history: pd.DataFrame | None = None   # daily split-adjusted closes, for the sensitivity chart


@dataclass
class NetWorth:
    df: pd.DataFrame = field(default_factory=pd.DataFrame)   # dated snapshots, sorted, deduped
    liquid_cols: list[str] = field(default_factory=list)      # the individual liquid accounts
    params: dict = field(default_factory=dict)                # {"Shekel2dollar": 3.05, "NVDA": 2370}
    path: Path | None = None
    error: str | None = None
    sheet_total: float | None = None     # latest Total Sum exactly as the sheet computed it
    market: Market | None = None         # set by revalued()
    invest: "InvestOverride | None" = None   # set by with_investment_account()

    @property
    def ok(self) -> bool:
        return self.error is None and not self.df.empty

    def revalued(self, market: Market) -> "NetWorth":
        """Copy with the stock buckets (and Total) re-priced at ``market``.

        Each row's ``<stock>__nvda`` / ``<stock>__rate`` flags say whether its
        formula referenced the NVDA / rate cell, so only those rows move, each by
        exactly the factor its formula implies. Offline -> factors are 1 (sheet)."""
        if not self.ok:
            return self
        xl_nvda, xl_rate = self.params.get(NVDA_PARAM), self.params.get(RATE_PARAM)
        s_nvda = (market.nvda * market.unit_factor / xl_nvda) if (market.live and market.nvda and xl_nvda) else 1.0
        s_rate = (market.rate / xl_rate) if (market.live and market.rate and xl_rate) else 1.0
        df = self.df.copy()
        for s in STOCK:
            df[s] = (self.df[s].fillna(0.0)
                     * (s_nvda ** self.df[f"{s}__nvda"]) * (s_rate ** self.df[f"{s}__rate"]))
        df[TOTAL] = df[BUCKETS].sum(axis=1)
        return replace(self, df=df, market=market)


@dataclass
class InvestOverride:
    """Record of the brokerage column being taken from the Investments tab."""
    applied: bool = False
    value: float | None = None           # what we substituted in
    sheet_value: float | None = None     # what the spreadsheet cell said
    as_of: datetime | None = None        # when the broker data it came from was valid
    live: bool = False                   # was it re-priced at live market prices
    row_date: datetime | None = None     # the snapshot row we replaced
    note: str = ""                       # why, when it did not apply

    @property
    def delta(self) -> float | None:
        if self.value is None or self.sheet_value is None:
            return None
        return self.value - self.sheet_value


def with_investment_account(nw: "NetWorth", value: float | None, as_of=None, live: bool = False,
                            column: str | None = None) -> "NetWorth":
    """Copy with the brokerage column of the *latest* snapshot taken from the Investments tab.

    Only the latest row is touched. Earlier rows keep the spreadsheet's numbers:
    they were correct on their own dates, and the broker exports do not reach
    back far enough to restate them. ``Liquid Sum`` and ``Total Sum`` are
    recomputed so the roll-ups stay consistent with the substituted cell.
    """
    column = column or config.NETWORTH_INVEST_COLUMN
    if not nw.ok:
        return nw
    if not value or value <= 0:
        return replace(nw, invest=InvestOverride(note="no investment data imported yet"))
    if column not in nw.df.columns:
        return replace(nw, invest=InvestOverride(
            note=f"sheet has no '{column}' column — left as-is"))

    df = nw.df.copy()
    i = df.index[-1]
    sheet_value = float(df.at[i, column]) if pd.notna(df.at[i, column]) else None
    df.at[i, column] = float(value)
    # Roll the change up: the individual accounts make Liquid Sum, the buckets make Total.
    # A row slice spans mixed dtypes, so coerce before summing rather than
    # relying on fillna over an object-dtype Series (deprecated in pandas).
    def _row_sum(cols):
        return float(pd.to_numeric(df.loc[i, cols], errors="coerce").fillna(0.0).sum())

    if "Liquid Sum" in df.columns and nw.liquid_cols:
        df.at[i, "Liquid Sum"] = _row_sum(nw.liquid_cols)
    df.at[i, TOTAL] = _row_sum(BUCKETS)

    return replace(nw, df=df, invest=InvestOverride(
        applied=True, value=float(value), sheet_value=sheet_value,
        as_of=pd.Timestamp(as_of).to_pydatetime() if as_of is not None else None,
        live=live, row_date=pd.Timestamp(df.at[i, "date"]).to_pydatetime()))


def describe_investments(nw: "NetWorth") -> str:
    """One line saying where the brokerage figure came from, and how stale it is."""
    inv = nw.invest
    if inv is None:
        return ""
    if not inv.applied:
        return f"🗂 brokerage column from the spreadsheet — {inv.note}"
    src_desc = "live-repriced" if inv.live else "as exported"
    age = ""
    if inv.as_of is not None:
        days = (datetime.now() - inv.as_of).days
        age = f" (holdings {inv.as_of:%d %b %Y}, {days}d old)"
        if days > 45:
            age += " ⚠️ stale — drop a fresh נתוני חשבון into the Investments tab"
    delta = ""
    if inv.delta is not None and inv.sheet_value:
        delta = (f"  ·  sheet had ₪{inv.sheet_value:,.0f} "
                 f"({inv.delta:+,.0f}, {inv.delta / inv.sheet_value * 100:+.1f}%)")
    return (f"🗂 brokerage ₪{inv.value:,.0f} from the Investments tab, {src_desc}{age}{delta}"
            f"  ·  applied to the {inv.row_date:%d %b %Y} snapshot only")


# --------------------------------------------------------------------------- loading

def _is_date(v) -> bool:
    return hasattr(v, "year") and not isinstance(v, str)


def _cell_pattern(coord: str | None) -> re.Pattern | None:
    """``'B3'`` -> regex matching ``B3`` / ``$B$3`` / ``B$3`` inside a formula."""
    m = re.match(r"^([A-Z]+)(\d+)$", coord or "")
    return re.compile(rf"\$?{m.group(1)}\$?{m.group(2)}(?!\d)") if m else None


def _exposure(formula, nvda_pat, rate_pat) -> tuple[int, int]:
    """(uses NVDA cell, uses rate cell) for one stock cell; a plain number -> (0, 0)."""
    if not (isinstance(formula, str) and formula.startswith("=")):
        return 0, 0
    f = formula.upper()
    return (1 if nvda_pat and nvda_pat.search(f) else 0,
            1 if rate_pat and rate_pat.search(f) else 0)


def _mirror_for_web(path: Path) -> None:
    """Keep a copy of the tracker in the data folder for the browser version."""
    mirror = config.NETWORTH_MIRROR
    if config.WEB or path == mirror or not path.exists():
        return
    try:
        if not mirror.exists() or mirror.stat().st_mtime < path.stat().st_mtime:
            mirror.parent.mkdir(parents=True, exist_ok=True)
            tmp = mirror.with_suffix(".tmp")
            shutil.copy2(path, tmp)
            tmp.replace(mirror)
    except OSError:
        pass  # the copy is a convenience; never let it break the Net Value tab


def load_networth(path: Path = config.NETWORTH_FILE) -> NetWorth:
    """Parse Sheet1 into one row per snapshot, with per-row stock formula flags."""
    path = Path(path)
    _mirror_for_web(path)
    if not path.exists():
        return NetWorth(path=path, error=f"Net-value file not found: {path}")
    try:
        ws_v = openpyxl.load_workbook(path, data_only=True)["Sheet1"]    # cached values
        ws_f = openpyxl.load_workbook(path, data_only=False)["Sheet1"]   # formulas
    except Exception as exc:  # noqa: BLE001 - surface any reader problem in the UI
        return NetWorth(path=path, error=f"Could not read {path.name}: {exc}")

    # Header row = the one holding 'Total Sum' (so rows inserted above never break us).
    hdr = next((r for r in range(1, ws_v.max_row + 1)
                if any(str(c.value).strip() == TOTAL for c in ws_v[r] if c.value is not None)), None)
    if hdr is None:
        return NetWorth(path=path, error=f"{path.name}: Sheet1 has no '{TOTAL}' header row")
    heads = {c.column: str(c.value).strip() for c in ws_v[hdr] if c.value is not None and str(c.value).strip()}
    heads[1] = "date"

    # Parameter rows above the header: label in column A, number in column B.
    params, cells = {}, {}
    for r in range(1, hdr):
        label, val = ws_v.cell(r, 1).value, ws_v.cell(r, 2).value
        if isinstance(label, str) and label.strip() and isinstance(val, (int, float)):
            params[label.strip()] = float(val)
            cells[label.strip()] = ws_v.cell(r, 2).coordinate
    nvda_pat, rate_pat = _cell_pattern(cells.get(NVDA_PARAM)), _cell_pattern(cells.get(RATE_PARAM))
    stock_cols = {s: next((c for c, n in heads.items() if n == s), None) for s in STOCK}

    records = []
    for r in range(hdr + 1, ws_v.max_row + 1):
        d = ws_v.cell(r, 1).value
        if not _is_date(d):                       # skips the 'Start amount' baseline + blanks
            continue
        rec = {"date": pd.Timestamp(d)}
        for col, name in heads.items():
            if name != "date":
                v = ws_v.cell(r, col).value
                rec[name] = float(v) if isinstance(v, (int, float)) else float("nan")
        for s, col in stock_cols.items():
            uses_nvda, uses_rate = _exposure(ws_f.cell(r, col).value if col else None, nvda_pat, rate_pat)
            rec[f"{s}__nvda"], rec[f"{s}__rate"] = uses_nvda, uses_rate
        records.append(rec)
    if not records:
        return NetWorth(path=path, error=f"{path.name}: no dated snapshot rows in Sheet1")

    df = pd.DataFrame(records).sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    # Drop the early rows the user knows are inaccurate (default: before Nov 2022).
    if config.NETWORTH_START_DATE:
        start = pd.Timestamp(config.NETWORTH_START_DATE)
        df = df[df["date"] >= start].reset_index(drop=True)
        if df.empty:
            return NetWorth(path=path, error=f"{path.name}: no snapshots on/after {start:%Y-%m-%d}")
    for c in BUCKETS + [TOTAL]:
        if c not in df.columns:
            df[c] = 0.0
    for s in STOCK:
        for flag in (f"{s}__nvda", f"{s}__rate"):
            df[flag] = df.get(flag, 0).fillna(0).astype(int)
    df[BUCKETS] = df[BUCKETS].fillna(0.0)
    if df[TOTAL].isna().any():                     # recompute if a total is blank
        df[TOTAL] = df[BUCKETS].sum(axis=1)
    liquid_cols = [c for c in df.columns if c not in _NON_ACCOUNT and "__" not in c]
    return NetWorth(df=df, liquid_cols=liquid_cols, params=params, path=path,
                    sheet_total=float(df.iloc[-1][TOTAL]))


# ------------------------------------------------------------------- live market

_cache: dict = {"at": None, "key": None, "market": None}


def _unit_factor(xl_nvda: float | None, live_nvda: float | None) -> float:
    """How many live (post-split) dollars make one of the sheet's price units."""
    forced = str(config.NETWORTH_NVDA_UNIT_FACTOR).strip().lower()
    if forced and forced != "auto":
        try:
            return float(forced)
        except ValueError:
            pass
    if not xl_nvda or not live_nvda:
        return 1.0
    ratio = xl_nvda / live_nvda
    best = min(_UNIT_CANDIDATES, key=lambda c: abs(ratio / c - 1))
    return float(best) if abs(ratio / best - 1) <= 0.35 else 1.0


def get_market(xl_nvda: float | None, xl_rate: float | None, ttl_min: int | None = None,
               force: bool = False) -> Market:
    """Live NVDA + USD/ILS + NVDA price history (cached ``ttl_min``; ``force`` re-fetches
    now — that is the tab's Refresh button); on failure a ``live=False`` marker."""
    ttl = config.NETWORTH_QUOTE_TTL_MIN if ttl_min is None else ttl_min
    now = datetime.now()
    key = (xl_nvda, xl_rate)
    cached = _cache["market"]
    if not force and cached and _cache["key"] == key and (now - _cache["at"]).total_seconds() < ttl * 60:
        return cached
    try:
        q, failed = quotes.fetch_quotes([NVDA_SYMBOL, quotes.FX_SYMBOL])
    except Exception as exc:  # noqa: BLE001
        q, failed = {}, [f"{NVDA_SYMBOL}/{quotes.FX_SYMBOL}: {exc}"]
    nvda = (q.get(NVDA_SYMBOL) or {}).get("price")
    rate = (q.get(quotes.FX_SYMBOL) or {}).get("price")
    if not (nvda and rate):
        # Not cached, so the next open retries straight away.
        return Market(live=False, note=f"live quotes unavailable ({', '.join(failed) or 'no data'})")
    market = Market(nvda=float(nvda), rate=float(rate),
                    nvda_day_pct=(q.get(NVDA_SYMBOL) or {}).get("day_pct"),
                    unit_factor=_unit_factor(xl_nvda, float(nvda)), fetched_at=now, live=True,
                    nvda_history=quotes.fetch_history(NVDA_SYMBOL, range_=config.NETWORTH_NVDA_HISTORY_RANGE))
    _cache.update(at=now, key=key, market=market)
    return market


def describe_market(nw: NetWorth) -> str:
    """One line saying what the stock buckets are priced at (and vs the sheet)."""
    m = nw.market
    if m is None:
        return ""
    xl_n, xl_r = nw.params.get(NVDA_PARAM), nw.params.get(RATE_PARAM)
    sheet_vals = (f"${xl_n:,.0f} / ₪{xl_r:.3f} per $" if xl_n and xl_r else "its own values")
    if not m.live:
        return f"⚠️ {m.note} — stock valued at the sheet's {sheet_vals}"
    day = f" ({m.nvda_day_pct:+.1f}% today)" if m.nvda_day_pct is not None else ""
    units = (f"  ·  sheet tracks ×{m.unit_factor:g} pre-split units" if m.unit_factor != 1 else "")
    live_total = float(nw.df.iloc[-1][TOTAL])
    delta = ""
    if nw.sheet_total:
        delta = (f"  →  total ₪{live_total:,.0f} vs the sheet's ₪{nw.sheet_total:,.0f} "
                 f"({(live_total / nw.sheet_total - 1) * 100:+.1f}%)")
    return (f"📈 NVDA ${m.nvda:,.2f}{day}  ·  💱 ₪{m.rate:.3f} per $  ·  live via Yahoo at "
            f"{m.fetched_at:%H:%M}{units}  ·  sheet had {sheet_vals}{delta}")
