"""Optional live market data for foreign holdings (Yahoo Finance).

The broker's holdings export carries a last price, but its daily-change column
reads 0.00 for every US-listed position — Tel Aviv publishes those only after
its own session. This module fills that gap, and adds a 52-week context the
export does not have at all.

Everything here is best-effort: no network, a blocked endpoint or an unmappable
security degrades to "no quote" and the rest of the tab is unaffected. Quotes are
only fetched when the user asks, and are cached to disk between runs.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pandas as pd
import requests

from . import config

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; finance-dashboard/1.0)"}
TIMEOUT = 8

# Foreign positions are held in dollars, so re-pricing them needs a live rate.
FX_SYMBOL = "USDILS=X"

# Holdings whose ticker cannot be recovered from a journal trade row (they were
# bought before the export window, so there is no purchase line to read it from).
NAME_TICKER_ALIASES: dict[str, str] = {
    "ADVENCED MICRO DEVICES": "AMD",
    "APPLE COMPUTER": "AAPL",
    "MICROSOFT CORP": "MSFT",
    "NIO INC": "NIO",
    "INVESCO SOLAR ETF": "TAN",
    "VANGUARD TOTAL INTL STOCK ET": "VXUS",
}

# Tel Aviv listings: Yahoo keys them by security number, not the Hebrew name.
TASE_SECURITY_ID = re.compile(r"^\d{6,7}$")


def resolve_tickers(holdings, journal) -> dict[str, str]:
    """Map each holding's security id to a Yahoo symbol where one is known.

    Foreign purchases in the journal name the security as ``VANGUARD TO(VTI``,
    which is the most reliable source; the alias table covers the rest.
    """
    mapping: dict[str, str] = {}
    if journal is not None and not journal.empty and "kind" in journal.columns:
        trades = journal[journal["kind"].eq("trade")]
        for row in trades.itertuples():
            ticker = str(getattr(row, "ticker", "") or "")
            if ticker:
                mapping.setdefault(str(row.security_id), ticker)

    if holdings is None or holdings.empty:
        return mapping

    for row in holdings.itertuples():
        security_id = str(row.security_id)
        if security_id in mapping:
            continue
        name = str(row.name).strip()
        for known_name, ticker in NAME_TICKER_ALIASES.items():
            if known_name.upper() in name.upper():
                mapping[security_id] = ticker
                break
        else:
            # Israeli funds and ETFs trade on Tel Aviv under their number.
            if TASE_SECURITY_ID.match(security_id) and row.currency == "ILS":
                mapping[security_id] = f"{security_id}.TA"
    return mapping


def _previous_close(result: dict) -> float | None:
    """Second-to-last close in the series.

    ``meta.chartPreviousClose`` is the close *before the requested range*, so on a
    one-year request it is the price a year ago — useless for a daily change. The
    series itself always has yesterday in it.
    """
    try:
        closes = result["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError):
        return None
    valid = [c for c in closes if isinstance(c, (int, float)) and c > 0]
    return valid[-2] if len(valid) >= 2 else None


def _dividend_events(result: dict) -> list[dict]:
    """Per-share dividends paid in the requested window, oldest first."""
    events = (result.get("events") or {}).get("dividends") or {}
    parsed = []
    for stamp, event in events.items():
        amount = event.get("amount")
        if not isinstance(amount, (int, float)) or amount <= 0:
            continue
        paid = datetime.fromtimestamp(int(stamp), tz=timezone.utc)
        parsed.append({"date": paid.strftime("%Y-%m-%d"), "month": paid.month,
                       "amount": float(amount)})
    return sorted(parsed, key=lambda e: e["date"])


def _fetch_one(symbol: str) -> dict | None:
    # One year of history in a single call: the meta gives price and 52-week
    # range, the series gives yesterday's close, and events give the dividends.
    response = requests.get(CHART_URL.format(symbol=symbol), headers=HEADERS,
                            params={"range": "1y", "interval": "1d", "events": "div"},
                            timeout=TIMEOUT)
    response.raise_for_status()
    result = response.json().get("chart", {}).get("result")
    if not result:
        return None
    result = result[0]
    meta = result.get("meta", {})
    price = meta.get("regularMarketPrice")
    previous = _previous_close(result)
    # Tel Aviv symbols often resolve to a stub that answers 200 with a price of
    # 0.0. Treat any non-positive price as "no quote" rather than showing a zero.
    if not isinstance(price, (int, float)) or price <= 0:
        return None
    dividends = _dividend_events(result)
    quote = {
        "symbol": meta.get("symbol", symbol),
        "name": meta.get("longName") or meta.get("shortName"),
        "price": price,
        "currency": meta.get("currency"),
        "day_pct": ((price / previous - 1) * 100) if previous else None,
        "week52_high": meta.get("fiftyTwoWeekHigh"),
        "week52_low": meta.get("fiftyTwoWeekLow"),
        "dividends": dividends,
        # Trailing 12 months per share — the basis for the forward estimate.
        "ttm_dividend": round(sum(e["amount"] for e in dividends), 6),
    }
    high = quote["week52_high"]
    quote["off_high_pct"] = ((price / high - 1) * 100) if high else None
    quote["dividend_yield_pct"] = (quote["ttm_dividend"] / price * 100) if price else None
    return quote


def fetch_quotes(symbols) -> tuple[dict[str, dict], list[str]]:
    """Fetch each symbol independently. Returns ``(quotes, failed_symbols)``."""
    quotes: dict[str, dict] = {}
    failed: list[str] = []
    for symbol in sorted(set(symbols)):
        try:
            quote = _fetch_one(symbol)
        except Exception:
            quote = None
        if quote:
            quotes[symbol] = quote
        else:
            failed.append(symbol)
    return quotes, failed


def fetch_history(symbol: str, range_: str = "5y", interval: str = "1d") -> pd.DataFrame | None:
    """Split-adjusted daily closes for ``symbol`` as a ``date``/``close`` frame, or ``None``.

    Used by the Net Value tab to re-price today's holdings along NVDA's history. The
    chart endpoint's ``close`` series is already split-adjusted, so it is on the same
    basis as the live post-split price."""
    try:
        response = requests.get(CHART_URL.format(symbol=symbol), headers=HEADERS,
                                params={"range": range_, "interval": interval}, timeout=TIMEOUT)
        response.raise_for_status()
        result = (response.json().get("chart", {}).get("result") or [None])[0]
        if not result:
            return None
        stamps = result.get("timestamp") or []
        closes = result["indicators"]["quote"][0]["close"]
    except Exception:  # noqa: BLE001 - any failure simply means "no history right now"
        return None
    rows = [(datetime.fromtimestamp(t, tz=timezone.utc).date(), float(c))
            for t, c in zip(stamps, closes) if isinstance(c, (int, float)) and c > 0]
    if not rows:
        return None
    frame = pd.DataFrame(rows, columns=["date", "close"])
    frame["date"] = pd.to_datetime(frame["date"])
    return frame.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)


def refresh(holdings, journal) -> dict:
    """Fetch and cache quotes for every resolvable holding.

    Returns ``{ok, fetched, failed, message, quotes}``.
    """
    mapping = resolve_tickers(holdings, journal)
    if not mapping:
        return {"ok": False, "fetched": 0, "failed": 0, "quotes": {},
                "message": "No holdings could be matched to a market symbol."}

    quotes, failed = fetch_quotes([*mapping.values(), FX_SYMBOL])
    failed = [symbol for symbol in failed if symbol != FX_SYMBOL]
    payload = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "quotes": quotes}
    try:
        config.INVEST_DIR.mkdir(parents=True, exist_ok=True)
        config.QUOTE_CACHE_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError as exc:  # pragma: no cover - defensive
        print(f"Warning: could not cache quotes: {exc}")

    if not quotes:
        return {"ok": False, "fetched": 0, "failed": len(failed), "quotes": {},
                "message": "No quotes came back — the market data endpoint looks "
                           "unreachable from this machine."}
    priced = len([s for s in quotes if s != FX_SYMBOL])
    message = f"Live prices updated for {priced} of {len(mapping)} holdings"
    if failed:
        message += f" · no quote for {', '.join(failed[:6])}"
        if len(failed) > 6:
            message += f" and {len(failed) - 6} more"
    return {"ok": True, "fetched": len(quotes), "failed": len(failed),
            "quotes": quotes, "message": message}


def load_cached() -> tuple[dict[str, dict], str | None]:
    """Cached quotes and when they were fetched, or ``({}, None)``."""
    if not config.QUOTE_CACHE_FILE.exists():
        return {}, None
    try:
        payload = json.loads(config.QUOTE_CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}, None
    return payload.get("quotes", {}), payload.get("fetched_at")


def by_security_id(holdings, journal) -> dict[str, dict]:
    """Cached quotes re-keyed from Yahoo symbol to broker security id."""
    quotes, _ = load_cached()
    if not quotes:
        return {}
    return {security_id: quotes[symbol]
            for security_id, symbol in resolve_tickers(holdings, journal).items()
            if symbol in quotes}


def cached_fx_rate() -> float | None:
    """Live USD/ILS rate from the last refresh, if we have one."""
    quotes, _ = load_cached()
    rate = quotes.get(FX_SYMBOL, {}).get("price")
    return rate if isinstance(rate, (int, float)) and rate > 0 else None
