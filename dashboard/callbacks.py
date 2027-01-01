"""All Dash callbacks, wired to the shared :class:`AppState`.

The duplicate-output topology (which callback owns each output vs. which use
``allow_duplicate=True``) mirrors the original app so Dash accepts it.
"""
from __future__ import annotations

import pandas as pd
from dash import Input, Output, State, callback_context, html, no_update

from . import alignment, autofetch, charts, config, invest_charts, investments, loader, networth, networth_charts, quotes
from .categorize import canonical, categorize, tx_key
from .filters import add_internal_transfers_to_ignore, apply_filters, default_year, ignored_transactions_rows
from .layout import (data_status_strip, fetch_summary_content, flows_total_strip, investment_kpi_cards,
                     networth_kpi_cards, kpi_cards, panel_style)
from .metrics import account_status_rows, calculate_metrics, summary_rows
from .scraper import failed_fetch_summary
from .state import AppState
from .theme import get_theme

# 11-element "do nothing" response for the click callback.
_CLICK_RESET = [False, False, False, {}, None, None, None, "", "", "", "", "", []]


def _account_label(name) -> str:
    """'Which account/card' label with a bank/card icon, for the description tooltip."""
    if not isinstance(name, str) or not name:
        return "—"
    icon = "💳" if any(p in name.lower() for p in config.CREDIT_CARD_PROVIDERS) else "🏦"
    return f"{icon} {name}"


def _details_return(label, df, emoji, store, is_income=False):
    """Build the 13-tuple that opens the category-details modal for ``df``.
    ``is_income`` flows to a hidden store so the Category dropdown offers the
    matching income/expense category set and saves edits into the right map.

    The editable ``comment`` column is seeded per transaction: a user override
    wins, else the scraper ``memo``, else a per-description comment."""
    df = df.sort_values("datetime", ascending=False).copy()
    df["date"] = df["datetime"].dt.strftime("%Y-%m-%d")
    for col in ("category", "comment", "memo"):
        if col not in df.columns:
            df[col] = ""
    df["memo"] = df["memo"].fillna("").astype(str)
    df["comment"] = df["comment"].fillna("").astype(str)
    comments = []
    for _, r in df.iterrows():
        override = store.tx_comments.get(tx_key(r["date"], r["chargedAmount"], r["description"]))
        if override is not None:
            comments.append(override)
        else:
            # A row counted in another month says so, next to whatever note it has.
            comments.append(" · ".join(t for t in (r["memo"] or r["comment"] or "", alignment.note(r)) if t))
    df["comment"] = comments
    table = df[["date", "description", "chargedAmount", "category", "comment"]].to_dict("records")
    # Per-row tooltip on the Description cell: which account/card the transaction is from.
    accounts = list(df["account"]) if "account" in df.columns else [""] * len(df)
    notes = [alignment.note(r) for _, r in df.iterrows()]
    tooltips = [{"description": {"value": f"**From:** {_account_label(a)}" + (f"  \n{n}" if n else ""),
                                 "type": "markdown"}}
                for a, n in zip(accounts, notes)]
    total = df["chargedAmount"].sum()
    months_n = max(alignment.month_dates(df).dt.to_period("M").nunique(), 1)
    avg = total / months_n
    return [
        False, label, True, table, None, None, None,
        f"{emoji} {label} ({len(df)} transactions)".strip(),
        f"₪{round(total, 2):,}", f"₪{round(avg, 2):,}", label,
        "income" if is_income else "", tooltips,
    ]


def _click_account(clickData, state, year, month, categorized, ignore):
    point = clickData["points"][0]
    if "hovertext" not in point:
        return _CLICK_RESET
    card_name = point["hovertext"]
    account = state.portfolio.accounts.get(card_name)
    if account is None:
        return _CLICK_RESET
    df = account.expenses.copy()
    if account.is_bank:
        df = loader._strip_double_counting(df, state.portfolio.credit_card_ids)
    df = apply_filters(df, year=year, month=month, categorized=categorized,
                       ignore=ignore, store=state.store)
    if df.empty:
        return _CLICK_RESET
    return _details_return(card_name, df, "💳", state.store)


def _top_categories(state, n=8):
    """Ordered top-N known categories by all-time (ignored) total — the ones the
    donut/breakdown draw as their own slices; everything else is "Other".
    Theme-independent, so it drives both the colours and the click drill-down."""
    known = {canonical(c) for c in state.store._cat_map(False).values()} | {"Vacation"}
    allexp = apply_filters(state.portfolio.summary.expenses, year="All", month="All",
                           categorized=True, ignore=True, store=state.store)
    totals = (allexp[allexp["label"].isin(known)]
              .groupby("label")["chargedAmount"].sum().sort_values(ascending=False))
    return list(totals.index)[:n]


def _category_color_map(state, theme):
    """Stable category->colour map (filter-independent) matching the donut/breakdown."""
    known = {canonical(c) for c in state.store._cat_map(False).values()} | {"Vacation"}
    palette = theme["categorical"]
    top = _top_categories(state, len(palette))
    return {cat: palette[i] for i, cat in enumerate(top)}, known


def _click_label(clickData, state, year, month, categorized, ignore, is_income_pie):
    point = clickData["points"][0]
    if "label" not in point:
        return _CLICK_RESET
    label = point["label"]
    source = state.portfolio.summary.income if is_income_pie else state.portfolio.summary.expenses
    # Same pipeline as the chart, so the modal's rows/counts match the slice
    # (and respect the ignore toggle).
    df = apply_filters(source.copy(), year=year, month=month, categorized=categorized,
                       ignore=ignore, store=state.store, is_income=is_income_pie)
    if df.empty:
        return _CLICK_RESET
    emoji = "💰" if is_income_pie else "📊"
    known = {canonical(c) for c in state.store._cat_map(is_income_pie).values()} | {"Vacation"}

    if label == "Uncategorized":
        # Everything with no category assigned yet — what the user wants to see/assign.
        sel = df[~df["label"].isin(known)]
    elif label == "Other":
        # Small *categorised* categories beyond the top slices (not uncategorised).
        if is_income_pie:
            top = set(df[df["label"].isin(known)].groupby("label")["chargedAmount"].sum().nlargest(6).index)
        else:
            top = set(_top_categories(state))
        sel = df[(~df["label"].isin(top)) & (df["label"].isin(known))]
    else:
        sel = df[df["label"] == label]

    if sel.empty:
        return _CLICK_RESET
    return _details_return(label, sel, emoji, state.store, is_income_pie)


def _resolves_to(state, row: dict, wanted: str, is_income: bool) -> bool:
    """Does this table row now end up in ``wanted`` once every category rule has run?

    ``wanted`` blank / "Uncategorized" means "no known category". Used after a
    description-level edit to notice rules that outrank the description map.
    """
    frame = state.portfolio.summary.income if is_income else state.portfolio.summary.expenses
    if frame.empty:
        return True
    match = frame[(frame["description"] == row["description"])
                  & (frame["datetime"].dt.strftime("%Y-%m-%d") == row["date"])
                  & ((frame["chargedAmount"] - float(row["chargedAmount"])).abs() < 0.005)]
    if match.empty:
        return True
    resolved = canonical(categorize(match, state.store, is_income=is_income)["category"].iloc[0])
    if not wanted or wanted == "Uncategorized":
        known = set(state.store.existing_categories(is_income)) | {canonical(config.FOREIGN_CATEGORY)}
        return resolved not in known
    return resolved == canonical(wanted)


def _per_account_totals(state, year, month, categorized, ignore) -> pd.DataFrame:
    rows = []
    for name, account in state.portfolio.accounts.items():
        df = account.expenses.copy()
        if account.is_bank:
            df = loader._strip_double_counting(df, state.portfolio.credit_card_ids)
        df = apply_filters(df, year=year, month=month, categorized=categorized,
                           ignore=ignore, store=state.store)
        total = df["chargedAmount"].sum()
        if total > 0:
            rows.append({"card_name": name, "total_expense": total})
    return pd.DataFrame(rows)


def register_callbacks(app, state: AppState) -> None:
    # --- theme toggle (client-side stylesheet swap) -----------------------
    app.clientside_callback(
        """
        function(themeToggle) {
            const dark = "https://cdn.jsdelivr.net/npm/bootswatch@5.3.3/dist/slate/bootstrap.min.css";
            const light = "https://cdn.jsdelivr.net/npm/bootswatch@5.3.3/dist/flatly/bootstrap.min.css";
            const stylesheet = document.querySelector('link[rel=stylesheet][href^="https://cdn.jsdelivr"]');
            stylesheet.href = themeToggle ? dark : light;
            document.documentElement.setAttribute('data-ui-mode', themeToggle ? 'dark' : 'light');
        }
        """,
        Output("blank_output", "children"),
        Input("color-mode-switch", "value"),
    )

    # --- last Fetch (manual or automatic) -----------------------------------
    @app.callback(
        Output("fetch_status_line", "children"),
        Output("fetch_status_line", "className"),
        Output("fetch_status_seen", "data"),
        Input("fetch_status_tick", "n_intervals"),
        Input("fetch_summary_modal", "is_open"),
        State("fetch_status_seen", "data"),
    )
    def show_fetch_status(_tick, _modal_open, seen):
        status = autofetch.load_status()
        text, attention = autofetch.status_line(status)
        stamp = status.get("last_attempt")
        triggered = callback_context.triggered[0]["prop_id"] if callback_context.triggered else ""
        if seen is None or "fetch_summary_modal" in triggered:
            seen = stamp or ""                  # what this page already shows
        elif stamp and stamp != seen and not config.WEB:
            text += " · new data since this page loaded: refresh to see it"
        return text, "ui-fetch-status" + (" is-attention" if attention else ""), seen

    # --- assign / update a category ---------------------------------------
    @app.callback(
        Output("update_category", "is_open", allow_duplicate=True),
        Output("category_dropdown", "value", allow_duplicate=True),
        Output("category_input", "value", allow_duplicate=True),
        Input("add_category", "n_clicks"),
        State("category_input", "value"),
        State("category_dropdown", "value"),
        State("body", "children"),
        prevent_initial_call=True,
    )
    def update_categories(n_clicks, input_value, dropdown_value, description):
        chosen = input_value if input_value and input_value.strip() else dropdown_value
        if chosen:
            state.store.set_category(description, chosen)
        return False, None, ""

    # --- add-data modal ---------------------------------------------------
    @app.callback(
        Output("add_data", "is_open", allow_duplicate=True),
        Input("add_data_button", "n_clicks"),
        prevent_initial_call=True,
    )
    def add_data_start(n_clicks):
        return True

    @app.callback(
        Output("add_data", "is_open", allow_duplicate=True),
        Input("apply_add_data", "n_clicks"),
        State("add_data_description", "value"),
        State("add_data_date", "value"),
        State("add_data_amount", "value"),
        prevent_initial_call=True,
    )
    def add_data(n_clicks, new_description, new_date, new_amount):
        new_row = {
            "identified": "NA", "date": str(new_date), "chargedAmount": str(new_amount),
            "originalCurrency": "ILS", "type": "NA", "description": str(new_description),
            "status": "completed",
        }
        new_df = pd.DataFrame([new_row])
        if config.ADDED_DATA_FILE.exists():
            existing = pd.read_csv(config.ADDED_DATA_FILE, comment="#")
            combined = pd.concat([existing, new_df], ignore_index=True)
            combined.to_csv(config.ADDED_DATA_FILE, index=False)
        else:
            new_df.to_csv(config.ADDED_DATA_FILE, index=False)
        state.reload()
        return False

    # --- month / year option lists ----------------------------------------
    @app.callback(
        Output("month", "options"),
        Output("year", "options"),
        Input("year", "value"),
        Input("month", "value"),
    )
    def get_date(year, month):
        return state.portfolio.months + ["All"], state.portfolio.years + ["All"]

    # --- main charts ------------------------------------------------------
    @app.callback(
        Output("kpi-cards", "children"),
        Output("trend-chart", "figure"),
        Output("category-breakdown", "figure"),
        Output("pie_data", "data"),
        Output("monthly-comparison", "figure"),
        Output("top-expenses", "figure"),
        Output("per-account-chart", "figure"),
        Output("summary_table", "data"),
        Input("month", "value"),
        Input("year", "value"),
        Input("catogarized_switch", "on"),
        Input("ignore_switch", "on"),
        Input("update_category", "is_open"),
        Input("show_category", "is_open"),
        Input("category-breakdown", "clickData"),
        Input("ignore_changed", "children"),
        Input("color-mode-switch", "value"),
    )
    def generate_charts(month, year, categorized, ignore, *_rest):
        dark_mode = _rest[-1]
        theme = get_theme(dark_mode)
        empty = charts.empty_figure(theme)

        expenses = apply_filters(state.portfolio.summary.expenses, year=year, month=month,
                                 categorized=categorized, ignore=ignore, store=state.store)
        if expenses.empty:
            return html.Div(), empty, empty, {}, empty, empty, empty, []

        income = apply_filters(state.portfolio.summary.income, year=year, month=month,
                               categorized=categorized, ignore=ignore, store=state.store, is_income=True)

        # Months in the current selection: divisor for the per-category average.
        # (7 months of 2026 -> ÷7 ; a full year -> ÷12 ; one selected month -> ÷1)
        months_count = 1 if month != "All" else (int(alignment.month_dates(expenses).dt.to_period("M").nunique()) or 1)

        metrics = calculate_metrics(expenses, income, month)
        color_map, known = _category_color_map(state, theme)
        breakdown = charts.category_breakdown(expenses, theme, color_map) if categorized else empty
        known_income = {canonical(c) for c in state.store._cat_map(True).values()}
        per_account = charts.per_account_bar(
            _per_account_totals(state, year, month, categorized, ignore), theme)

        return (
            kpi_cards(metrics, theme),
            charts.trend_chart(expenses, income, theme),
            breakdown,
            charts.pie_chart_data(expenses, income, theme, color_map, known, categorized,
                                  income_known=known_income),
            charts.monthly_comparison(expenses, income, theme),
            charts.top_expenses(expenses, theme),
            per_account,
            summary_rows(metrics),
        )

    # --- render the two Chart.js donuts client-side (native grow/sweep animation) ---
    app.clientside_callback(
        """
        function(pieData, darkMode, activeTab) {
            if (!window.Chart || !pieData) return window.dash_clientside.no_update;
            var border = darkMode ? '#1a2332' : '#ffffff';
            var legendColor = darkMode ? '#c3c2b7' : '#333333';
            function draw(canvasId, d, isIncome) {
                var el = document.getElementById(canvasId);
                if (!el) return;
                if (el.__chart) { el.__chart.destroy(); el.__chart = null; }
                if (!d || !d.labels || !d.labels.length) return;
                el.__chart = new Chart(el, {
                    type: 'doughnut',
                    data: { labels: d.labels,
                            datasets: [{ data: d.values, backgroundColor: d.colors,
                                         borderColor: border, borderWidth: 2, hoverOffset: 6 }] },
                    options: {
                        responsive: true, maintainAspectRatio: false, cutout: '50%',
                        layout: { padding: 10 },
                        animation: { animateRotate: true, animateScale: true, duration: 1100, easing: 'easeOutQuart' },
                        plugins: {
                            legend: { display: false },
                            datalabels: {
                                color: '#ffffff', textAlign: 'center', display: 'auto',
                                font: { size: 10, weight: '600' },
                                formatter: function(value, ctx) {
                                    var arr = ctx.dataset.data;
                                    var total = arr.reduce(function(a,b){ return a + (b || 0); }, 0);
                                    var pct = total ? (value / total * 100) : 0;
                                    if (pct < 5) return '';
                                    return [ctx.chart.data.labels[ctx.dataIndex], pct.toFixed(1) + '%'];
                                }
                            },
                            tooltip: { callbacks: { label: function(c){
                                return ' ' + c.label + ': \\u20aa' + Math.round(c.raw).toLocaleString(); } } }
                        },
                        onClick: function(evt, els) {
                            if (!els || !els.length) return;
                            var lbl = d.labels[els[0].index];
                            window.dash_clientside.set_props('pie_click', { data: { label: lbl, is_income: isIncome } });
                        }
                    },
                    plugins: window.ChartDataLabels ? [window.ChartDataLabels] : []
                });
            }
            draw('pie_income_canvas', pieData.income, true);
            draw('pie_expense_canvas', pieData.expense, false);
            return '';
        }
        """,
        Output("pie_render_dummy", "children"),
        Input("pie_data", "data"),
        Input("color-mode-switch", "value"),
        Input("main-tabs", "active_tab"),
    )

    # --- average-by-category bars (Chart.js): data + client-side render ----
    @app.callback(
        Output("avg_spend_data", "data"),
        Output("avg_income_data", "data"),
        Input("month", "value"),
        Input("year", "value"),
        Input("catogarized_switch", "on"),
        Input("ignore_switch", "on"),
        Input("ignore_changed", "children"),
        Input("avg_excluded_spend", "data"),
        Input("avg_excluded_income", "data"),
    )
    def update_avg_charts(month, year, categorized, ignore, _ig, excl_spend, excl_income):
        if not categorized:
            return {}, {}
        theme = get_theme(True)   # only the bar colours come from here; axes styled client-side
        expenses = apply_filters(state.portfolio.summary.expenses, year=year, month=month,
                                 categorized=True, ignore=ignore, store=state.store)
        income = apply_filters(state.portfolio.summary.income, year=year, month=month,
                               categorized=True, ignore=ignore, store=state.store, is_income=True)
        note = None
        if month != "All" or expenses.empty:
            months_count = 1
        else:
            # Drop the current, still-incomplete calendar month so these per-category
            # averages divide by full months only (e.g. 7 complete months, not 8 just
            # because August has a couple of days). Scoped to this section only.
            current = pd.Timestamp.now().to_period("M")
            had_current = bool((alignment.month_dates(expenses).dt.to_period("M") == current).any())
            expenses = expenses[alignment.month_dates(expenses).dt.to_period("M") != current]
            income = income[alignment.month_dates(income).dt.to_period("M") != current]
            months_count = int(alignment.month_dates(expenses).dt.to_period("M").nunique()) or 1
            note = f"÷ {months_count} full month" + ("s" if months_count != 1 else "")
            if had_current:
                note += f"   ·   {current.strftime('%b %Y')} excluded (partial)"
        known = {canonical(c) for c in state.store._cat_map(False).values()} | {"Vacation"}
        known_income = {canonical(c) for c in state.store._cat_map(True).values()}
        spend = charts.avg_chart_data(expenses, months_count, theme, known,
                                      exclude=excl_spend, months_note=note)
        inc = charts.avg_chart_data(income, months_count, theme, known_income, noun="Income",
                                    bar_color="#2e9e5b", split_uncategorized=True,
                                    exclude=excl_income, months_note=note)
        return spend, inc

    app.clientside_callback(
        """
        function(spend, income, darkMode, activeTab) {
            if (!window.Chart) return window.dash_clientside.no_update;
            var textColor = darkMode ? '#c3c2b7' : '#333333';
            var subColor = darkMode ? '#8b93a1' : '#6b7280';
            var gridColor = darkMode ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)';
            // Recreate (replay the grow) only on a tab switch or theme change; for data
            // changes (a ✕-removal, reset, filter) update the existing chart in place so
            // Chart.js animates the transition instead of the whole chart re-growing.
            var ctx0 = window.dash_clientside.callback_context;
            var trig = (ctx0 && ctx0.triggered && ctx0.triggered[0]) ? ctx0.triggered[0].prop_id : '';
            var recreate = !trig || trig.indexOf('active_tab') >= 0 || trig.indexOf('color-mode') >= 0;
            var xmarkPlugin = { id: 'xmarks', afterDatasetsDraw: function(chart) {
                var meta = chart.getDatasetMeta(0); var ctx = chart.ctx;
                ctx.save(); ctx.fillStyle = '#e74c3c'; ctx.font = '13px sans-serif';
                ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                for (var i=0;i<meta.data.length;i++){ ctx.fillText('\\u2715', meta.data[i].x, chart.height - 12); }
                ctx.restore();
            }};
            function setTotal(totalEl, d) {
                if (!totalEl) return;
                if (!d || !d.labels || !d.labels.length) { totalEl.innerHTML = ''; return; }
                var rem = (d.excluded && d.excluded.length) ? (' \\u00b7 ' + d.excluded.length + ' removed') : '';
                totalEl.innerHTML = "<span style='font-size:10px;color:" + textColor + "'>TOTAL AVG / MONTH" + rem +
                    "</span><br><b style='font-size:16px;color:" + (darkMode?'#fff':'#111') + "'>\\u20aa" +
                    Math.round(d.total).toLocaleString() + "</b>";
            }
            function draw(canvasId, totalId, d, store) {
                var el = document.getElementById(canvasId); if (!el) return;
                var totalEl = document.getElementById(totalId);
                if (!d || !d.labels || !d.labels.length) {
                    if (el.__chart) { el.__chart.destroy(); el.__chart = null; }
                    if (totalEl) totalEl.innerHTML = ''; return;
                }
                setTotal(totalEl, d);
                if (el.__chart && !recreate) {          // smooth in-place update (e.g. a ✕-removal)
                    var cc = el.__chart;
                    cc._avgData = d;
                    cc.data.labels = d.labels;
                    cc.data.datasets[0].data = d.values;
                    cc.data.datasets[0].backgroundColor = d.colors;
                    cc.options.plugins.title.text = d.title || '';
                    cc.options.plugins.subtitle.text = d.subtitle || '';
                    cc.options.animation = { duration: 600, easing: 'easeOutQuart' };
                    cc.update();
                    return;
                }
                if (el.__chart) { el.__chart.destroy(); }
                el.__chart = new Chart(el, {
                    type: 'bar',
                    data: { labels: d.labels, datasets: [{ data: d.values, backgroundColor: d.colors,
                            borderRadius: 4, maxBarThickness: 64 }] },
                    options: {
                        responsive: true, maintainAspectRatio: false,
                        layout: { padding: { top: 6, bottom: 22 } },
                        animation: { duration: 950, easing: 'easeOutQuart' },
                        scales: {
                            x: { grid: { display: false },
                                 ticks: { color: textColor, font: { size: 10 }, maxRotation: 42, minRotation: 42, autoSkip: false } },
                            y: { beginAtZero: true, grace: '12%', grid: { color: gridColor }, ticks: { color: textColor, font: { size: 10 } } }
                        },
                        plugins: {
                            title: { display: !!d.title, text: d.title || '', align: 'start', color: textColor,
                                     font: { size: 14, weight: '700' }, padding: { top: 2, bottom: 0 } },
                            subtitle: { display: !!d.subtitle, text: d.subtitle || '', align: 'start', color: subColor,
                                        font: { size: 11 }, padding: { top: 0, bottom: 12 } },
                            legend: { display: false },
                            datalabels: { anchor: 'end', align: 'end', color: textColor, font: { size: 10 },
                                          formatter: function(v){ return '\\u20aa' + Math.round(v).toLocaleString(); } },
                            tooltip: { callbacks: { label: function(c){ return ' \\u20aa' + Math.round(c.raw).toLocaleString() + ' / mo'; } } }
                        }
                    },
                    plugins: window.ChartDataLabels ? [window.ChartDataLabels, xmarkPlugin] : [xmarkPlugin]
                });
                el.__chart._avgData = d;
                el.onclick = function(ev) {          // native: Chart.js onClick only fires inside the plot area, the ✕ sits below it
                    var c = el.__chart; if (!c) return;
                    var dd = c._avgData || {};
                    var r = el.getBoundingClientRect();
                    var x = ev.clientX - r.left, y = ev.clientY - r.top;
                    if (y < c.height - 28) return;    // only the ✕ band, below the x-axis labels
                    var meta = c.getDatasetMeta(0); var best=-1, bd=1e9;
                    for (var i=0;i<meta.data.length;i++){ var ddx=Math.abs(meta.data[i].x - x); if(ddx<bd){bd=ddx;best=i;} }
                    if (best>=0 && bd < 42) {
                        var cat = (dd.labels||[])[best];
                        if (cat == null) return;
                        // animate the clicked bar shrinking away, then commit the removal
                        c.options.animation = { duration: 420, easing: 'easeInCubic' };
                        c.data.datasets[0].data[best] = 0;
                        c.update();
                        var cur = (dd.excluded||[]).slice();
                        if (cur.indexOf(cat) < 0) cur.push(cat);
                        setTimeout(function(){ window.dash_clientside.set_props(store, { data: cur }); }, 440);
                    }
                };
            }
            draw('avg_spend_canvas', 'avg_spend_total', spend, 'avg_excluded_spend');
            draw('avg_income_canvas', 'avg_income_total', income, 'avg_excluded_income');
            return '';
        }
        """,
        Output("avg_render_dummy", "children"),
        Input("avg_spend_data", "data"),
        Input("avg_income_data", "data"),
        Input("color-mode-switch", "value"),
        Input("main-tabs", "active_tab"),
    )

    @app.callback(
        Output("avg_excluded_spend", "data", allow_duplicate=True),
        Output("avg_excluded_income", "data", allow_duplicate=True),
        Input("avg_reset_button", "n_clicks"),
        prevent_initial_call=True,
    )
    def reset_avg_excluded(_n):
        return [], []

    # --- drill-down clicks ------------------------------------------------
    @app.callback(
        Output("update_category", "is_open"),
        Output("body", "children"),
        Output("show_category", "is_open"),
        Output("category_table", "data"),
        Output("category-breakdown", "clickData"),
        Output("pie_click", "data"),
        Output("per-account-chart", "clickData"),
        Output("body_category_name", "children"),
        Output("total_category", "children"),
        Output("average_category", "children"),
        Output("current_description_store", "children"),
        Output("current_is_income_store", "children"),
        Output("category_table", "tooltip_data"),
        Input("category-breakdown", "clickData"),
        Input("pie_click", "data"),
        Input("per-account-chart", "clickData"),
        State("catogarized_switch", "on"),
        State("month", "value"),
        State("year", "value"),
        State("ignore_switch", "on"),
        prevent_initial_call=True,
    )
    def click(breakdown_click, pie_click, card_click, categorized, month, year, ignore):
        ctx = callback_context
        if not ctx.triggered:
            return _CLICK_RESET
        triggered = ctx.triggered[0]["prop_id"].split(".")[0]

        # Chart.js donut click -> {label, is_income} set from JS via set_props
        if triggered == "pie_click":
            if not pie_click or "label" not in pie_click:
                return _CLICK_RESET
            fake = {"points": [{"label": pie_click["label"]}]}
            return _click_label(fake, state, year, month, categorized, ignore, bool(pie_click.get("is_income")))

        clickData = {"category-breakdown": breakdown_click, "per-account-chart": card_click}.get(triggered)
        if not (clickData and "points" in clickData):
            return _CLICK_RESET
        if triggered == "per-account-chart":
            return _click_account(clickData, state, year, month, categorized, ignore)
        return _click_label(clickData, state, year, month, categorized, ignore, False)

    @app.callback(
        Output("show_category", "is_open", allow_duplicate=True),
        Input("close_category_details", "n_clicks"),
        prevent_initial_call=True,
    )
    def close_category_modal(n_clicks):
        return False

    # --- category dropdown options for the editable table -----------------
    @app.callback(
        Output("category_table", "dropdown"),
        Input("show_category", "is_open"),
        Input("new_category_input", "value"),
        State("current_is_income_store", "children"),
        prevent_initial_call=True,
    )
    def populate_category_dropdown(is_open, new_cat, income_flag):
        cats = list(state.store.existing_categories(bool(income_flag)))
        if new_cat and new_cat.strip() and new_cat.strip() not in cats:
            cats.append(new_cat.strip())
        # First option clears the assignment -> the row drops back to Uncategorized.
        options = [{"label": "— Uncategorized —", "value": "Uncategorized"}]
        options += [{"label": c, "value": c} for c in cats]
        return {"category": {"options": options}}

    # Clear row selection whenever the modal opens/closes so a stale selection from a
    # previous (possibly larger) transaction set can't bleed into the next one.
    @app.callback(
        Output("category_table", "selected_rows"),
        Output("category_scope", "value"),
        Output("select_all_rows", "value"),
        Input("show_category", "is_open"),
        prevent_initial_call=True,
    )
    def reset_row_selection(_is_open):
        return [], "desc", False

    # "Select all rows" checkbox -> (de)select every row (respects an active filter).
    @app.callback(
        Output("category_table", "selected_rows", allow_duplicate=True),
        Input("select_all_rows", "value"),
        State("category_table", "data"),
        State("category_table", "derived_virtual_indices"),
        prevent_initial_call=True,
    )
    def select_all_rows(checked, data, virtual):
        if not checked:
            return []
        if virtual:                       # rows currently shown (after filter/sort)
            return list(virtual)
        return list(range(len(data or [])))

    # --- inline edits: Category (dropdown) and Comment (text), with bulk-apply --
    @app.callback(
        Output("assign_feedback", "children", allow_duplicate=True),
        Output("category_table", "data", allow_duplicate=True),
        Input("category_table", "data"),
        State("category_table", "data_previous"),
        State("category_table", "selected_rows"),
        State("current_is_income_store", "children"),
        State("category_scope", "value"),
        prevent_initial_call=True,
    )
    def save_table_edit(data, data_prev, selected_rows, income_flag, scope):
        is_income = bool(income_flag)
        per_tx = (scope == "tx")
        # React only to a genuine inline edit (same transaction row, a cell changed)
        # — not to the table being repopulated when a different modal opens.
        if not data or not data_prev or len(data) != len(data_prev):
            return no_update, no_update
        # A real edit changes exactly one row. Anything else (repopulation, or our own
        # bulk write echoing back via data_previous) is ignored — which also stops the
        # bulk-apply from looping.
        changed = [
            i for i, (cur, prev) in enumerate(zip(data, data_prev))
            if cur.get("date") == prev.get("date")
            and cur.get("description") == prev.get("description")
            and cur.get("chargedAmount") == prev.get("chargedAmount")
            and (cur.get("category") != prev.get("category") or cur.get("comment") != prev.get("comment"))
        ]
        if len(changed) != 1:
            return no_update, no_update
        idx = changed[0]
        cur, prev = data[idx], data_prev[idx]
        cat_changed = cur.get("category") != prev.get("category")
        com_changed = cur.get("comment") != prev.get("comment")

        # When the edited row is one of several checked rows, apply the same value to
        # every checked row; otherwise it's a plain single-row edit. Indices are
        # filtered to the current table in case a selection lingered from a larger modal.
        selected = sorted(i for i in set(selected_rows or []) if 0 <= i < len(data))
        bulk = idx in selected and len(selected) > 1
        targets = selected if bulk else [idx]

        new_cat = (cur.get("category") or "").strip()
        new_com = cur.get("comment") or ""
        pinned = 0
        for t in targets:
            row = data[t]
            if cat_changed:
                if per_tx:                       # override just this one transaction
                    state.store.set_tx_category(
                        tx_key(row["date"], row["chargedAmount"], row["description"]),
                        cur.get("category"), is_income)
                else:
                    key = tx_key(row["date"], row["chargedAmount"], row["description"])
                    # An older "only this transaction" choice would keep winning over the
                    # description's category, so the edit would silently not apply.
                    state.store.clear_tx_category(key)
                    if not new_cat or new_cat == "Uncategorized":
                        state.store.clear_category(row["description"], is_income)  # revert to Uncategorized
                    else:
                        state.store.set_category(row["description"], new_cat, is_income)
                    # Some rules outrank the description (e.g. foreign purchases -> Vacation).
                    # If the row still resolves to something else, pin this transaction.
                    if not _resolves_to(state, row, new_cat, is_income):
                        state.store.set_tx_category(key, new_cat, is_income)
                        pinned += 1
            if com_changed:
                state.store.set_tx_comment(
                    tx_key(row["date"], row["chargedAmount"], row["description"]), new_com)

        n = len(targets)
        parts = []
        if cat_changed:
            where = "this transaction only" if per_tx else "matching descriptions"
            if pinned:
                where += f"; {pinned} pinned individually because another rule applies to them"
            parts.append(f"category → {n} row(s) ({where})")
        if com_changed:
            parts.append(f"comment → {n} row(s)")
        feedback = "✓ Saved " + ", ".join(parts) + ". Close to refresh charts."

        if not bulk:
            return feedback, no_update
        # Mirror the value into the other checked rows so the change shows immediately.
        new_data = [dict(r) for r in data]
        for t in targets:
            if cat_changed:
                new_data[t]["category"] = cur.get("category")
            if com_changed:
                new_data[t]["comment"] = cur.get("comment")
        return feedback, new_data

    # --- fetch (scrape) ---------------------------------------------------
    @app.callback(
        Output("year", "value", allow_duplicate=True),
        Output("month", "value", allow_duplicate=True),
        Output("loading-fetchData", "children"),
        Output("transfer_feedback", "children", allow_duplicate=True),
        Output("fetch_summary_body", "children"),
        Output("fetch_summary_modal", "is_open"),
        Input("fetch_data", "n_clicks"),
        prevent_initial_call=True,
    )
    def fetch_data(n_clicks):
        from datetime import datetime
        # The scraper's per-account results (new / found / failures) are parsed into a
        # summary and shown in a pop-up, so a failed login is never silent.
        try:
            if config.WEB:
                raise RuntimeError("Fetch needs the home computer: banks cannot be scraped from a web page. "
                                   "Run Fetch there; this page shows the result after a reload.")
            summary = autofetch.fetch_once("manual")
        except Exception as exc:  # browser version, or a Fetch is already running
            summary = failed_fetch_summary(exc)
        state.reload()
        added, pairs = state.detect_transfers()  # auto-ignore newly-scraped internal transfers
        totals = summary["totals"]
        problems = totals["failed"] + totals["not_run"]
        if summary["fatal"] and not totals["ok"]:
            feedback = "⚠️ Fetch did not run."
        elif problems:
            feedback = f"⚠️ {problems} of {totals['logins']} login(s) failed · {totals['new']} new"
        else:
            feedback = f"✓ Fetch complete · {totals['new']} new"
        return (default_year(state.portfolio), "All", "", feedback,
                fetch_summary_content(summary, (added, pairs)), True)

    @app.callback(
        Output("fetch_summary_modal", "is_open", allow_duplicate=True),
        Input("close_fetch_summary", "n_clicks"),
        prevent_initial_call=True,
    )
    def close_fetch_summary(n_clicks):
        return False

    # --- Net Value tab (Finance_summary.xlsx tracker) -----------------------
    @app.callback(
        Output("networth_kpi_cards", "children"),
        Output("networth-composition", "figure"),
        Output("networth-nvda", "figure"),
        Output("networth-delta", "figure"),
        Output("networth-liquid", "figure"),
        Output("networth_status", "children"),
        Input("main-tabs", "active_tab"),
        Input("color-mode-switch", "value"),
        Input("networth_refresh", "n_clicks"),
    )
    def render_networth(active_tab, dark_mode, _refresh_clicks):
        if active_tab != "tab-networth":          # only do the Excel read when the tab is open
            return (no_update,) * 6
        trig = callback_context.triggered[0]["prop_id"] if callback_context.triggered else ""
        force_quotes = trig.startswith("networth_refresh")   # the button bypasses the quote cache
        theme = get_theme(dark_mode)
        nw = networth.load_networth()             # re-read each open so Excel edits show up
        if not nw.ok:
            empty = charts.empty_figure(theme, nw.error or "No net-value data")
            return html.Div(), empty, empty, empty, empty, f"⚠️ {nw.error}"
        # Price the Schwab stock buckets at the LIVE NVDA price + USD/ILS rate instead of
        # the two hand-typed cells at the top of the sheet (falls back to them if offline).
        market = networth.get_market(nw.params.get(networth.NVDA_PARAM),
                                     nw.params.get(networth.RATE_PARAM), force=force_quotes)
        nw = nw.revalued(market)

        # The sheet's brokerage cell is hand-typed and goes stale between edits;
        # the Investments tab derives the same figure from the broker exports, so
        # prefer it (live-repriced where quotes cover the holdings).
        if config.NETWORTH_INVEST_FROM_TAB:
            inv_p = state.investments
            if inv_p.is_empty or inv_p.holdings.empty:
                nw = networth.with_investment_account(nw, None)
            else:
                inv_q = quotes.by_security_id(inv_p.holdings, inv_p.journal)
                inv_fx = quotes.cached_fx_rate()
                inv_m = investments.calculate_metrics(inv_p, inv_q, inv_fx)
                use_live = bool(inv_m.get("has_live")) and inv_m.get("live_account_value")
                nw = networth.with_investment_account(
                    nw,
                    inv_m["live_account_value"] if use_live else inv_m["account_value"],
                    as_of=inv_p.as_of, live=bool(use_live))

        metrics = networth_charts.networth_metrics(nw)
        start_note = (f"  ·  counting from {pd.Timestamp(config.NETWORTH_START_DATE):%b %Y} "
                      f"(earlier rows excluded as inaccurate)" if config.NETWORTH_START_DATE else "")
        status = html.Div([
            html.Div(f"📄 {nw.path.name}  ·  {metrics['snapshots']} snapshots  ·  latest "
                     f"{metrics['as_of']:%d %b %Y}{start_note}  ·  re-read every time this tab is opened"),
            html.Div(networth.describe_market(nw), style={"marginTop": "4px", "fontWeight": "600"}),
            html.Div(networth.describe_investments(nw), style={"marginTop": "4px"}),
        ])
        return (networth_kpi_cards(metrics, theme),
                networth_charts.composition_chart(nw, theme),
                networth_charts.nvda_sensitivity_chart(nw, theme),
                networth_charts.delta_chart(nw, theme),
                networth_charts.liquid_breakdown_chart(nw, theme),
                status)

    # --- data-status tab --------------------------------------------------
    @app.callback(
        Output("data_status_table", "data"),
        Input("main-tabs", "active_tab"),
        Input("loading-fetchData", "children"),  # re-run after a fetch/reload
    )
    def update_data_status(active_tab, _fetch_signal):
        return account_status_rows(state.portfolio)

    # --- auto-detect internal (bank↔bank) transfers -> ignore list --------
    @app.callback(
        Output("transfer_feedback", "children"),
        Output("ignore_changed", "children"),
        Input("find_transfers_button", "n_clicks"),
        prevent_initial_call=True,
    )
    def find_transfers(n_clicks):
        added, pairs = add_internal_transfers_to_ignore(state.portfolio, state.store)
        if pairs == 0:
            return "No bank↔bank transfers found.", no_update
        return (f"✓ {pairs} internal transfers found — {added} newly ignored.",
                f"transfers-{n_clicks}")  # changing value re-triggers the charts

    # --- view all ignored transactions (with reasons) --------------------
    @app.callback(
        Output("ignored_modal", "is_open", allow_duplicate=True),
        Output("ignored_table", "data"),
        Output("ignored_summary", "children"),
        Input("view_ignored_button", "n_clicks"),
        prevent_initial_call=True,
    )
    def view_ignored(n_clicks):
        rows = ignored_transactions_rows(state.portfolio, state.store)
        total = sum(abs(r["chargedAmount"]) for r in rows)
        summary = (f"{len(rows)} ignored transactions · ₪{total:,.0f} total kept out of the dashboard. "
                   "Blue rows = auto-detected internal transfers.")
        return True, rows, summary

    @app.callback(
        Output("ignored_modal", "is_open", allow_duplicate=True),
        Input("close_ignored", "n_clicks"),
        prevent_initial_call=True,
    )
    def close_ignored(n_clicks):
        return False

    # --- ignore rules -----------------------------------------------------
    @app.callback(
        Output("ignore_data", "is_open", allow_duplicate=True),
        Input("ignore_data_button", "n_clicks"),
        prevent_initial_call=True,
    )
    def ignore_data_start(n_clicks):
        return True

    @app.callback(
        Output("ignore_data", "is_open", allow_duplicate=True),
        Input("apply_ignore_data", "n_clicks"),
        State("ignore_data_input", "value"),
        State("ignore_type", "value"),
        prevent_initial_call=True,
    )
    def update_ignore_data(n_clicks, input_value, ignore_type):
        if input_value and ignore_type == "category":
            state.store.add_ignore_category(input_value)
        return False

    @app.callback(
        Output("show_category", "is_open", allow_duplicate=True),
        Output("category_table", "selected_rows", allow_duplicate=True),
        Input("ignore_selected_transactions", "n_clicks"),
        State("category_table", "selected_rows"),
        State("category_table", "data"),
        State("ignore_switch", "on"),
        prevent_initial_call=True,
    )
    def ignore_selected_transactions(n_clicks, selected_rows, table_data, ignore_switch_on):
        if selected_rows and table_data:
            for idx in selected_rows:
                row = table_data[idx]
                state.store.add_ignore_transaction(
                    row["description"], row["date"], row["chargedAmount"])
            return False, []
        return True, selected_rows

    # --- investments: import broker exports --------------------------------
    def _status_line(ok: bool, text: str):
        icon = "fa-circle-check" if ok else "fa-circle-exclamation"
        color = "#0ca30c" if ok else "#d03b3b"
        return html.Div([html.I(className=f"fa {icon} me-2"), text],
                        style={"color": color, "marginBottom": "2px"})

    @app.callback(
        Output("invest_upload_status", "children"),
        Output("invest_refresh", "children"),
        Input("invest_upload", "contents"),
        State("invest_upload", "filename"),
        prevent_initial_call=True,
    )
    def import_investment_files(contents_list, filename_list):
        if not contents_list:
            return no_update, no_update
        results = [investments.save_upload(name, contents)
                   for name, contents in zip(filename_list, contents_list)]
        lines = [_status_line(r["ok"], r["message"]) for r in results]
        if any(r["ok"] for r in results):
            state.reload_investments()
        return lines, str(len(results)) + "|" + "|".join(r["message"] for r in results)

    @app.callback(
        Output("invest_upload_status", "children", allow_duplicate=True),
        Output("invest_refresh", "children", allow_duplicate=True),
        Input("invest_clear", "n_clicks"),
        prevent_initial_call=True,
    )
    def clear_investment_files(n_clicks):
        investments.clear_investments()
        state.reload_investments()
        return _status_line(True, "Imported investment data cleared."), f"cleared-{n_clicks}"

    @app.callback(
        Output("invest_upload_status", "children", allow_duplicate=True),
        Output("invest_refresh", "children", allow_duplicate=True),
        Output("invest_quotes_spinner", "children"),
        Input("invest_quotes", "n_clicks"),
        prevent_initial_call=True,
    )
    def refresh_quotes(n_clicks):
        portfolio = state.investments
        if portfolio.holdings.empty:
            return _status_line(False, "Import a holdings export first."), no_update, ""
        if config.WEB:
            return _status_line(False, "Live prices are refreshed on the home computer; "
                                       "this page shows the last saved prices."), no_update, ""
        result = quotes.refresh(portfolio.holdings, portfolio.journal)
        return _status_line(result["ok"], result["message"]), f"quotes-{n_clicks}", ""

    def _hint_banner(message: str, level: str = "aging"):
        """Note naming the export that is missing or out of date, if any."""
        if not message:
            return None
        tint = "231,76,60" if level == "stale" else "250,178,25"
        return html.Div([html.I(className="fa fa-circle-info me-2"), message], style={
            "backgroundColor": f"rgba({tint},0.10)", "border": f"1px solid rgba({tint},0.35)",
            "borderRadius": "12px", "padding": "11px 15px", "marginTop": "14px",
            "fontSize": "12.5px", "lineHeight": "1.55"})

    # --- investments: render ----------------------------------------------
    @app.callback(
        Output("invest_kpi_cards", "children"),
        Output("invest-allocation", "figure"),
        Output("invest-holdings", "figure"),
        Output("invest-return-waterfall", "figure"),
        Output("invest-return-pct", "figure"),
        Output("invest-gain-loss", "figure"),
        Output("invest-value-over-time", "figure"),
        Output("invest-expected-dividends", "figure"),
        Output("invest-dividends-monthly", "figure"),
        Output("invest-dividends-ticker", "figure"),
        Output("invest-cash-flows", "figure"),
        Output("invest_holdings_table", "data"),
        Output("invest_summary_table", "data"),
        Output("invest_flows_table", "data"),
        Output("invest_flows_total", "children"),
        Output("invest-value-panel", "style"),
        Output("invest_hint", "children"),
        Output("invest_status_strip", "children"),
        Input("invest_refresh", "children"),
        Input("color-mode-switch", "value"),
    )
    def render_investments(_refresh, dark_mode):
        theme = get_theme(dark_mode)
        portfolio = state.investments
        holdings, journal = portfolio.holdings, portfolio.journal
        # Value-over-time needs at least two snapshots; hide the slot until then
        # rather than leaving an empty panel taking up a screenful.
        value_panel = panel_style(len(portfolio.snapshots) >= 2)
        snapshot = investments.snapshot_status(portfolio)
        journal_state = investments.journal_status(portfolio)

        if portfolio.is_empty:
            prompt = charts.empty_figure(theme, "Drop a broker export above to get started")
            return (html.Div(), *([prompt] * 10), [], [], [], None, value_panel, None, None)

        # Live quotes re-price the foreign positions; the snapshot covers the rest.
        live_quotes = quotes.by_security_id(holdings, journal)
        fx_rate = quotes.cached_fx_rate()
        _, quotes_at = quotes.load_cached()

        # Surface whichever is more actionable: a missing export, or a stale one.
        hint = _hint_banner(investments.missing_export_hint(portfolio)
                            or (snapshot["message"] if snapshot["level"] in ("aging", "stale") else ""),
                            level=snapshot["level"])

        forecast = investments.dividend_forecast(
            holdings, live_quotes, fx_rate, investments.dividend_net_ratio(journal))
        metrics = investments.calculate_metrics(portfolio, live_quotes, fx_rate, forecast)
        strip = data_status_strip(snapshot, journal_state, metrics, quotes_at, theme)
        return (
            investment_kpi_cards(metrics, theme),
            invest_charts.allocation_donut(holdings, theme),
            invest_charts.holdings_bar(holdings, theme),
            invest_charts.return_waterfall(
                investments.return_breakdown(metrics), metrics, theme),
            invest_charts.return_by_position(holdings, theme),
            invest_charts.gain_loss_bar(holdings, theme),
            invest_charts.value_over_time(portfolio.snapshots, theme),
            invest_charts.expected_dividends(forecast, theme),
            invest_charts.dividends_monthly(journal, theme),
            invest_charts.dividends_by_ticker(journal, theme),
            invest_charts.cash_flows(journal, theme),
            investments.holdings_table_rows(holdings, live_quotes, forecast),
            investments.summary_rows(metrics),
            investments.flows_table_rows(journal),
            flows_total_strip(investments.flows_totals(journal), theme),
            value_panel,
            hint,
            strip,
        )

    # --- the spending filters do not scope the Investments tab -------------
    @app.callback(
        Output("spending-controls", "style"),
        Input("main-tabs", "active_tab"),
        State("spending-controls", "style"),
    )
    def toggle_spending_controls(active_tab, style):
        style = dict(style or {})
        style["display"] = "none" if active_tab == "tab-investments" else "flex"
        return style
