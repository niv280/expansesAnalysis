"""Financial dashboard package.

Public entry point: :func:`create_app` builds the configured Dash app.
"""
from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import Dash

from .callbacks import register_callbacks
from .layout import build_layout
from .state import AppState

__all__ = ["create_app", "make_dash"]


def make_dash() -> Dash:
    """The bare Dash app (stylesheets, scripts, title) without data, layout or callbacks.

    Split out so the web build can list the page's resources without any data.
    """
    dbc_css = "https://cdn.jsdelivr.net/gh/AnnMarieW/dash-bootstrap-templates/dbc.min.css"
    return Dash(
        __name__,
        external_stylesheets=[dbc.themes.SLATE, dbc.icons.FONT_AWESOME, dbc_css],
        external_scripts=[
            "https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js",
            "https://cdn.jsdelivr.net/npm/chartjs-plugin-datalabels@2.2.0",  # on-slice labels
        ],
        title="Financial Dashboard",
    )


def create_app() -> Dash:
    """Build the Dash app: load data, render layout, wire callbacks."""
    app = make_dash()
    state = AppState()
    app.layout = build_layout(state.portfolio)
    register_callbacks(app, state)
    app.finance_state = state          # for the automatic-Fetch thread started by app.py
    return app
