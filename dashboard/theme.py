"""Colour palette and per-mode theming.

Colours come from the data-viz skill's validated, colourblind-safe reference
palette (categorical worst-adjacent CVD ΔE 9.1 light / 8.4 dark; re-validated on
the navy dark surface #121c2f). A single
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
            "bg": "#121c2f",              # chart surface (= --ui-surface in ui.css)
            "text": "#eef2f8",            # primary ink
            "secondary": "#c2cbd9",
            "sub_text": "#93a1b8",        # muted labels
            "border": "rgba(140,165,210,0.16)",
            "grid": "rgba(255,255,255,0.07)",
            "baseline": "rgba(255,255,255,0.18)",
            "template": "plotly_dark",
            "card_bg": "#121c2f",
            "shadow": "0 6px 20px rgba(0,0,0,0.35)",
            "categorical": CATEGORICAL_DARK,
            "other": OTHER_COLOR,
            "uncategorized": "#e0a52e",   # amber: needs-attention bucket
            "seq": "#3987e5",             # single hue for magnitude charts
            "income": INCOME, "expense": EXPENSE, "savings": "#3987e5",
        }
    return {
        "dark": False,
        "bg": "#ffffff",
        "text": "#14213a",            # navy ink, from the logo
        "secondary": "#46536b",
        "sub_text": "#66728a",
        "border": "#d3dae6",
        "grid": "rgba(0,0,0,0.07)",
        "baseline": "rgba(0,0,0,0.18)",
        "template": "plotly_white",
        "card_bg": "#ffffff",
        "shadow": "0 1px 2px rgba(15,32,61,0.08), 0 8px 22px rgba(15,32,61,0.09)",
        "categorical": CATEGORICAL_LIGHT,
        "other": OTHER_COLOR,
        "uncategorized": "#cf8a1e",   # amber: needs-attention bucket
        "seq": "#2a78d6",
        "income": INCOME, "expense": EXPENSE, "savings": "#2a78d6",
    }
