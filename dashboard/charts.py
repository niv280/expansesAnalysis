"""Plotly figure builders (pure functions: frame + theme -> figure).

Every chart receives frames that already carry ``datetime`` and ``label``
columns, so there is no date re-parsing or filtering here. Colours come from the
theme's validated palette; categorical colours are assigned by *entity* (a stable
name->colour map passed in), never by rank, so filtering never repaints a series.
"""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .alignment import month_dates

CURRENCY = "₪"
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def _apply_layout(fig, theme, *, title=None, xtitle=None, ytitle=None, margin=None, **kwargs):
    fig.update_layout(
        paper_bgcolor=theme["bg"], plot_bgcolor=theme["bg"],
        font=dict(color=theme["text"], family=FONT, size=12),
        template=theme["template"],
        margin=margin or dict(l=56, r=20, t=48 if title else 22, b=44),
        **kwargs,
    )
    if title:
        fig.update_layout(title=dict(text=title, font=dict(size=15, color=theme["text"]),
                                     x=0.01, xanchor="left", y=0.97))
    axis = dict(gridcolor=theme["grid"], zeroline=False, showline=False,
                tickfont=dict(color=theme["sub_text"], size=11),
                title_font=dict(color=theme["sub_text"], size=12))
    fig.update_xaxes(**({"title_text": xtitle} if xtitle is not None else {}), **axis)
    fig.update_yaxes(**({"title_text": ytitle} if ytitle is not None else {}), **axis)
    return fig


apply_layout = _apply_layout  # public alias, reused by invest_charts


def empty_figure(theme, message="No data available"):
    fig = go.Figure()
    fig.update_layout(
        xaxis={"visible": False}, yaxis={"visible": False},
        paper_bgcolor=theme["bg"], plot_bgcolor=theme["bg"],
        font=dict(color=theme["text"], family=FONT),
        annotations=[{"text": message, "xref": "paper", "yref": "paper",
                      "showarrow": False, "font": {"size": 16, "color": theme["sub_text"]}}],
        margin=dict(l=20, r=20, t=20, b=20),
    )
    return fig


def _monthly_totals(df):
    if df.empty:
        return pd.DataFrame({"month": [], "chargedAmount": []})
    tmp = df.copy()
    tmp["month"] = month_dates(tmp).dt.to_period("M").astype(str)
    return tmp.groupby("month")["chargedAmount"].sum().reset_index()


def _merged_monthly(expenses, income):
    exp = _monthly_totals(expenses).rename(columns={"chargedAmount": "expense"})
    inc = _monthly_totals(income).rename(columns={"chargedAmount": "income"})
    merged = pd.merge(inc, exp, on="month", how="outer").fillna(0)
    merged["savings"] = merged["income"] - merged["expense"]
    return merged.sort_values("month")


def _insert_crossings(x, a, b):
    """Insert the exact a==b crossing point wherever the two series swap order.

    Lets a two-tone fill between the lines pinch cleanly to zero at the crossing
    instead of leaving a muddy green/red overlap between the two sample points.
    """
    xs, aa, bb = [x[0]], [a[0]], [b[0]]
    for i in range(1, len(x)):
        da, db = a[i - 1] - b[i - 1], a[i] - b[i]
        if da != 0 and db != 0 and (da > 0) != (db > 0):
            t = da / (da - db)
            xs.append(x[i - 1] + (x[i] - x[i - 1]) * t)
            yc = a[i - 1] + (a[i] - a[i - 1]) * t
            aa.append(yc)
            bb.append(yc)
        xs.append(x[i])
        aa.append(a[i])
        bb.append(b[i])
    return xs, aa, bb


def trend_chart(expenses, income, theme):
    m = _merged_monthly(expenses, income)
    if m.empty:
        return empty_figure(theme)
    x = pd.to_datetime(m["month"])                 # month starts -> real date axis
    inc = m["income"].to_numpy(dtype=float)
    exp = m["expense"].to_numpy(dtype=float)
    # Shade the gap between the lines as the net saving: green where income wins,
    # red where expenses win. Crossings are inserted so each colour pinches to 0
    # exactly where the lines flip, rather than overlapping between samples.
    gx, ga, gb = _insert_crossings(list(x), inc, exp)
    surplus_top = [max(a, b) for a, b in zip(ga, gb)]   # income where saving>0, else onto expense (0-height)
    deficit_bot = [min(a, b) for a, b in zip(ga, gb)]   # income where saving<0, else onto expense (0-height)
    green, red = "rgba(12,163,12,0.30)", "rgba(208,59,59,0.30)"

    fig = go.Figure()
    # green band: expense -> max(income, expense)
    fig.add_trace(go.Scatter(x=gx, y=gb, mode="lines", line=dict(width=0),
                             hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=gx, y=surplus_top, mode="lines", line=dict(width=0),
                             fill="tonexty", fillcolor=green, hoverinfo="skip", showlegend=False))
    # red band: min(income, expense) -> expense
    fig.add_trace(go.Scatter(x=gx, y=deficit_bot, mode="lines", line=dict(width=0),
                             hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=gx, y=gb, mode="lines", line=dict(width=0),
                             fill="tonexty", fillcolor=red, hoverinfo="skip", showlegend=False))
    # income / expense lines, drawn on top of the shading
    fig.add_trace(go.Scatter(
        x=x, y=inc, mode="lines+markers", name="Income",
        line=dict(color=theme["income"], width=2), marker=dict(size=7),
        customdata=(inc - exp).reshape(-1, 1),
        hovertemplate="Income: ₪%{y:,.0f}<br>Net saving: ₪%{customdata[0]:,.0f}<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=x, y=exp, mode="lines+markers", name="Expenses",
        line=dict(color=theme["expense"], width=2), marker=dict(size=7),
        hovertemplate="Expenses: ₪%{y:,.0f}<extra></extra>"))
    # legend proxies that name the two shades
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name="Net saving",
                             marker=dict(size=11, symbol="square", color="rgba(12,163,12,0.55)"),
                             hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name="Overspend",
                             marker=dict(size=11, symbol="square", color="rgba(208,59,59,0.55)"),
                             hoverinfo="skip"))
    fig = _apply_layout(
        fig, theme, title="Income vs Expenses Trend",
        xtitle="Month", ytitle=f"Amount ({CURRENCY})", hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=64, r=20, t=54, b=44))
    fig.update_xaxes(hoverformat="%b %Y", tickformat="%b %Y")
    return fig


def category_breakdown(expenses, theme, color_map, max_series=8):
    """Stacked monthly spend. ``color_map`` fixes which categories are their own
    series and their colour; everything else rolls into a grey "Other"."""
    if expenses.empty:
        return empty_figure(theme)
    df = expenses.copy()
    df["month"] = month_dates(df).dt.to_period("M").astype(str)
    months = sorted(df["month"].unique())
    pivot = df.pivot_table(index="month", columns="label", values="chargedAmount",
                           aggfunc="sum", fill_value=0)
    monthly_total = df.groupby("month")["chargedAmount"].sum()

    fig = go.Figure()
    for cat in [c for c in color_map if c in pivot.columns]:
        fig.add_trace(go.Bar(
            name=str(cat), x=months, y=pivot[cat].reindex(months, fill_value=0),
            marker_color=color_map[cat],
            hovertemplate="<b>%{fullData.name}</b><br>%{x}<br>₪%{y:,.0f}<extra></extra>"))
    other_cols = [c for c in pivot.columns if c not in color_map]
    if other_cols:
        other = pivot[other_cols].sum(axis=1).reindex(months, fill_value=0)
        fig.add_trace(go.Bar(
            name=f"Other ({len(other_cols)})", x=months, y=other, marker_color=theme["other"],
            hovertemplate="<b>Other</b><br>%{x}<br>₪%{y:,.0f}<extra></extra>"))

    for month in months:
        fig.add_annotation(x=month, y=monthly_total.get(month, 0), text=f"₪{monthly_total.get(month, 0):,.0f}",
                           showarrow=False, yshift=9, font=dict(size=10, color=theme["sub_text"]))
    fig = _apply_layout(
        fig, theme, title="Spending by Category",
        xtitle="Month", ytitle=f"Amount ({CURRENCY})", barmode="stack", bargap=0.28,
        legend=dict(orientation="v", yanchor="top", y=1, xanchor="left", x=1.01,
                    font=dict(size=11), bgcolor="rgba(0,0,0,0)"),
        margin=dict(l=64, r=170, t=54, b=44))
    fig.update_xaxes(showgrid=False)
    return fig


def avg_per_category(expenses, months_count, theme, known_categories, max_bars=15,
                     *, noun="Spend", bar_color=None, split_uncategorized=False, exclude=None):
    """Vertical bars: each category's total ÷ number of months in the period.

    ``noun`` frames it ("Spend" for expenses, "Income" for income) and
    ``bar_color`` overrides the bar hue. Non-category labels (uncategorised
    descriptions) roll into one grey bar.
    """
    if expenses.empty:
        return empty_figure(theme)
    bar_color = bar_color or theme["seq"]
    df = expenses.copy()
    if split_uncategorized:
        # Income starts uncategorised with only a handful of sources: show each source
        # (raw description) as its own bar so the chart is useful before anything is
        # categorised. Sources stay grey until assigned, then adopt the bar colour.
        df["cat"] = df["label"]
    else:
        df["cat"] = df["label"].where(df["label"].isin(known_categories), "Uncategorized")
    exclude = set(exclude or [])
    if exclude:                                   # user removed these categories from the chart
        df = df[~df["cat"].isin(exclude)]
        if df.empty:
            return empty_figure(theme, "All categories removed — click Reset")
    months = max(months_count, 1)
    avg = (df.groupby("cat")["chargedAmount"].sum() / months)
    avg = avg.sort_values(ascending=False).head(max_bars)  # tallest first (left -> right)
    total_avg = df["chargedAmount"].sum() / months  # sum of every category's average = avg total monthly amount
    colors = [bar_color if c in known_categories else theme["other"] for c in avg.index]
    sec = theme.get("secondary", theme["text"])
    fig = go.Figure(go.Bar(
        x=list(avg.index), y=avg.values,
        marker=dict(color=colors, cornerradius=4),
        text=[f"₪{v:,.0f}" for v in avg.values], textposition="outside",
        textfont=dict(color=theme["text"], size=10), cliponaxis=False,
        hovertemplate="<b>%{x}</b><br>Avg / month: ₪%{y:,.0f}<extra></extra>"))
    # A small clickable ✕ under each bar removes that category (trace 1; wired in callbacks).
    maxv = float(avg.values.max()) if len(avg) else 1.0
    fig.add_trace(go.Scatter(
        x=list(avg.index), y=[-0.055 * maxv] * len(avg), mode="text",
        text=["✕"] * len(avg), textfont=dict(color="#e74c3c", size=13),
        cliponaxis=False, showlegend=False, hoverinfo="text",
        hovertext=[f"Remove {c}" for c in avg.index]))
    fig = _apply_layout(
        fig, theme, title=f"Average Monthly {noun} by Category   ·   ÷ {months_count} month(s)",
        xtitle="", ytitle=f"Average per month ({CURRENCY})", xaxis_tickangle=-35,
        margin=dict(l=64, r=24, t=60, b=120))
    fig.update_xaxes(showgrid=False, tickfont=dict(size=10, color=theme["text"]))
    fig.update_yaxes(range=[-0.11 * maxv, maxv * 1.18], automargin=True)
    fig.update_layout(showlegend=False)   # the ✕ trace would otherwise trigger a legend
    # Summary stat over the empty top-right: the sum of every category's average,
    # i.e. the average *total* monthly spend across all categories.
    fig.add_annotation(
        xref="paper", yref="paper", x=0.99, y=0.97, xanchor="right", yanchor="top",
        showarrow=False, align="right",
        text=(f"<span style='font-size:10px;color:{sec}'>TOTAL AVG / MONTH"
              f"{f' · {len(exclude)} removed' if exclude else ''}</span>"
              f"<br><b style='font-size:16px'>₪{total_avg:,.0f}</b>"),
        font=dict(color=theme["text"]),
        bordercolor=bar_color, borderwidth=1, borderpad=8, bgcolor=theme["bg"])
    return fig


def _pie_text(labels, values):
    total = sum(values) or 1
    return [f"{lab}<br>{v / total * 100:.1f}%" if v / total * 100 >= 4 else ""
            for lab, v in zip(labels, values)]


def _bucket_top(series, n):
    """Keep the top ``n`` labels; roll the rest into a single 'Other'."""
    s = series.sort_values(ascending=False)
    top = s.head(n)
    labels, values = list(top.index), list(top.values)
    other = s.iloc[n:].sum()
    if other > 0:
        labels.append("Other")
        values.append(other)
    return labels, values


def _add_donut(fig, labels, values, colors, theme, col):
    fig.add_trace(go.Pie(
        labels=labels, values=values, text=_pie_text(labels, values), sort=False,
        hole=0.55, marker=dict(colors=colors, line=dict(color=theme["bg"], width=2)),
        textposition="auto", textinfo="text", textfont=dict(size=11, color=theme["text"]),
        hovertemplate="<b>%{label}</b><br>₪%{value:,.0f}<br>%{percent}<extra></extra>"), row=1, col=col)


def income_expense_pie(expenses, income, theme, color_map, known_categories, categorized,
                       income_known=None):
    """Two donuts. Both split into category slices, a grey "Other" for small
    *categorised* tails, and an amber "Uncategorized" slice for items with no
    category yet. Income slices use greens; expense slices the stable category colours."""
    fig = make_subplots(rows=1, cols=2, specs=[[{"type": "domain"}, {"type": "domain"}]],
                        subplot_titles=("Income Sources", "Expense Categories"))
    greens = px.colors.sequential.Greens[3:][::-1]
    income_known = income_known or set()
    if not income.empty:
        s = income.groupby("label")["chargedAmount"].sum().sort_values(ascending=False)
        if categorized:
            labels, values, colors = [], [], []
            known_inc = s[s.index.isin(income_known)]
            for i, (lab, val) in enumerate(known_inc.head(6).items()):   # top income categories
                labels.append(lab); values.append(val); colors.append(greens[i % len(greens)])
            tail = known_inc.iloc[6:].sum()
            if tail > 0:                                  # small categorised tail
                labels.append("Other"); values.append(tail); colors.append(theme["other"])
            uncat = s[~s.index.isin(income_known)].sum()
            if uncat > 0:                                 # income with no category yet
                labels.append("Uncategorized"); values.append(uncat); colors.append(theme["uncategorized"])
        else:
            labels, values = _bucket_top(s, 6)
            colors = [theme["other"] if lab == "Other" else greens[i % len(greens)]
                      for i, lab in enumerate(labels)]
        _add_donut(fig, labels, values, colors, theme, col=1)
    if not expenses.empty:
        s = expenses.groupby("label")["chargedAmount"].sum()
        if categorized:
            labels, values, colors = [], [], []
            for c in color_map:                       # top categories (stable colours)
                if c in s.index:
                    labels.append(c); values.append(s[c]); colors.append(color_map[c])
            tail = s[(~s.index.isin(color_map)) & (s.index.isin(known_categories))].sum()
            if tail > 0:                              # small categorised categories
                labels.append("Other"); values.append(tail); colors.append(theme["other"])
            uncat = s[~s.index.isin(known_categories)].sum()
            if uncat > 0:                             # items with no category yet
                labels.append("Uncategorized"); values.append(uncat); colors.append(theme["uncategorized"])
        else:
            labels, values = _bucket_top(s, 8)
            colors = [theme["other"] if lab == "Other" else theme["categorical"][i % len(theme["categorical"])]
                      for i, lab in enumerate(labels)]
        _add_donut(fig, labels, values, colors, theme, col=2)
    fig.update_layout(title=dict(text="Income vs Expenses Distribution", font=dict(size=15, color=theme["text"]),
                                 x=0.01, xanchor="left", y=0.98),
                      paper_bgcolor=theme["bg"], font=dict(color=theme["text"], family=FONT),
                      template=theme["template"], showlegend=False,
                      uniformtext_minsize=9, uniformtext_mode="hide", margin=dict(l=20, r=20, t=56, b=20))
    return fig


def pie_chart_data(expenses, income, theme, color_map, known_categories, categorized, income_known=None):
    """Two-donut data (labels/values/colours) for the Chart.js income & expense donuts —
    the same bucketing as :func:`income_expense_pie`, but JSON-serialisable for the client."""
    greens = px.colors.sequential.Greens[3:][::-1]
    income_known = income_known or set()
    out = {"income": {"labels": [], "values": [], "colors": []},
           "expense": {"labels": [], "values": [], "colors": []}}

    if not income.empty:
        s = income.groupby("label")["chargedAmount"].sum().sort_values(ascending=False)
        labels, values, colors = [], [], []
        if categorized:
            known_inc = s[s.index.isin(income_known)]
            for i, (lab, val) in enumerate(known_inc.head(6).items()):
                labels.append(str(lab)); values.append(float(val)); colors.append(greens[i % len(greens)])
            tail = known_inc.iloc[6:].sum()
            if tail > 0:
                labels.append("Other"); values.append(float(tail)); colors.append(theme["other"])
            uncat = s[~s.index.isin(income_known)].sum()
            if uncat > 0:
                labels.append("Uncategorized"); values.append(float(uncat)); colors.append(theme["uncategorized"])
        else:
            lbls, vals = _bucket_top(s, 6)
            labels = [str(x) for x in lbls]; values = [float(v) for v in vals]
            colors = [theme["other"] if lab == "Other" else greens[i % len(greens)] for i, lab in enumerate(labels)]
        out["income"] = {"labels": labels, "values": values, "colors": colors}

    if not expenses.empty:
        s = expenses.groupby("label")["chargedAmount"].sum()
        labels, values, colors = [], [], []
        if categorized:
            for c in color_map:
                if c in s.index:
                    labels.append(str(c)); values.append(float(s[c])); colors.append(color_map[c])
            tail = s[(~s.index.isin(color_map)) & (s.index.isin(known_categories))].sum()
            if tail > 0:
                labels.append("Other"); values.append(float(tail)); colors.append(theme["other"])
            uncat = s[~s.index.isin(known_categories)].sum()
            if uncat > 0:
                labels.append("Uncategorized"); values.append(float(uncat)); colors.append(theme["uncategorized"])
        else:
            lbls, vals = _bucket_top(s, 8)
            labels = [str(x) for x in lbls]; values = [float(v) for v in vals]
            colors = [theme["other"] if lab == "Other" else theme["categorical"][i % len(theme["categorical"])]
                      for i, lab in enumerate(labels)]
        out["expense"] = {"labels": labels, "values": values, "colors": colors}

    return out


def avg_chart_data(expenses, months_count, theme, known_categories, max_bars=15,
                   *, noun="Spend", bar_color=None, split_uncategorized=False, exclude=None,
                   months_note=None):
    """Data for the Chart.js average-by-category bars: labels/values/colours + the
    Σ-of-averages total, plus the current exclude list (for the client-side ✕-remove).

    ``months_note`` is the subtitle shown under the title (e.g. how many full months the
    average divides by, and which partial month was excluded)."""
    bar_color = bar_color or theme["seq"]
    exclude = list(exclude or [])
    out = {"labels": [], "values": [], "colors": [], "total": 0.0,
           "excluded": exclude, "noun": noun, "barColor": bar_color,
           "title": f"Average Monthly {noun} by Category",
           "subtitle": months_note or f"÷ {months_count} month(s)"}
    if expenses.empty:
        return out
    df = expenses.copy()
    if split_uncategorized:
        df["cat"] = df["label"]
    else:
        df["cat"] = df["label"].where(df["label"].isin(known_categories), "Uncategorized")
    ex = set(exclude)
    if ex:
        df = df[~df["cat"].isin(ex)]
    if df.empty:
        return out
    months = max(months_count, 1)
    avg = (df.groupby("cat")["chargedAmount"].sum() / months).sort_values(ascending=False).head(max_bars)
    out["labels"] = [str(c) for c in avg.index]
    out["values"] = [float(v) for v in avg.values]
    out["colors"] = [bar_color if c in known_categories else theme["other"] for c in avg.index]
    out["total"] = float(df["chargedAmount"].sum() / months)
    return out


def monthly_comparison(expenses, income, theme):
    m = _merged_monthly(expenses, income)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=m["month"], y=m["income"], name="Income",
                         marker=dict(color=theme["income"], cornerradius=3)))
    fig.add_trace(go.Bar(x=m["month"], y=m["expense"], name="Expenses",
                         marker=dict(color=theme["expense"], cornerradius=3)))
    fig = _apply_layout(fig, theme, title="Monthly Income vs Expenses",
                        xtitle="Month", ytitle=f"Amount ({CURRENCY})",
                        barmode="group", bargap=0.3, bargroupgap=0.08,
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                        margin=dict(l=64, r=20, t=54, b=44))
    fig.update_xaxes(showgrid=False)
    return fig


def top_expenses(expenses, theme, n=15):
    if expenses.empty:
        return empty_figure(theme)
    top = expenses.nlargest(n, "chargedAmount")[["description", "chargedAmount", "datetime"]].copy()
    top["display"] = top["description"].str.slice(0, 32) + " · " + top["datetime"].dt.strftime("%Y-%m")
    top = top.sort_values("chargedAmount")
    fig = go.Figure(go.Bar(
        x=top["chargedAmount"], y=top["display"], orientation="h",
        marker=dict(color=theme["expense"], cornerradius=4),
        text=top["chargedAmount"].apply(lambda x: f"₪{x:,.0f}"), textposition="auto",
        textfont=dict(color=theme["text"], size=10),
        hovertemplate="<b>%{y}</b><br>₪%{x:,.0f}<extra></extra>"))
    fig = _apply_layout(fig, theme, title=f"Top {n} Individual Expenses",
                        xtitle=f"Amount ({CURRENCY})", ytitle="",
                        margin=dict(l=160, r=30, t=54, b=44))
    fig.update_yaxes(showgrid=False, tickfont=dict(size=10, color=theme["text"]))
    return fig


def per_account_bar(card_expenses, theme):
    """``card_expenses`` has columns ``card_name`` and ``total_expense``."""
    if card_expenses.empty:
        return empty_figure(theme)
    df = card_expenses.sort_values("total_expense", ascending=False).copy()
    df["short"] = df["card_name"].apply(lambda x: x if len(str(x)) <= 34 else str(x)[:31] + "…")
    fig = go.Figure(go.Bar(
        x=df["short"], y=df["total_expense"],
        marker=dict(color=theme["seq"], cornerradius=4),
        text=df["total_expense"].apply(lambda x: f"₪{x:,.0f}"), textposition="outside",
        textfont=dict(color=theme["text"], size=10), cliponaxis=False,
        hovertext=df["card_name"],
        hovertemplate="<b>%{hovertext}</b><br>₪%{y:,.0f}<extra></extra>"))
    fig = _apply_layout(fig, theme, title="Expenses per Credit Card / Account",
                        xtitle="", ytitle=f"Total ({CURRENCY})", xaxis_tickangle=-30,
                        margin=dict(l=64, r=20, t=54, b=96))
    fig.update_xaxes(showgrid=False, tickfont=dict(size=10, color=theme["sub_text"]))
    return fig
