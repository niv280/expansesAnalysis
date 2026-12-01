"""Mutable application state shared across callbacks.

Holds the loaded portfolio and the category/ignore store, and can reload both
after a scrape or a manual data change.
"""
from __future__ import annotations

from .categorize import Store
from .investments import InvestmentPortfolio, load_investments
from .loader import Portfolio, load_portfolio


class AppState:
    def __init__(self) -> None:
        self.store = Store()
        self.portfolio: Portfolio = load_portfolio()
        self.investments: InvestmentPortfolio = load_investments()
        try:  # net out internal bank↔bank transfers on startup (never block app boot)
            self.detect_transfers()
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[transfers] startup detection skipped: {exc}")

    def reload(self) -> None:
        self.store.load()
        self.portfolio = load_portfolio()

    def detect_transfers(self) -> tuple[int, int]:
        """Auto-detect bank↔bank internal transfers (both accounts scraped) and add
        both sides to the ignore list. Idempotent. Returns (entries_added, pairs_found).
        Runs on startup and after each fetch so newly-scraped transfers are netted out."""
        from .filters import add_internal_transfers_to_ignore
        return add_internal_transfers_to_ignore(self.portfolio, self.store)

    def reload_investments(self) -> None:
        """Re-read the uploaded broker exports after an import or a clear."""
        self.investments = load_investments()
