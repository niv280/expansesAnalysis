"""Figures + KPI metrics for the Net Value tab (Plotly, shared theme/layout helpers).

Data comes from :mod:`networth` (the Finance_summary.xlsx tracker). Snapshots are
irregularly spaced, so the time charts use a real date axis; the per-snapshot
change chart uses one evenly spaced bar per snapshot instead.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from .charts import CURRENCY, apply_layout, empty_figure
from .invest_charts import _compact, _legend_above   # shared with the Investments tab
from .networth import BUCKET_LABELS, BUCKETS, STOCK, TOTAL, NetWorth


def _rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _bucket_colors(theme: dict) -> dict[str, str]:
    # Liquid = the dashboard's magnitude blue; stock = greens (vested solid, unvested
    # paler = not yet realised); pension = amber. Four distinct hues that read in
    # both themes, so the stack can be told apart at a glance.
    return {"Liquid Sum": theme["seq"], "Vested": "#1f9d55",
            "Unvested": "#7fd1a0", "pension fund": "#e0a52e"}


def networth_metrics(nw: NetWorth) -> dict:
    """Numbers for the KPI tiles: latest total, change vs previous / 1y ago, growth."""
    if not nw.ok:
        return {}
    df = nw.df
    last, first = df.iloc[-1], df.iloc[0]
    total = float(last[TOTAL])
    m: dict = {"total": total, "as_of": last["date"], "snapshots": len(df),
               "first_total": float(first[TOTAL]), "first_date": first["date"],
               "liquid": float(last["Liquid Sum"]),
               "stock": float(last["Vested"] + last["Unvested"]),
               "pension": float(last["pension fund"])}
    m["liquid_pct"] = m["liquid"] / total * 100 if total else 0.0
    m["stock_pct"] = m["stock"] / total * 100 if total else 0.0
    if len(df) > 1:
        prev = df.iloc[-2]
        m.update(prev_total=float(prev[TOTAL]), prev_date=prev["date"],
                 delta_prev=total - float(prev[TOTAL]),
                 delta_prev_pct=(total / float(prev[TOTAL]) - 1) * 100 if prev[TOTAL] else None)
    year_ago = df[df["date"] <= last["date"] - pd.Timedelta(days=365)]
    if not year_ago.empty:
        ref = year_ago.iloc[-1]
        m.update(yago_total=float(ref[TOTAL]), yago_date=ref["date"],
                 delta_yoy=total - float(ref[TOTAL]),
                 delta_yoy_pct=(total / float(ref[TOTAL]) - 1) * 100 if ref[TOTAL] else None)
    years = (last["date"] - first["date"]).days / 365.25
    if first[TOTAL] and years > 0:
        m["growth_x"] = total / float(first[TOTAL])
        m["cagr_pct"] = (m["growth_x"] ** (1 / years) - 1) * 100
    return m


def composition_chart(nw: NetWorth, theme: dict) -> go.Figure:
    """Stacked area of the four buckets with the total net value drawn on top."""
    if not nw.ok:
        return empty_figure(theme, nw.error or "No net-value data")
    df, colors = nw.df, _bucket_colors(theme)
    fig = go.Figure()
    for b in BUCKETS:                                   # first trace = bottom of the stack
        if (df[b] != 0).any():
            fig.add_trace(go.Scatter(
                x=df["date"], y=df[b], name=BUCKET_LABELS[b], mode="lines",
                stackgroup="nw", line=dict(width=0.8, color=colors[b]),
                fillcolor=_rgba(colors[b], 0.55),
                hovertemplate=f"{CURRENCY}%{{y:,.0f}}<extra>{BUCKET_LABELS[b]}</extra>"))
    fig.add_trace(go.Scatter(
        x=df["date"], y=df[TOTAL], name="Total net value", mode="lines+markers",
        line=dict(color=theme["text"], width=2.5), marker=dict(size=6, color=theme["text"]),
        hovertemplate=f"<b>{CURRENCY}%{{y:,.0f}}</b><extra>Total</extra>"))
    apply_layout(fig, theme, title="Net value over time — by bucket",
                 ytitle=f"Value ({CURRENCY})", hovermode="x unified",
                 legend=_legend_above(theme), margin=dict(l=76, r=20, t=66, b=44))
    fig.update_xaxes(hoverformat="%d %b %Y", tickformat="%b %Y")
    fig.update_yaxes(tickprefix=CURRENCY, separatethousands=True, rangemode="tozero")
    return fig


def delta_chart(nw: NetWorth, theme: dict) -> go.Figure:
    """Change in total net value between consecutive snapshots (green up, red down)."""
    if not nw.ok or len(nw.df) < 2:
        return empty_figure(theme, nw.error or "Need at least two snapshots")
    df = nw.df
    delta = df[TOTAL].diff().iloc[1:]
    days = df["date"].diff().dt.days.iloc[1:]
    labels = [d.strftime("%d %b '%y") for d in df["date"].iloc[1:]]   # one even bar per snapshot
    fig = go.Figure(go.Bar(
        x=labels, y=delta,
        marker_color=[theme["income"] if v >= 0 else theme["expense"] for v in delta],
        customdata=list(zip(days, [_compact(v) for v in delta])),
        hovertemplate=("<b>%{customdata[1]}</b> (%{y:+,.0f})<br>"
                       "over %{customdata[0]} days, to %{x}<extra></extra>")))
    apply_layout(fig, theme, title="Change since previous snapshot",
                 ytitle=f"Δ net value ({CURRENCY})", margin=dict(l=76, r=20, t=54, b=70),
                 bargap=0.3)
    fig.update_xaxes(tickangle=-45, tickfont=dict(size=10))
    fig.update_yaxes(tickprefix=CURRENCY, separatethousands=True,
                     zeroline=True, zerolinecolor=theme["baseline"], zerolinewidth=1)
    return fig


NVDA_COLOR = "#1f9d55"   # same green as the vested-stock bucket


def nvda_sensitivity_chart(nw: NetWorth, theme: dict) -> go.Figure:
    """Today's holdings re-priced along NVDA's daily price history.

    Liquid + pension are held at their latest values and the Schwab stock at its
    current share count, valued at each day's NVDA close and today's ₪/$ rate — so
    the line moves *only* with NVDA, showing how much of the net value is that one
    stock. NVDA's close is drawn on the right-hand axis to make the alignment plain.
    """
    m = nw.market
    if not nw.ok or m is None or not m.live:
        return empty_figure(theme, "Needs live quotes — press Refresh quotes when online")
    hist = m.nvda_history
    if hist is None or hist.empty:
        return empty_figure(theme, "NVDA price history unavailable right now")
    last = nw.df.iloc[-1]
    fixed = float(last["Liquid Sum"]) + float(last["pension fund"])
    shares = 0.0                                   # post-split shares, backed out of the live valuation
    for s in STOCK:
        if int(last.get(f"{s}__nvda", 0)) == 1:
            shares += float(last[s]) / (m.nvda * m.rate)
        else:
            fixed += float(last[s])                # a hardcoded ILS figure: constant
    if shares <= 0:
        return empty_figure(theme, "Latest snapshot has no NVDA-linked stock rows")

    total = fixed + shares * hist["close"] * m.rate
    today_x, today_y = hist["date"].iloc[-1], float(total.iloc[-1])
    lo_i = int(total.idxmin())
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=hist["date"], y=total, name="Net value at that day's NVDA price", mode="lines",
        line=dict(color=theme["seq"], width=2.2),
        hovertemplate=f"{CURRENCY}%{{y:,.0f}}<extra>net value</extra>"))
    fig.add_trace(go.Scatter(
        x=hist["date"], y=hist["close"], name="NVDA close ($, right axis)", mode="lines", yaxis="y2",
        line=dict(color=NVDA_COLOR, width=1.4, dash="dot"),
        hovertemplate="$%{y:,.2f}<extra>NVDA</extra>"))
    fig.add_trace(go.Scatter(                      # today + the worst day, labelled
        x=[today_x, hist["date"].iloc[lo_i]], y=[today_y, float(total.iloc[lo_i])],
        mode="markers+text", showlegend=False, hoverinfo="skip",
        marker=dict(size=[9, 8], color=[theme["text"], theme["expense"]]),
        text=[f"today {_compact(today_y)}", f"low {_compact(float(total.iloc[lo_i]))}"],
        textposition=["top left", "bottom right"],
        textfont=dict(color=[theme["text"], theme["expense"]], size=11)))
    apply_layout(fig, theme, title="Your current net value re-priced along NVDA's history",
                 xtitle=(f"{shares:,.0f} NVDA shares (today's holding)  ·  liquid + pension held at today's "
                         f"{CURRENCY}{fixed:,.0f}  ·  {CURRENCY}{m.rate:.3f} per $ throughout"),
                 ytitle=f"Net value ({CURRENCY})", hovermode="x unified",
                 legend=_legend_above(theme), margin=dict(l=76, r=74, t=66, b=60))
    fig.update_layout(                              # after apply_layout so the $ axis keeps its own styling
        yaxis=dict(tickprefix=CURRENCY, separatethousands=True, rangemode="tozero"),
        yaxis2=dict(title=dict(text="NVDA close ($)", font=dict(color=NVDA_COLOR, size=12)),
                    overlaying="y", side="right", showgrid=False, tickprefix="$", rangemode="tozero",
                    tickfont=dict(color=NVDA_COLOR, size=11)))
    fig.update_xaxes(hoverformat="%d %b %Y", tickformat="%b %Y")
    return fig


def liquid_breakdown_chart(nw: NetWorth, theme: dict) -> go.Figure:
    """Stacked area of the individual liquid accounts — where the liquid money sits."""
    if not nw.ok:
        return empty_figure(theme, nw.error or "No net-value data")
    df = nw.df
    latest = df.iloc[-1]
    cols = [c for c in nw.liquid_cols if df[c].fillna(0).abs().sum() > 0]
    cols.sort(key=lambda c: -float(latest[c] if pd.notna(latest[c]) else 0))   # biggest at the bottom
    if not cols:
        return empty_figure(theme, "No liquid-account columns found")
    palette = theme["categorical"]
    fig = go.Figure()
    for i, c in enumerate(cols):
        col = theme["other"] if c.lower() == "other" else palette[i % len(palette)]
        fig.add_trace(go.Scatter(
            x=df["date"], y=df[c].fillna(0), name=c, mode="lines",
            stackgroup="liq", line=dict(width=0.6, color=col), fillcolor=_rgba(col, 0.6),
            hovertemplate=f"{CURRENCY}%{{y:,.0f}}<extra>{c}</extra>"))
    apply_layout(fig, theme, title="Liquid accounts — where the liquid money sits",
                 ytitle=f"Balance ({CURRENCY})", hovermode="x unified",
                 legend=_legend_above(theme), margin=dict(l=76, r=20, t=66, b=44))
    fig.update_xaxes(hoverformat="%d %b %Y", tickformat="%b %Y")
    fig.update_yaxes(tickprefix=CURRENCY, separatethousands=True, rangemode="tozero")
    return fig
