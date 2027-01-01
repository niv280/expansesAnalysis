"""Dash layout: KPI cards, controls, chart slots, summary table and modals.

Kept as declarative builders so ``callbacks.py`` and ``app.py`` stay small.
"""
from __future__ import annotations

from datetime import datetime

import dash_bootstrap_components as dbc
import dash_daq as daq
import dash_loading_spinners as dls
from dash import dash_table, dcc, get_asset_url, html

from . import config
from .filters import default_year
from . import theme as theme_mod

_BTN = {
    "borderRadius": "8px", "fontWeight": "600", "fontSize": "13px",
    "padding": "8px 14px", "border": "none", "whiteSpace": "nowrap",
    "boxShadow": "0 2px 6px rgba(0,0,0,0.25)", "letterSpacing": "0.3px",
}


def _stat_card(value, label, color, theme: dict, sub=None, col_props=None) -> dbc.Col:
    """One KPI stat tile: muted label, coloured figure, optional sub-line.

    ``col_props`` overrides the column sizing; pass ``{}`` to let a parent
    ``row-cols-*`` class size the tiles instead (needed once a row holds more
    tiles than fit on one line, or the overflow stretches to full width).
    """
    sub_text = theme["sub_text"]
    return dbc.Col(
        html.Div([
            html.Div(label.upper(), style={
                "fontSize": "10px", "fontWeight": "700", "letterSpacing": "0.6px",
                "color": sub_text, "marginBottom": "7px"}),
            html.Div(value, className="kpi-value", **{"data-kpi": label}, style={
                "fontSize": "22px", "fontWeight": "700", "color": color, "lineHeight": "1.1",
                "fontVariantNumeric": "tabular-nums"}),
            html.Div(sub or "", style={"fontSize": "10px", "color": sub_text,
                                       "marginTop": "3px", "minHeight": "13px"}),
        ], className="kpi-tile", style={
            "backgroundColor": theme["card_bg"], "padding": "15px 17px", "borderRadius": "14px",
            "borderLeft": f"1px solid {theme['border']}", "borderRight": f"1px solid {theme['border']}",
            "borderBottom": f"1px solid {theme['border']}", "borderTop": f"3px solid {color}",
            "boxShadow": theme["shadow"], "height": "100%"}),
        **({"xs": 6, "sm": 4, "lg": True} if col_props is None else col_props))


def kpi_cards(metrics: dict, theme: dict) -> dbc.Row:
    """Colour-coded KPI stat tiles."""
    def card(value, label, color, sub=None):
        return _stat_card(value, label, color, theme, sub)

    savings_color = theme_mod.GOOD if metrics["net_savings"] > 0 else theme_mod.BAD
    rate = metrics["savings_rate"]
    rate_color = theme_mod.GOOD if rate > 15 else (theme_mod.OK if rate > 0 else theme_mod.BAD)

    return dbc.Row([
        card(f"₪{metrics['total_income']:,.0f}", "Total Income", theme_mod.INCOME),
        card(f"₪{metrics['total_expenses']:,.0f}", "Total Expenses", theme_mod.EXPENSE),
        card(f"₪{metrics['net_savings']:,.0f}", "Net Savings", savings_color),
        card(f"{metrics['savings_rate']:.1f}%", "Savings Rate", rate_color),
        card(f"₪{metrics['avg_expense_per_month']:,.0f}", "Avg Monthly", theme_mod.WARNING, "excl. vacation"),
        card(f"₪{metrics['vacation_expenses']:,.0f}", "Vacation", theme_mod.VACATION),
        card(f"{metrics['num_transactions']}", "Transactions", theme_mod.NEUTRAL),
    ], style={"marginBottom": "22px", "marginTop": "18px"}, className="g-3")


# --- Modals ---------------------------------------------------------------
def _update_category_modal() -> dbc.Modal:
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Update Category")),
        dbc.ModalBody([html.Div([
            html.H5("Assign/Update Category", style={"marginBottom": "15px"}),
            dbc.Label("Description:", id="body", style={"fontWeight": "bold", "marginBottom": "10px"}),
            html.Hr(),
            dbc.Label("Select existing category or create new:", style={"marginTop": "10px"}),
            dcc.Dropdown(id="category_dropdown", options=[], placeholder="Select a category...",
                         searchable=True, clearable=True, style={"marginBottom": "15px"}),
            dbc.Label("Or enter new category name:"),
            dbc.Input(id="category_input", value="", placeholder="Type new category name...",
                      style={"marginBottom": "20px"}),
            dbc.Button([html.I(className="fa fa-check me-2"), "Assign Category"], id="add_category",
                       color="primary",
                       style={"width": "100%", "borderRadius": "8px", "fontWeight": "600", "padding": "10px"}),
        ])]),
    ], id="update_category", is_open=False)


def _add_data_modal() -> dbc.Modal:
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Add data")),
        dbc.ModalBody([
            dbc.Label("Description", id="add_data_description_label"),
            dbc.Input(id="add_data_description"),
            dbc.Label("Date", id="add_data_date_label"),
            dbc.Input(id="add_data_date", placeholder="YYYY-MM-DD"),
            dbc.Label("Amount", id="add_data_amount_label"),
            dbc.Input(id="add_data_amount", type="number"),
            dbc.Button([html.I(className="fa fa-plus me-2"), "Add Transaction"], id="apply_add_data",
                       color="success",
                       style={"width": "100%", "marginTop": "15px", "borderRadius": "8px",
                              "fontWeight": "600", "padding": "10px"}),
        ]),
    ], id="add_data", is_open=False)


def _ignore_data_modal() -> dbc.Modal:
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Ignore Data")),
        dbc.ModalBody([
            dbc.Label("Category/Description to Ignore:", id="ignore_data_body"),
            dbc.Input(id="ignore_data_input", placeholder="Enter category or description name..."),
            html.Div(style={"marginTop": "10px"}),
            dbc.Label("Ignore Type:"),
            dcc.Dropdown(id="ignore_type", clearable=False, value="category", searchable=False,
                         options=[{"label": "🏷️ Category (all matching transactions)", "value": "category"}],
                         placeholder="Choose type..."),
            html.Div(style={"marginTop": "15px"}),
            dbc.Button([html.I(className="fa fa-ban me-2"), "Add to Ignore List"], id="apply_ignore_data",
                       color="warning",
                       style={"width": "100%", "borderRadius": "8px", "fontWeight": "600", "padding": "10px"}),
        ]),
    ], id="ignore_data", is_open=False)


def _ignored_modal() -> dbc.Modal:
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("🚫 Ignored Transactions", style={"fontSize": "20px", "fontWeight": "bold"})),
        dbc.ModalBody([
            html.P(id="ignored_summary", style={"fontSize": "13px", "opacity": "0.7", "marginBottom": "12px"}),
            dash_table.DataTable(
                id="ignored_table",
                columns=[
                    {"name": "Date", "id": "date"},
                    {"name": "Description", "id": "description"},
                    {"name": "Amount (₪)", "id": "chargedAmount", "type": "numeric", "format": {"specifier": ",.2f"}},
                    {"name": "Reason", "id": "reason"},
                    {"name": "Comment", "id": "comment"},
                ],
                style_as_list_view=True, page_size=25, sort_action="native", filter_action="native",
                style_cell={"textAlign": "left", "padding": "10px", "fontSize": "13px"},
                style_header={"backgroundColor": "rgb(30, 30, 30)", "fontWeight": "bold", "fontSize": "14px", "textAlign": "center"},
                style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
                style_data_conditional=[
                    {"if": {"row_index": "odd"}, "backgroundColor": "rgb(60, 60, 60)"},
                    {"if": {"filter_query": '{reason} contains "Internal transfer"'}, "backgroundColor": "rgba(52,152,219,0.22)"},
                    {"if": {"column_id": "chargedAmount"}, "textAlign": "right", "fontVariantNumeric": "tabular-nums"},
                ],
            ),
        ]),
        dbc.ModalFooter([
            dbc.Button([html.I(className="fa fa-xmark me-2"), "Close"], id="close_ignored",
                       color="secondary", style={"borderRadius": "8px", "fontWeight": "600"}),
        ]),
    ], size="xl", id="ignored_modal", is_open=False)


def _fetch_summary_modal() -> dbc.Modal:
    """Pop-up shown when a Fetch ends; the body is filled by ``fetch_summary_content``."""
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Fetch summary", style={"fontSize": "20px", "fontWeight": "bold"})),
        dbc.ModalBody(id="fetch_summary_body"),
        dbc.ModalFooter([
            dbc.Button([html.I(className="fa fa-check me-2"), "OK"], id="close_fetch_summary", color="primary",
                       style={"borderRadius": "8px", "fontWeight": "600", "minWidth": "110px"}),
        ]),
    ], size="lg", id="fetch_summary_modal", is_open=False, centered=True, scrollable=True)


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def _duration(seconds: int) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m {secs:02d}s" if minutes else f"{secs}s"


def fetch_summary_content(summary: dict, auto_ignored: tuple[int, int] = (0, 0)) -> list:
    """Body of the post-Fetch pop-up: headline, totals, then one row per account.

    ``summary`` comes from ``scraper.summarize_fetch``; ``auto_ignored`` is the
    ``(entries, pairs)`` result of the internal-transfer detection that follows a Fetch.
    """
    totals, logins, fatal = summary["totals"], summary["logins"], summary.get("fatal")
    problems = totals["failed"] + totals["not_run"]

    if fatal and not totals["ok"]:
        color, icon, headline = "danger", "fa-circle-xmark", "The fetch did not run"
    elif problems:
        color, icon = "warning", "fa-triangle-exclamation"
        headline = f"Fetch finished with problems: {problems} of {_plural(totals['logins'], 'login')} did not complete"
    elif totals["new"]:
        color, icon = "success", "fa-circle-check"
        headline = f"Fetch complete: {_plural(totals['new'], 'new transaction')}"
    else:
        color, icon, headline = "success", "fa-circle-check", "Fetch complete: everything was already up to date"

    def tile(value, label, cls=""):
        return dbc.Col(html.Div([
            html.Div(str(value), className=f"fw-bold {cls}", style={"fontSize": "1.6rem", "lineHeight": "1.15"}),
            html.Div(label, style={"fontSize": "12px", "opacity": "0.7"}),
        ], className="border rounded text-center py-2 px-1 h-100"), xs=6, md=3)

    def account_cell(login, account=None, **style):
        emoji = "💳" if any(p in login["company"].lower() for p in config.CREDIT_CARD_PROVIDERS) else "🏦"
        bits = [html.Span(f"{emoji} {login['company']}", className="fw-semibold"),
                html.Span(f" · {login['user']}", style={"opacity": "0.65"})]
        if account:
            bits.append(html.Span(f" · {account}", className="fw-semibold"))
        return html.Td(bits, style={"whiteSpace": "nowrap", **style})

    def from_cell(login, **style):
        try:
            start = f"{datetime.strptime(login['start'][:10], '%Y-%m-%d'):%d %b %Y}"
        except ValueError:
            start = login["start"]
        cell = [start + (" (full history)" if login["kind"] == "new" else "")]
        if login.get("pending"):
            # The fetch reached back to stored pending rows to pick up their final versions.
            cell.append(note(f"to re-check {_plural(login['pending'], 'pending row')}"))
        return html.Td(cell, style={"whiteSpace": "nowrap", **style})

    def number_cell(value, highlight=False, **style):
        return html.Td(f"{value:,}" if value is not None else "—",
                       className="text-end" + (" fw-bold text-success" if highlight else ""),
                       style={"fontVariantNumeric": "tabular-nums", **style})

    def note(text):
        return html.Div(text, style={"fontSize": "12px", "opacity": "0.75", "marginTop": "3px"})

    rows = []
    for login in logins:
        retried = (note(f"Succeeded on attempt {login['attempts']}")
                   if login["status"] == "ok" and login["attempts"] > 1 else None)
        if login["status"] == "failed":
            reason = login["error"] or "Scraper error"
            if login["attempts"] > 1:
                reason += f" · tried {login['attempts']} times"
            # The technical message gets its own full-width line under the row, so a long
            # one cannot squeeze the other columns; the two lines read as one entry.
            joined = {"borderBottomWidth": "0"} if login["error_detail"] else {}
            rows.append(html.Tr([account_cell(login, **joined), from_cell(login, **joined),
                                 number_cell(None, **joined), number_cell(None, **joined),
                                 html.Td([dbc.Badge("Failed", color="danger"), note(reason)], style=joined)]))
            if login["error_detail"]:
                rows.append(html.Tr(html.Td(login["error_detail"], colSpan=5, style={
                    "fontSize": "12px", "opacity": "0.65", "paddingTop": "0", "wordBreak": "break-word"})))
        elif login["status"] == "not_run":
            rows.append(html.Tr([account_cell(login), from_cell(login), number_cell(None), number_cell(None),
                                 html.Td(dbc.Badge("Did not run", color="secondary"))]))
        elif not login["accounts"]:
            rows.append(html.Tr([account_cell(login), from_cell(login), number_cell(0), number_cell(0),
                                 html.Td([dbc.Badge("Nothing returned", color="secondary"), retried])]))
        else:
            for i, account in enumerate(login["accounts"]):
                cleared = account.get("pending_cleared", 0)
                if account["created"]:
                    badge = dbc.Badge("New account", color="primary")
                elif account["new"] or cleared:
                    badge = dbc.Badge("Updated", color="success")
                else:
                    badge = dbc.Badge("Up to date", color="secondary")
                settled = note(f"{_plural(cleared, 'pending row')} settled or dropped") if cleared else None
                rows.append(html.Tr([account_cell(login, account["account"]), from_cell(login),
                                     number_cell(account["found"]), number_cell(account["new"], bool(account["new"])),
                                     html.Td([badge, settled, retried if i == 0 else None])]))

    body = [dbc.Alert([html.I(className=f"fa {icon} me-2"), headline], color=color,
                      className="fw-semibold", style={"marginBottom": "14px"})]
    if fatal:
        body.append(html.Div(fatal, className="text-danger",
                             style={"fontSize": "13px", "marginBottom": "12px", "wordBreak": "break-word"}))
    if logins:
        body.append(dbc.Row([
            tile(f"{totals['new']:,}", "New transactions", "text-success" if totals["new"] else ""),
            tile(f"{totals['ok']}/{totals['logins']}", "Logins succeeded"),
            tile(problems, "Failed", "text-danger" if problems else ""),
            tile(auto_ignored[0], "Transfers auto-ignored"),
        ], className="g-2 mb-3"))
        body.append(dbc.Table([
            html.Thead(html.Tr([html.Th("Account"), html.Th("Fetched from"), html.Th("Found", className="text-end"),
                                html.Th("New", className="text-end"), html.Th("Status")])),
            html.Tbody(rows),
        ], size="sm", hover=True, responsive=True, className="align-middle mb-2"))

    foot = [f"Started {summary['started']} · took {_duration(summary['duration_s'])}"]
    if auto_ignored[0]:
        entries = "entry was" if auto_ignored[0] == 1 else "entries were"
        foot.append(f"{auto_ignored[0]:,} internal-transfer {entries} added to the ignore list automatically "
                    f"(from {_plural(auto_ignored[1], 'pair')}).")
    if problems and logins:
        foot.append("Accounts that failed keep the data they already had. Press Fetch again to retry them.")
    body.extend(html.Div(line, style={"fontSize": "12.5px", "opacity": "0.7", "marginTop": "4px"}) for line in foot)
    return body


def _show_category_modal() -> dbc.Modal:
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Category Details", style={"fontSize": "20px", "fontWeight": "bold"})),
        dbc.ModalBody([
            html.Div([
                html.H4(id="body_category_name", style={"fontSize": "16px", "marginBottom": "10px", "color": "#3498db"}),
                dbc.Row([
                    dbc.Col([html.Div([html.Strong("Total: ", style={"fontSize": "14px"}),
                                       html.Span(id="total_category", style={"fontSize": "14px", "color": "#27ae60", "fontWeight": "bold"})])], width=6),
                    dbc.Col([html.Div([html.Strong("Average: ", style={"fontSize": "14px"}),
                                       html.Span(id="average_category", style={"fontSize": "14px", "color": "#e67e22", "fontWeight": "bold"})])], width=6),
                ], style={"marginBottom": "15px"}),
            ]),
            dbc.Checkbox(id="select_all_rows", value=False, label="Select all rows",
                         style={"fontSize": "13px", "fontWeight": "600", "marginBottom": "6px"}),
            dash_table.DataTable(
                id="category_table",
                editable=True,
                dropdown={"category": {"options": []}},          # options populated on open
                columns=[
                    {"name": "Date", "id": "date", "editable": False},
                    {"name": "Description", "id": "description", "editable": False},
                    {"name": "Amount (₪)", "id": "chargedAmount", "type": "numeric", "format": {"specifier": ",.2f"}, "editable": False},
                    {"name": "▾ Category (pick to set)", "id": "category", "presentation": "dropdown", "editable": True},
                    {"name": "✎ Comment (click to edit)", "id": "comment", "editable": True},
                ],
                style_cell={"textAlign": "left", "padding": "10px", "fontSize": "13px"},
                style_header={"backgroundColor": "var(--ui-tbl-head)", "fontWeight": "bold", "fontSize": "14px", "textAlign": "center"},
                style_data={"backgroundColor": "var(--ui-tbl)", "color": "var(--ui-tbl-ink)"},
                style_data_conditional=[
                    {"if": {"row_index": "odd"}, "backgroundColor": "var(--ui-tbl-alt)"},
                    # editable columns: very subtle tint + a coloured left edge, text stays bright white
                    {"if": {"column_id": "category"}, "backgroundColor": "color-mix(in srgb, #9b59b6 12%, var(--ui-tbl))",
                     "borderLeft": "3px solid #b07cc6", "color": "var(--ui-tbl-ink)", "cursor": "pointer"},
                    {"if": {"column_id": "comment"}, "backgroundColor": "color-mix(in srgb, #3498db 12%, var(--ui-tbl))",
                     "borderLeft": "3px solid #5dade2", "color": "var(--ui-tbl-ink)", "cursor": "text"},
                    # hovered/clicked cell goes DARKER (not paler) so white text stays legible
                    {"if": {"state": "active"}, "backgroundColor": "var(--ui-tbl-active)", "color": "var(--ui-tbl-ink)", "border": "1px solid #5dade2"},
                    {"if": {"state": "selected"}, "backgroundColor": "var(--ui-tbl-active)", "color": "var(--ui-tbl-ink)", "border": "1px solid #5dade2"},
                ],
                css=[
                    # keep the per-cell dropdown menu visible, and force react-select fully
                    # dark in every state so a value never ends up white-on-pale (unreadable)
                    {"selector": ".Select-menu-outer", "rule": "display: block !important; background: var(--ui-tbl-menu) !important;"},
                    {"selector": ".Select-menu-outer .Select-option", "rule": "background: var(--ui-tbl-menu) !important; color: var(--ui-tbl-ink) !important;"},
                    {"selector": ".Select-menu-outer .Select-option.is-focused", "rule": "background: var(--ui-tbl-focus) !important;"},
                    {"selector": ".Select-control, .is-focused .Select-control, .is-open .Select-control, .is-focused:not(.is-open) .Select-control",
                     "rule": "background: var(--ui-tbl-select) !important; border-color: #b07cc6 !important; box-shadow: none !important;"},
                    {"selector": ".Select-value-label, .Select-placeholder, .Select-input > input", "rule": "color: var(--ui-tbl-ink) !important;"},
                    # hovered/clicked/focused/selected cell darkens (never pales) so white text stays legible
                    {"selector": ".dash-spreadsheet td.dash-cell:hover", "rule": "background-color: var(--ui-tbl-active) !important; color: var(--ui-tbl-ink) !important;"},
                    {"selector": ".dash-spreadsheet td.dash-cell.focused, .dash-spreadsheet td.dash-cell.cell--selected, .dash-spreadsheet td.dash-cell--active",
                     "rule": "background-color: var(--ui-tbl-active) !important; color: var(--ui-tbl-ink) !important;"},
                    {"selector": "td.dash-cell input.dash-cell-value", "rule": "color: var(--ui-tbl-ink) !important; background: transparent !important;"},
                ],
                sort_action="native", filter_action="native", page_action="none",
                style_table={"maxHeight": "55vh", "overflowY": "auto"},
                row_selectable="multi", selected_rows=[],
                # hover the Description cell -> small popup showing the source account/card
                tooltip_data=[], tooltip_delay=200, tooltip_duration=None,
            ),
            html.Hr(style={"margin": "16px 0 12px"}),
            html.Div([
                html.Strong("Set category for: ", style={"fontSize": "13px"}),
                dbc.RadioItems(
                    id="category_scope",
                    options=[
                        {"label": "all transactions with the same description", "value": "desc"},
                        {"label": "only this transaction", "value": "tx"},
                    ],
                    value="desc", inline=True,
                    inputStyle={"marginRight": "5px"}, labelStyle={"marginRight": "18px"},
                    style={"display": "inline-block", "marginLeft": "8px", "fontSize": "13px"},
                ),
            ], style={"marginBottom": "10px"}),
            dbc.Label("✎ Edit the Category or Comment right in the table above — changes save automatically. (Comments are always per-transaction.)",
                      style={"fontWeight": "600", "fontSize": "13px"}),
            dbc.Input(id="new_category_input", className="mb-1", style={"fontSize": "13px"},
                      placeholder="Need a category that isn't listed? Type it here, then pick it in the Category column."),
            html.Div(id="assign_feedback",
                     style={"fontSize": "12px", "color": "#27ae60", "marginTop": "4px", "minHeight": "16px"}),
            html.Div([dbc.Button([html.I(className="fa fa-ban me-2"), "Ignore Selected"],
                                 id="ignore_selected_transactions", color="warning", className="mt-2",
                                 style={"width": "100%", "borderRadius": "8px", "fontWeight": "600"})]),
        ]),
        dbc.ModalFooter([
            dbc.Button([html.I(className="fa fa-xmark me-2"), "Close"], id="close_category_details",
                       color="secondary", style={"borderRadius": "8px", "fontWeight": "600"}),
        ]),
    ], size="xl", id="show_category", is_open=False)


def _color_mode_switch() -> html.Div:
    return html.Div([
        html.Span("☀️", style={"fontSize": "16px", "marginRight": "6px", "opacity": "0.8"}),
        dbc.Switch(id="color-mode-switch", value=True, className="d-inline-block", persistence=True,
                   style={"transform": "scale(1.2)", "cursor": "pointer"}),
        html.Span("🌙", style={"fontSize": "16px", "marginLeft": "6px", "opacity": "0.8"}),
    ], style={
        "display": "flex", "alignItems": "center", "justifyContent": "center",
        "padding": "8px 16px", "marginLeft": "auto", "backgroundColor": "rgba(255,255,255,0.07)",
        "borderRadius": "20px", "border": "1px solid rgba(255,255,255,0.12)", "cursor": "pointer"})


_PANEL = {
    "borderRadius": "16px", "overflow": "hidden", "marginBottom": "18px",
}

# "TOTAL AVG / MONTH" overlay box for the Chart.js average-by-category charts.
_AVG_TOTAL_STYLE = {
    "position": "absolute", "top": "18px", "right": "26px", "zIndex": 5,
    "borderRadius": "8px", "padding": "6px 12px", "textAlign": "right", "lineHeight": "1.3",
    "pointerEvents": "none",
}


def _graph_panel(graph_id: str, height: str, panel_id: str | None = None):
    """A chart wrapped in a rounded, subtly-bordered surface panel."""
    kwargs = {"id": panel_id} if panel_id else {}
    return html.Div(
        dls.Hash(
            dcc.Graph(id=graph_id, style={"height": height},
                      config={"displayModeBar": False, "responsive": True}),
            speed_multiplier=2, color="#3987e5"),
        className="ui-panel", style=_PANEL, **kwargs)


def panel_style(visible: bool) -> dict:
    """Panel styling, optionally collapsed — for slots with nothing to show yet."""
    return dict(_PANEL) if visible else {**_PANEL, "display": "none"}


def _data_status_content() -> html.Div:
    """The 'Data Status' tab: per-account freshness table (populated by callback)."""
    cols = [
        {"name": "Account", "id": "Account"},
        {"name": "Type", "id": "Type"},
        {"name": "Transactions", "id": "Transactions", "type": "numeric"},
        {"name": "Last txn", "id": "Last txn"},
        {"name": "Last scraped", "id": "Last scraped"},
        {"name": "Last scrape result", "id": "Last result"},
        {"name": "Days since txn", "id": "Days since txn", "type": "numeric"},
        {"name": "Status", "id": "Status"},
        {"name": "Data gaps", "id": "Data gaps"},
    ]
    return html.Div([
        html.H5("🗂 Data Status", style={"fontWeight": "700", "marginBottom": "4px"}),
        html.P([
            "Each account's ", html.B("last transaction"), " next to its ", html.B("last scrape"),
            " (from the scraper's audit comments), so you can tell them apart — ",
            html.B("✅ Active"), " · ",
            html.B("💤 Inactive (obsolete?)"),
            " = still scrapes fine but has no recent transactions (an old card that's on the site but unused) · ",
            html.B("⚠️ Not fetched lately"), " = re-fetch to update. Sorted stalest-first. ",
            html.B("Data gaps"), " flags internal months with far fewer transactions than usual — likely scraping holes (banks only see ~12 months back, so older gaps can't always be re-fetched).",
        ], style={"opacity": "0.65", "fontSize": "0.88rem", "marginBottom": "14px", "lineHeight": "1.55"}),
        dash_table.DataTable(
            id="data_status_table", columns=cols, style_as_list_view=True,
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left", "padding": "11px 14px", "border": "none",
                        "fontFamily": 'system-ui, -apple-system, "Segoe UI", sans-serif'},
            style_header={"fontWeight": "700", "fontSize": "12px", "textTransform": "uppercase",
                          "letterSpacing": "0.4px", "border": "none",
                          "borderBottom": "2px solid rgba(128,128,128,0.3)"},
            style_data={"fontSize": "13px", "borderBottom": "1px solid rgba(128,128,128,0.15)"},
            style_data_conditional=[
                {"if": {"filter_query": '{Status} contains "Inactive"'}, "backgroundColor": "rgba(128,128,128,0.20)"},
                {"if": {"filter_query": '{Status} contains "Not fetched"'}, "backgroundColor": "rgba(230,165,60,0.16)"},
                {"if": {"filter_query": '{Status} contains "Quiet"'}, "backgroundColor": "rgba(230,165,60,0.08)"},
                {"if": {"filter_query": '{Status} contains "No data"'}, "backgroundColor": "rgba(231,76,60,0.14)"},
                {"if": {"column_id": ["Transactions", "Days since txn"]}, "textAlign": "right",
                 "fontVariantNumeric": "tabular-nums"},
                {"if": {"filter_query": '{Data gaps} contains "⚠️"', "column_id": "Data gaps"},
                 "backgroundColor": "rgba(230,165,60,0.20)", "fontWeight": "600"},
            ],
            sort_action="native",
        ),
    ], className="dbc ui-panel", style={**_PANEL, "padding": "18px 20px", "overflow": "visible", "marginTop": "18px"})


_LEVEL_COLORS = {
    "fresh": theme_mod.GOOD,
    "aging": theme_mod.WARNING,
    "stale": theme_mod.BAD,
    "missing": theme_mod.BAD,
    "none": theme_mod.NEUTRAL,
}


def _relative_time(iso_stamp: str | None) -> str:
    """``2026-07-27T12:40:00+00:00`` -> ``4 min ago``."""
    if not iso_stamp:
        return "never"
    try:
        stamp = datetime.fromisoformat(iso_stamp)
    except ValueError:
        return "unknown"
    now = datetime.now(stamp.tzinfo) if stamp.tzinfo else datetime.now()
    seconds = max((now - stamp).total_seconds(), 0)
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


def _status_pill(level: str, label: str, value: str, theme: dict) -> html.Div:
    color = _LEVEL_COLORS.get(level, theme_mod.NEUTRAL)
    return html.Div([
        html.Span(style={"width": "8px", "height": "8px", "borderRadius": "50%",
                         "backgroundColor": color, "display": "inline-block",
                         "marginRight": "8px", "flexShrink": "0"}),
        html.Span(label, style={"color": theme["sub_text"], "fontWeight": "700",
                                "fontSize": "10px", "letterSpacing": "0.5px",
                                "textTransform": "uppercase", "marginRight": "7px"}),
        html.Span(value, style={"fontSize": "12px", "fontWeight": "600"}),
    ], style={"display": "flex", "alignItems": "center", "padding": "7px 13px",
              "borderRadius": "20px", "backgroundColor": "rgba(128,128,128,0.10)",
              "border": f"1px solid {theme['grid']}"})


def flows_total_strip(totals: dict, theme: dict) -> html.Div:
    """In / out / net totals shown above the deposits-and-withdrawals table."""
    def item(label, value, color):
        return html.Div([
            html.Div(label.upper(), style={
                "fontSize": "9.5px", "fontWeight": "700", "letterSpacing": "0.5px",
                "color": theme["sub_text"], "marginBottom": "3px"}),
            html.Div(f"₪{value:,.0f}" if isinstance(value, (int, float)) else value,
                     style={"fontSize": "16px", "fontWeight": "700", "color": color,
                            "fontVariantNumeric": "tabular-nums"}),
        ], style={"padding": "9px 16px", "borderRadius": "10px",
                  "backgroundColor": "rgba(128,128,128,0.08)",
                  "border": f"1px solid {theme['grid']}", "minWidth": "120px"})

    net = totals.get("net", 0)
    return html.Div([
        item("Deposited in", totals.get("deposits", 0), theme_mod.GOOD),
        item("Withdrawn out", totals.get("withdrawals", 0), theme_mod.BAD),
        item("Net deposits", net, theme_mod.GOOD if net >= 0 else theme_mod.BAD),
        item("Movements", f"{totals.get('count', 0)}", theme["text"]),
    ], style={"display": "flex", "flexWrap": "wrap", "gap": "9px"})


def data_status_strip(snapshot: dict, journal: dict, metrics: dict,
                      quotes_at: str | None, theme: dict) -> html.Div:
    """At-a-glance freshness of each of the three data sources feeding this tab."""
    holdings_value = (snapshot["label"] if snapshot["level"] != "missing"
                      else "not imported")
    if journal["level"] == "missing":
        movements_value = "not imported"
    else:
        movements_value = f"to {journal['last']:%d %b %Y} · {journal['days']}d ago"

    if metrics.get("has_live"):
        live_level = "fresh"
        live_value = (f"{metrics['live_priced']} positions · "
                      f"{metrics['live_coverage_pct']:.0f}% of value · "
                      f"{_relative_time(quotes_at)}")
    else:
        live_level = "none"
        live_value = "not fetched"

    return html.Div([
        _status_pill(snapshot["level"], "Holdings", holdings_value, theme),
        _status_pill(journal["level"], "Movements", movements_value, theme),
        _status_pill(live_level, "Live prices", live_value, theme),
    ], style={"display": "flex", "flexWrap": "wrap", "gap": "9px", "marginTop": "16px"})


def investment_kpi_cards(metrics: dict, theme: dict) -> dbc.Row:
    """KPI tiles for the Investments tab."""
    def card(value, label, color, sub=None):
        # Sized by the row's row-cols-* classes, not per-column widths: there are
        # up to ten tiles here, and auto-width would stretch the overflow row.
        return _stat_card(value, label, color, theme, sub, col_props={})

    cards = []
    # Position metrics come only from a holdings snapshot. Without one, omit the
    # tiles entirely rather than showing zeros that read as a worthless portfolio.
    if metrics.get("has_holdings"):
        pl = metrics.get("unrealized_pl", 0)
        pl_color = theme_mod.GOOD if pl >= 0 else theme_mod.BAD
        pct = metrics.get("unrealized_pct", 0)
        cash = metrics.get("est_cash", 0)
        cards += [
            card(f"₪{metrics.get('account_value', 0):,.0f}", "Account Value", theme_mod.NEUTRAL,
                 f"incl. ₪{cash:,.0f} cash" if cash > 0 else "positions only"),
            card(f"₪{metrics.get('total_cost', 0):,.0f}", "Cost Basis", theme_mod.NEUTRAL,
                 f"{metrics.get('num_holdings', 0)} positions"),
            card(f"₪{pl:,.0f}", "Unrealised P/L", pl_color, "market value less cost"),
            card(f"{pct:+.1f}%", "Return on Cost", pl_color, "all-time, positions only"),
        ]
        if metrics.get("has_live"):
            drift = metrics.get("live_drift", 0)
            drift_color = theme_mod.GOOD if drift >= 0 else theme_mod.BAD
            cards.append(card(
                f"₪{metrics.get('live_account_value', 0):,.0f}", "Live Value", drift_color,
                f"{drift:+,.0f} vs snapshot · {metrics.get('live_coverage_pct', 0):.0f}% live"))
    if metrics.get("has_journal"):
        xirr_pct = metrics.get("xirr_pct")
        start = metrics.get("window_start")
        # Yield needs a current value to divide by, so it needs a holdings file too.
        yield_sub = (f"{metrics.get('dividend_yield_pct', 0):.2f}% yield, net of tax"
                     if metrics.get("has_holdings") else "net of tax")
        cards += [
            card(f"₪{metrics.get('dividends_ttm', 0):,.0f}", "Dividends (12m)", theme_mod.INCOME,
                 yield_sub),
        ]
        if metrics.get("expected_dividends_net"):
            cards.append(card(
                f"₪{metrics['expected_monthly_net']:,.0f}", "Expected / Month",
                theme_mod.INCOME,
                f"₪{metrics['expected_dividends_net']:,.0f}/yr forward, net"))
        cards += [
            card(f"₪{metrics.get('net_deposits', 0):,.0f}", "Net Deposits", theme_mod.NEUTRAL,
                 f"since {start:%b %Y}" if start is not None else ""),
            card(f"{xirr_pct:+.1f}%" if xirr_pct is not None else "—", "Annualised (XIRR)",
                 theme_mod.WARNING,
                 "estimated — see summary" if xirr_pct is not None else "needs a holdings export"),
            card(f"₪{metrics.get('fees_total', 0):,.0f}", "Fees & Commissions", theme_mod.EXPENSE,
                 "management, trading, custody"),
        ]
    return dbc.Row(cards, style={"marginBottom": "22px", "marginTop": "4px"},
                   className="g-3 row-cols-2 row-cols-md-3 row-cols-xl-5")


def networth_kpi_cards(metrics: dict, theme: dict) -> dbc.Row:
    """KPI tiles for the Net Value tab (from the Finance_summary.xlsx tracker)."""
    def card(value, label, color, sub=None):
        return _stat_card(value, label, color, theme, sub, col_props={})

    if not metrics:
        return dbc.Row([])
    m = metrics
    up_down = lambda v: theme_mod.GOOD if (v or 0) >= 0 else theme_mod.BAD  # noqa: E731
    cards = [card(f"₪{m['total']:,.0f}", "Total Net Value", theme_mod.NEUTRAL,
                  f"as of {m['as_of']:%d %b %Y}")]
    if m.get("delta_prev") is not None:
        pct = f"{m['delta_prev_pct']:+.1f}% · " if m.get("delta_prev_pct") is not None else ""
        cards.append(card(f"₪{m['delta_prev']:+,.0f}", "Since Last Snapshot", up_down(m["delta_prev"]),
                          f"{pct}vs {m['prev_date']:%b %Y}"))
    if m.get("delta_yoy") is not None:
        cards.append(card(f"{m['delta_yoy_pct']:+.1f}%", "1-Year Change", up_down(m["delta_yoy"]),
                          f"₪{m['delta_yoy']:+,.0f} vs {m['yago_date']:%b %Y}"))
    if m.get("growth_x"):
        gx = m["growth_x"]
        cagr = f" · {m['cagr_pct']:+.1f}%/yr" if m.get("cagr_pct") is not None else ""
        shown = f"{gx:.1f}×" if gx >= 2 else f"{(gx - 1) * 100:+.1f}%"   # a multiple only when it's a big one
        cards.append(card(shown, "Since Start", up_down(gx - 1),
                          f"from ₪{m['first_total']:,.0f} ({m['first_date']:%b %Y}){cagr}"))
    cards.append(card(f"{m['liquid_pct']:.0f}%", "Liquid Share", theme_mod.WARNING,
                      f"₪{m['liquid']:,.0f} liquid"))
    cards.append(card(f"{m['stock_pct']:.0f}%", "Stock Share", theme_mod.VACATION,
                      f"₪{m['stock']:,.0f} vested + unvested"))
    return dbc.Row(cards, style={"marginBottom": "22px", "marginTop": "4px"},
                   className="g-3 row-cols-2 row-cols-md-3 row-cols-xl-6")


def _upload_panel() -> html.Div:
    """Drag-and-drop zone for broker exports, plus the import log."""
    return html.Div([
        dcc.Upload(
            id="invest_upload", multiple=True,
            accept=".xlsx,.xls,.xlsm,.csv",
            children=html.Div([
                html.Div("📥", style={"fontSize": "30px", "lineHeight": "1"}),
                html.Div([
                    html.Span("Drag your broker export here", style={"fontWeight": "700"}),
                    html.Span(" or click to browse", style={"opacity": "0.65"}),
                ], style={"marginTop": "8px", "fontSize": "14px"}),
                html.Div("Accepts תנועות היסטוריות (movements) and נתוני חשבון / יתרות "
                         "מקוונות (holdings) — .xlsx or .csv. Movements accumulate across "
                         "uploads; each holdings snapshot is kept by its own date.",
                         style={"opacity": "0.55", "fontSize": "11.5px", "marginTop": "6px",
                                "maxWidth": "620px", "marginInline": "auto", "lineHeight": "1.5"}),
            ], style={"textAlign": "center"}),
            style={
                "borderWidth": "2px", "borderStyle": "dashed", "borderRadius": "16px",
                "borderColor": "rgba(128,128,128,0.45)", "padding": "26px 20px",
                "cursor": "pointer", "backgroundColor": "rgba(128,128,128,0.05)"},
            style_active={"borderColor": "#3987e5", "backgroundColor": "rgba(57,135,229,0.10)"},
        ),
        html.Div(id="invest_upload_status",
                 style={"fontSize": "12.5px", "marginTop": "10px", "minHeight": "20px"}),
        html.Div([
            dbc.Button([html.I(className="fa fa-satellite-dish me-2"), "Refresh live prices"],
                       id="invest_quotes", color="primary", outline=True, size="sm",
                       style={"borderRadius": "8px", "fontWeight": "600", "marginRight": "8px"}),
            dbc.Button([html.I(className="fa fa-trash me-2"), "Clear imported data"],
                       id="invest_clear", color="secondary", outline=True, size="sm",
                       style={"borderRadius": "8px", "fontWeight": "600"}),
            dcc.Loading(id="invest_quotes_loading", type="dot", color="#3987e5",
                        children=html.Div(id="invest_quotes_spinner"),
                        style={"display": "inline-block", "marginLeft": "10px"}),
        ], style={"marginTop": "8px", "display": "flex", "alignItems": "center"}),
    ], className="ui-panel", style={**_PANEL, "padding": "18px 20px", "overflow": "visible", "marginTop": "18px"})


_INVEST_TABLE_STYLE = dict(
    style_as_list_view=True,
    style_cell={"textAlign": "left", "padding": "10px 13px", "border": "none",
                "fontFamily": 'system-ui, -apple-system, "Segoe UI", sans-serif'},
    style_header={"fontWeight": "700", "fontSize": "12px", "textTransform": "uppercase",
                  "letterSpacing": "0.4px", "border": "none",
                  "borderBottom": "2px solid rgba(128,128,128,0.3)"},
    style_data={"fontSize": "13px", "borderBottom": "1px solid rgba(128,128,128,0.15)"},
)


def _holdings_table() -> html.Div:
    money = {"specifier": ",.0f"}
    percent = {"specifier": "+.2f"}
    cols = [
        {"name": "Security", "id": "Security"},
        {"name": "Class", "id": "Class"},
        {"name": "Ccy", "id": "Ccy"},
        {"name": "Qty", "id": "Qty", "type": "numeric", "format": {"specifier": ",.0f"}},
        {"name": "Price", "id": "Price", "type": "numeric", "format": {"specifier": ",.2f"}},
        {"name": "Cost", "id": "Cost", "type": "numeric", "format": {"specifier": ",.2f"}},
        {"name": "Value ₪", "id": "Value", "type": "numeric", "format": money},
        {"name": "P/L ₪", "id": "P/L", "type": "numeric", "format": money},
        {"name": "P/L %", "id": "P/L %", "type": "numeric", "format": percent},
        {"name": "Weight %", "id": "Weight %", "type": "numeric", "format": {"specifier": ".2f"}},
        {"name": "Day %", "id": "Day %", "type": "numeric", "format": percent},
        {"name": "vs 52w High %", "id": "vs 52w High %", "type": "numeric", "format": percent},
        {"name": "Div/yr ₪", "id": "Div/yr ₪", "type": "numeric", "format": money},
        {"name": "Div Yield %", "id": "Div Yield %", "type": "numeric",
         "format": {"specifier": ".2f"}},
    ]
    numeric_ids = ["Qty", "Price", "Cost", "Value", "P/L", "P/L %", "Weight %",
                   "Day %", "vs 52w High %", "Div/yr ₪", "Div Yield %"]
    return html.Div([
        html.H5("📁 Holdings", style={"fontWeight": "700", "marginBottom": "4px"}),
        html.P("Every position in the latest snapshot, largest first. Price and cost are "
               "quoted in the security's own currency (Tel Aviv listings in agorot); "
               "value and P/L are in shekels. The last two columns come from live market "
               "data — blank until you refresh, and for anything without a quote.",
               style={"opacity": "0.6", "fontSize": "0.9rem", "marginBottom": "14px"}),
        dash_table.DataTable(
            id="invest_holdings_table", columns=cols, sort_action="native",
            filter_action="native", page_size=25,
            style_data_conditional=[
                {"if": {"column_id": numeric_ids}, "textAlign": "right",
                 "fontVariantNumeric": "tabular-nums"},
                {"if": {"column_id": "P/L", "filter_query": "{P/L} > 0"}, "color": theme_mod.GOOD},
                {"if": {"column_id": "P/L", "filter_query": "{P/L} < 0"}, "color": theme_mod.BAD},
                {"if": {"column_id": "P/L %", "filter_query": "{P/L %} > 0"}, "color": theme_mod.GOOD},
                {"if": {"column_id": "P/L %", "filter_query": "{P/L %} < 0"}, "color": theme_mod.BAD},
                {"if": {"column_id": "Day %", "filter_query": "{Day %} > 0"}, "color": theme_mod.GOOD},
                {"if": {"column_id": "Day %", "filter_query": "{Day %} < 0"}, "color": theme_mod.BAD},
            ],
            **_INVEST_TABLE_STYLE),
    ], className="dbc ui-panel", style={**_PANEL, "padding": "18px 20px", "overflow": "visible"})


def _flows_table() -> html.Div:
    return html.Div([
        html.H5("🔁 Deposits & withdrawals", style={"fontWeight": "700", "marginBottom": "4px"}),
        html.P("Rows the importer read as money crossing the account boundary — the input "
               "to the XIRR figure. Check them if a return number looks off.",
               style={"opacity": "0.6", "fontSize": "0.9rem", "marginBottom": "12px"}),
        html.Div(id="invest_flows_total", style={"marginBottom": "14px"}),
        dash_table.DataTable(
            id="invest_flows_table", sort_action="native", page_size=12,
            columns=[
                {"name": "Date", "id": "Date"},
                {"name": "Action", "id": "Action"},
                {"name": "Description", "id": "Description"},
                {"name": "Amount ₪", "id": "Amount", "type": "numeric",
                 "format": {"specifier": ",.0f"}},
            ],
            style_data_conditional=[
                {"if": {"column_id": "Amount"}, "textAlign": "right",
                 "fontVariantNumeric": "tabular-nums"},
                {"if": {"column_id": "Amount", "filter_query": "{Amount} > 0"}, "color": theme_mod.GOOD},
                {"if": {"column_id": "Amount", "filter_query": "{Amount} < 0"}, "color": theme_mod.BAD},
            ],
            **_INVEST_TABLE_STYLE),
    ], className="dbc ui-panel", style={**_PANEL, "padding": "18px 20px", "overflow": "visible"})


def _investments_content() -> html.Div:
    """The 'Investments' tab: upload, KPIs, charts and tables."""
    return html.Div([
        html.Div(id="invest_refresh", style={"display": "none"}),
        _upload_panel(),
        html.Div(id="invest_status_strip"),
        html.Div(id="invest_hint"),
        html.Div(id="invest_kpi_cards"),
        dbc.Row([
            dbc.Col(_graph_panel("invest-allocation", "430px"), xs=12, lg=5),
            dbc.Col(_graph_panel("invest-holdings", "430px"), xs=12, lg=7),
        ], className="g-3"),
        _graph_panel("invest-return-waterfall", "440px"),
        _graph_panel("invest-return-pct", "520px"),
        _graph_panel("invest-gain-loss", "470px"),
        _graph_panel("invest-value-over-time", "380px", panel_id="invest-value-panel"),
        _graph_panel("invest-expected-dividends", "420px"),
        dbc.Row([
            dbc.Col(_graph_panel("invest-dividends-monthly", "400px"), xs=12, lg=7),
            dbc.Col(_graph_panel("invest-dividends-ticker", "400px"), xs=12, lg=5),
        ], className="g-3"),
        _graph_panel("invest-cash-flows", "400px"),
        _holdings_table(),
        html.Div([
            html.H5("📈 Investment Summary", style={"marginBottom": "14px", "fontWeight": "700"}),
            dash_table.DataTable(
                id="invest_summary_table",
                style_data_conditional=[{"if": {"column_id": "Value"}, "textAlign": "right",
                                         "fontVariantNumeric": "tabular-nums", "fontWeight": "600"}],
                **_INVEST_TABLE_STYLE),
            html.P("XIRR is the money-weighted annual return. Your movements export only "
                   "reaches back three years, so positions opened earlier have no purchase "
                   "rows — the opening balance is estimated from their cost basis, which "
                   "understates what they were worth then and so flatters the return. "
                   "Return on cost, by contrast, comes straight from the broker and is exact.",
                   style={"opacity": "0.55", "fontSize": "11.5px", "marginTop": "12px",
                          "marginBottom": "0", "lineHeight": "1.6"}),
        ], className="dbc ui-panel", style={**_PANEL, "padding": "18px 20px", "overflow": "visible"}),
        _flows_table(),
    ])


def _networth_content() -> html.Div:
    """The 'Net Value' tab: the hand-kept Finance_summary.xlsx tracker, visualised.

    Rendered by ``callbacks.render_networth`` when the tab is opened (the workbook
    is re-read each time so Excel edits show up without a restart)."""
    return html.Div([
        html.Div([
            html.Div(id="networth_status",
                     style={"fontSize": "0.85rem", "opacity": 0.75, "padding": "4px 6px 10px",
                            "flex": "1", "minWidth": "0"}),
            # Bypasses the quote cache: re-pulls the live NVDA price, ₪/$ rate and NVDA
            # history right now (the server otherwise re-uses quotes for a few minutes).
            dbc.Button([html.I(className="fa fa-rotate-right me-1"), " Refresh quotes"],
                       id="networth_refresh", n_clicks=0, size="sm", color="secondary",
                       title="Re-fetch the live NVDA price and ₪/$ rate now",
                       style={"borderRadius": "8px", "fontWeight": "600", "whiteSpace": "nowrap",
                              "marginTop": "2px"}),
        ], style={"display": "flex", "alignItems": "flex-start", "gap": "12px"}),
        html.Div(id="networth_kpi_cards"),
        _graph_panel("networth-composition", "480px"),
        _graph_panel("networth-nvda", "440px"),
        dbc.Row([
            dbc.Col(_graph_panel("networth-delta", "420px"), xs=12, lg=6),
            dbc.Col(_graph_panel("networth-liquid", "420px"), xs=12, lg=6),
        ], className="g-3"),
    ])


def build_layout(portfolio) -> dbc.Container:
    """Assemble the full page layout."""
    controls = dbc.Row([
        html.Div([
            html.P("Year:", style={"marginBottom": "5px", "fontWeight": "bold"}),
            dcc.Dropdown(id="year", clearable=False, value=default_year(portfolio), searchable=True),
        ], className="dbc", style={"flex": "0 0 auto", "width": "170px", "padding": "10px 14px", "textAlign": "center"}),
        html.Div([
            html.P("Month:", style={"marginBottom": "5px", "fontWeight": "bold"}),
            dcc.Dropdown(id="month", clearable=False, value="All", searchable=True, placeholder="Choose month..."),
        ], className="dbc", style={"flex": "0 0 auto", "width": "170px", "padding": "10px 14px", "textAlign": "center"}),
        html.Div([daq.BooleanSwitch(on=True, label="Categorize", id="catogarized_switch", color="#9b59b6")],
                 className="dbc", style={"flex": "0 0 auto", "width": "170px", "padding": "10px 14px", "textAlign": "center"}),
        html.Div([daq.BooleanSwitch(on=True, label="Ignore Filters", id="ignore_switch", color="#e74c3c")],
                 className="dbc", style={"flex": "0 0 auto", "width": "170px", "padding": "10px 14px", "textAlign": "center"}),
        html.Div([
            dbc.Button([html.I(className="fa fa-rotate-right me-1"), " Fetch"], id="fetch_data", n_clicks=0, color="primary", style=_BTN),
            dbc.Button([html.I(className="fa fa-plus me-1"), " Add"], id="add_data_button", n_clicks=0, color="success", style=_BTN),
            dbc.Button([html.I(className="fa fa-ban me-1"), " Ignore"], id="ignore_data_button", n_clicks=0, color="danger", style=_BTN),
            dbc.Button([html.I(className="fa fa-right-left me-1"), " Transfers"], id="find_transfers_button", n_clicks=0, color="info", style=_BTN),
            dbc.Button([html.I(className="fa fa-eye me-1"), " Ignored"], id="view_ignored_button", n_clicks=0, color="secondary", style=_BTN),
            dcc.Loading(id="loading", children=[html.Div([html.Div(id="loading-fetchData")])], type="dot", color="#3498db"),
            html.Span(id="transfer_feedback", style={"fontSize": "12px", "color": "#27ae60", "marginLeft": "6px", "minWidth": "0"}),
            html.Div(id="ignore_changed", style={"display": "none"}),
        ], className="dbc ui-actions", style={"flex": "1 1 0", "width": "auto", "minWidth": "320px", "padding": "10px 14px", "display": "flex", "alignItems": "center", "justifyContent": "flex-end", "gap": "8px", "flexWrap": "wrap"}),
    ], id="spending-controls", style={
        "padding": "6px 12px", "borderRadius": "14px",
        "marginBottom": "14px", "display": "flex", "alignItems": "center", "flexWrap": "wrap",
        "marginLeft": "0", "marginRight": "0"}, className="ui-controls")

    dashboard_content = [
        html.Div(id="kpi-cards"),
        _graph_panel("trend-chart", "380px"),
        html.Div([
            html.Div("Income vs Expenses Distribution",
                     style={"fontSize": "15px", "fontWeight": "700", "marginBottom": "12px"}),
            html.Div([
                html.Div([
                    html.Div("Income Sources", style={"fontSize": "12px", "opacity": 0.65,
                                                      "textAlign": "center", "marginBottom": "4px"}),
                    html.Div(html.Canvas(id="pie_income_canvas"),
                             style={"position": "relative", "height": "470px"}),
                ], style={"flex": "1", "minWidth": "0"}),
                html.Div([
                    html.Div("Expense Categories", style={"fontSize": "12px", "opacity": 0.65,
                                                          "textAlign": "center", "marginBottom": "4px"}),
                    html.Div(html.Canvas(id="pie_expense_canvas"),
                             style={"position": "relative", "height": "470px"}),
                ], style={"flex": "1", "minWidth": "0"}),
            ], style={"display": "flex", "gap": "24px"}),
        ], className="ui-panel", style={**_PANEL, "padding": "16px 20px"}),
        html.Div([
            html.Small("💡 Click the red ✕ under a category to remove it — the total re-adjusts.",
                       style={"opacity": "0.7", "fontSize": "0.82rem"}),
            dbc.Button([html.I(className="fa fa-rotate-left me-1"), " Reset"], id="avg_reset_button",
                       n_clicks=0, size="sm", color="secondary",
                       style={"borderRadius": "8px", "fontWeight": "600", "padding": "2px 12px"}),
        ], style={"display": "flex", "alignItems": "center", "justifyContent": "space-between",
                  "padding": "2px 6px", "marginTop": "6px"}),
        html.Div([
            html.Div(id="avg_spend_total", style=_AVG_TOTAL_STYLE),
            html.Div(html.Canvas(id="avg_spend_canvas"), style={"position": "relative", "height": "430px"}),
        ], className="ui-panel", style={**_PANEL, "position": "relative", "padding": "16px 20px"}),
        html.Div([
            html.Div(id="avg_income_total", style=_AVG_TOTAL_STYLE),
            html.Div(html.Canvas(id="avg_income_canvas"), style={"position": "relative", "height": "430px"}),
        ], className="ui-panel", style={**_PANEL, "position": "relative", "padding": "16px 20px"}),
        dbc.Row([
            dbc.Col(_graph_panel("monthly-comparison", "400px"), xs=12, lg=6),
            dbc.Col(_graph_panel("top-expenses", "400px"), xs=12, lg=6),
        ], className="g-3"),
        _graph_panel("category-breakdown", "470px"),
        _graph_panel("per-account-chart", "430px"),
        html.Div([
            html.H5("📊 Financial Summary", style={"marginBottom": "14px", "fontWeight": "700"}),
            dash_table.DataTable(
                id="summary_table",
                style_as_list_view=True,
                style_cell={"textAlign": "left", "padding": "11px 14px", "border": "none",
                            "fontFamily": 'system-ui, -apple-system, "Segoe UI", sans-serif'},
                style_header={"fontWeight": "700", "fontSize": "12px", "textTransform": "uppercase",
                              "letterSpacing": "0.4px", "border": "none", "borderBottom": "2px solid rgba(128,128,128,0.3)"},
                style_data={"fontSize": "13px", "borderBottom": "1px solid rgba(128,128,128,0.15)"},
                style_data_conditional=[{"if": {"column_id": "Value"}, "textAlign": "right",
                                         "fontVariantNumeric": "tabular-nums", "fontWeight": "600"}],
            ),
        ], className="dbc ui-panel", style={**_PANEL, "padding": "18px 20px", "overflow": "visible"}),
    ]

    root = [
        html.Div(id="blank_output"),
        html.Div(id="refresh", style={"display": "none"}),
        html.Div([
            html.Div([
                html.Div([
                    html.Img(src=get_asset_url("logo.svg"), alt="",
                             style={"height": "40px", "width": "40px", "marginRight": "12px"}),
                    html.Span("Finance Dashboard", className="ui-title", style={"fontWeight": "800", "fontSize": "1.7rem", "letterSpacing": "-0.5px"}),
                ], style={"display": "flex", "alignItems": "center"}),
                html.Div("Track your spending and your investments in one place",
                         style={"opacity": "0.55", "fontSize": "0.9rem", "marginTop": "2px"}),
            ]),
            _color_mode_switch(),
        ], className="ui-header", style={"marginTop": "4px", "marginBottom": "14px", "display": "flex",
                  "alignItems": "center", "justifyContent": "space-between"}),
        controls,
        html.Div(id="fetch_status_line", className="ui-fetch-status"),
        dcc.Interval(id="fetch_status_tick", interval=60_000),
        dcc.Store(id="fetch_status_seen"),
        dbc.Tabs([
            dbc.Tab(dashboard_content, label="📊 Dashboard", tab_id="tab-dashboard"),
            dbc.Tab(_investments_content(), label="📈 Investments", tab_id="tab-investments"),
            dbc.Tab(_networth_content(), label="💎 Net Value", tab_id="tab-networth"),
            dbc.Tab(_data_status_content(), label="🗂 Data Status", tab_id="tab-status"),
        ], id="main-tabs", active_tab="tab-dashboard", className="mt-2 mb-2"),
        html.Div([
            dbc.Row([_update_category_modal(), _show_category_modal(), _add_data_modal(), _ignore_data_modal(),
                     _ignored_modal(), _fetch_summary_modal()]),
            html.Div(id="current_description_store", style={"display": "none"}),
            html.Div(id="current_is_income_store", style={"display": "none"}),
            dcc.Store(id="pie_data"),
            dcc.Store(id="pie_click"),
            html.Div(id="pie_render_dummy", style={"display": "none"}),
            dcc.Store(id="avg_spend_data"),
            dcc.Store(id="avg_income_data"),
            html.Div(id="avg_render_dummy", style={"display": "none"}),
            dcc.Store(id="avg_excluded_spend", data=[]),
            dcc.Store(id="avg_excluded_income", data=[]),
        ], className="dbc"),
    ]
    return dbc.Container(id="main_layout", children=root, fluid=True, style={"padding": "20px"})
