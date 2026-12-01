"""Colour palette and per-mode theming.

Colours come from the data-viz skill's validated, colourblind-safe reference
palette (categorical worst-adjacent CVD ΔE 9.1 light / 8.4 dark). A single
source of truth so every chart, card and axis reads as one system in both modes.
"""
from __future__ import annotations

from typing import Any

# --- Categorical palette (fixed order; assign by entity, never by rank) -----
CATEGORICAL_LIGHT = ["#2a78d6", "#008300", "#e87ba4", "#eda100", "#1baf7a", "#eb6834", "#4a3aa7", "#e34948"]
CATEGORICAL_DARK = ["#3987e5", "#008300", "#d55181", "#c98500", "#199e70", "#d95926", "#9085e9", "#e66767"]
OTHER_COLOR = "#8a8a86"  # neutral grey for the rolled-up "Other" bucket

# --- Semantic (status) colours — validated, reserved --------------------------
INCOME = "#0ca30c"   # good
EXPENSE = "#d03b3b"  # critical
WARNING = "#fab219"
VACATION = "#4a3aa7"
NEUTRAL = "#8a8a86"
GOOD, OK, BAD = "#0ca30c", "#fab219", "#d03b3b"


def get_theme(dark_mode: bool) -> dict[str, Any]:
    """Return the full colour set for the requested mode."""
    if dark_mode:
        return {
            "dark": True,
            "bg": "#1a2332",              # chart surface
            "text": "#ffffff",            # primary ink
            "secondary": "#c3c2b7",
            "sub_text": "#9aa4b2",        # muted labels
            "grid": "rgba(255,255,255,0.07)",
            "baseline": "rgba(255,255,255,0.18)",
            "template": "plotly_dark",
            "card_bg": "#1a2332",
            "shadow": "0 4px 16px rgba(0,0,0,0.40)",
            "categorical": CATEGORICAL_DARK,
            "other": OTHER_COLOR,
            "uncategorized": "#e0a52e",   # amber: needs-attention bucket
            "seq": "#3987e5",             # single hue for magnitude charts
            "income": INCOME, "expense": EXPENSE, "savings": "#3987e5",
        }
    return {
        "dark": False,
        "bg": "#ffffff",
        "text": "#0b0b0b",
        "secondary": "#52514e",
        "sub_text": "#898781",
        "grid": "rgba(0,0,0,0.07)",
        "baseline": "rgba(0,0,0,0.18)",
        "template": "plotly_white",
        "card_bg": "#ffffff",
        "shadow": "0 2px 8px rgba(0,0,0,0.08)",
        "categorical": CATEGORICAL_LIGHT,
        "other": OTHER_COLOR,
        "uncategorized": "#cf8a1e",   # amber: needs-attention bucket
        "seq": "#2a78d6",
        "income": INCOME, "expense": EXPENSE, "savings": "#2a78d6",
    }
