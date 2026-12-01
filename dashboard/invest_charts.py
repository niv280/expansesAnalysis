"""Plotly figures for the Investments tab (pure: frame + theme -> figure).

Shares the palette and layout defaults with :mod:`charts`, so the investment
views read as the same system as the spending views. Categorical colours are
keyed to a fixed asset-class order, never to rank, so a filtered-out class never
repaints the others.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from . import theme as theme_mod
from .charts import CURRENCY, apply_layout, empty_figure

# Fixed order -> stable colour per asset class, independent of size or filtering.
ASSET_CLASS_ORDER = ["ETF", "Stocks", "Money Market", "Bonds", "Other"]

_HOVER = dict(hoverlabel=dict(font_size=12, font_family='system-ui, -apple-system, sans-serif'))


def _legend_above(theme: dict) -> dict:
    """Legend on its own band above the plot, so it never covers the top mark."""
    return dict(orientation="h", y=1.10, yanchor="bottom", x=1, xanchor="right",
                font=dict(color=theme["sub_text"], size=11))


def _legend_below(theme: dict) -> dict:
    """Legend under the axis — for horizontal bars, where the top row is data."""
    return dict(orientation="h", y=-0.16, yanchor="top", x=0.5, xanchor="center",
                font=dict(color=theme["sub_text"], size=11))


def _asset_colors(theme: dict) -> dict[str, str]:
    palette = theme["categorical"]
    return {name: palette[i % len(palette)] for i, name in enumerate(ASSET_CLASS_ORDER)}


def _compact(value: float) -> str:
    """``1234567`` -> ``₪1.23M``; keeps bar labels short enough to fit.

    Thousands keep one decimal below 10K, where rounding to a whole ``K`` would
    turn ₪1,553 into a misleading "₪2K".
    """
    magnitude = abs(value)
    sign = "-" if value < 0 else ""
    if magnitude >= 1_000_000:
        return f"{sign}{CURRENCY}{magnitude / 1_000_000:.2f}M"
    if magnitude >= 10_000:
        return f"{sign}{CURRENCY}{magnitude / 1_000:.0f}K"
    if magnitude >= 1_000:
        return f"{sign}{CURRENCY}{magnitude / 1_000:.1f}K"
    return f"{sign}{CURRENCY}{magnitude:.0f}"


def _truncate(name: str, width: int = 28) -> str:
    name = str(name)
    return name if len(name) <= width else name[: width - 1] + "…"


# --- Allocation ------------------------------------------------------------
def allocation_donut(holdings: pd.DataFrame, theme: dict) -> go.Figure:
    """Part-to-whole by asset class — few enough slices to read at a glance."""
    if holdings.empty:
        return empty_figure(theme, "Upload a holdings export to see your allocation")

    grouped = (holdings.groupby("asset_class")["value_ils"].sum()
               .reindex(ASSET_CLASS_ORDER).dropna())
    grouped = grouped[grouped > 0]
    if grouped.empty:
        return empty_figure(theme, "No positions to allocate")

    colors = _asset_colors(theme)
    total = grouped.sum()
    # Label only the slices wide enough to hold the text; the rest would collide
    # with each other and with the ring, and are readable from the legend + hover.
    shares = grouped / total * 100
    slice_labels = [f"{share:.1f}%" if share >= 4 else "" for share in shares]
    fig = go.Figure(go.Pie(
        labels=grouped.index, values=grouped.values, hole=0.58, sort=False,
        marker=dict(colors=[colors[name] for name in grouped.index],
                    line=dict(color=theme["bg"], width=2)),
        text=slice_labels, textinfo="text", textposition="inside",
        insidetextfont=dict(size=12, color="#ffffff"),
        hovertemplate="<b>%{label}</b><br>%{value:,.0f} " + CURRENCY + "<br>%{percent}<extra></extra>",
    ))
    fig.add_annotation(text=f"<b>{_compact(total)}</b><br>"
                            f"<span style='font-size:11px'>invested</span>",
                       showarrow=False, font=dict(size=19, color=theme["text"]))
    apply_layout(fig, theme, title="Allocation by asset class",
                 margin=dict(l=20, r=20, t=48, b=20),
                 legend=dict(orientation="h", y=-0.06, x=0.5, xanchor="center",
                             font=dict(color=theme["sub_text"], size=11)), **_HOVER)
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return fig


def holdings_bar(holdings: pd.DataFrame, theme: dict, top: int = 12) -> go.Figure:
    """Positions ranked by market value. One series, so one colour."""
    if holdings.empty:
        return empty_figure(theme, "Upload a holdings export to see your positions")

    frame = holdings.nlargest(top, "value_ils").sort_values("value_ils")
    labels = [_truncate(n) for n in frame["name"]]
    fig = go.Figure(go.Bar(
        x=frame["value_ils"], y=labels, orientation="h",
        marker=dict(color=theme["seq"], line=dict(width=0)),
        text=[_compact(v) for v in frame["value_ils"]],
        textposition="outside", textfont=dict(color=theme["sub_text"], size=11),
        customdata=frame[["weight", "asset_class"]].values,
        hovertemplate="<b>%{y}</b><br>%{x:,.0f} " + CURRENCY
                      + "<br>%{customdata[0]:.2f}% of account"
                      + "<br>%{customdata[1]}<extra></extra>",
    ))
    title = f"Largest positions (top {min(top, len(holdings))} of {len(holdings)})"
    apply_layout(fig, theme, title=title, xtitle=f"Market value ({CURRENCY})",
                 margin=dict(l=190, r=70, t=48, b=44), bargap=0.35, **_HOVER)
    fig.update_xaxes(range=[0, frame["value_ils"].max() * 1.18])
    return fig


def gain_loss_bar(holdings: pd.DataFrame, theme: dict) -> go.Figure:
    """Unrealised profit and loss per position — polarity, so a diverging pair."""
    if holdings.empty:
        return empty_figure(theme, "Upload a holdings export to see profit and loss")

    frame = holdings.sort_values("gain_ils")
    labels = [_truncate(n) for n in frame["name"]]
    colors = [theme_mod.GOOD if v >= 0 else theme_mod.BAD for v in frame["gain_ils"]]
    fig = go.Figure(go.Bar(
        x=frame["gain_ils"], y=labels, orientation="h",
        marker=dict(color=colors, line=dict(width=0)),
        customdata=frame[["gain_pct"]].values,
        hovertemplate="<b>%{y}</b><br>%{x:,.0f} " + CURRENCY
                      + "<br>%{customdata[0]:+.2f}% on cost<extra></extra>",
    ))
    fig.add_vline(x=0, line=dict(color=theme["baseline"], width=1))
    apply_layout(fig, theme, title="Unrealised profit / loss by position",
                 xtitle=f"Profit / loss ({CURRENCY})",
                 margin=dict(l=190, r=40, t=48, b=44), bargap=0.35, **_HOVER)
    return fig


# --- Yield / return --------------------------------------------------------
def return_by_position(holdings: pd.DataFrame, theme: dict) -> go.Figure:
    """Percentage return per position — performance, independent of position size.

    The P/L chart is in shekels, so it is dominated by the biggest holdings. This
    one answers "which of my picks actually worked".
    """
    if holdings.empty:
        return empty_figure(theme, "Upload a holdings export to see your returns")

    frame = holdings.sort_values("gain_pct")
    labels = [_truncate(n) for n in frame["name"]]
    colors = [theme_mod.GOOD if v >= 0 else theme_mod.BAD for v in frame["gain_pct"]]
    fig = go.Figure(go.Bar(
        x=frame["gain_pct"], y=labels, orientation="h",
        marker=dict(color=colors, line=dict(width=0)),
        text=[f"{v:+.1f}%" for v in frame["gain_pct"]],
        textposition="outside", textfont=dict(color=theme["sub_text"], size=11),
        customdata=frame[["gain_ils", "weight"]].values,
        hovertemplate="<b>%{y}</b><br>%{x:+.2f}% on cost"
                      + "<br>%{customdata[0]:,.0f} " + CURRENCY
                      + "<br>%{customdata[1]:.2f}% of account<extra></extra>",
    ))
    fig.add_vline(x=0, line=dict(color=theme["baseline"], width=1))
    apply_layout(fig, theme, title="Return on cost by position (price change only)",
                 xtitle="Return on cost (%)",
                 margin=dict(l=190, r=70, t=48, b=44), bargap=0.35, **_HOVER)
    # Outside labels on negative bars run leftwards, so the negative side needs
    # more headroom than the bar itself or the label lands on the axis text.
    span = frame["gain_pct"]
    fig.update_xaxes(range=[min(span.min() * 1.55, -25), max(span.max() * 1.18, 25)])
    return fig


def return_waterfall(breakdown: list[dict], metrics: dict, theme: dict) -> go.Figure:
    """Where the total return came from: price change, dividends, interest, fees."""
    if not metrics.get("has_holdings"):
        return empty_figure(theme, "Upload a holdings export to break down your return")

    # Start from zero rather than the cost basis: against a multi-million base the
    # dividend and fee steps would be invisible slivers, which is the opposite of
    # the point. This charts the *return* itself, so every component is legible.
    steps = [row for row in breakdown if row["kind"] == "delta"]
    labels = [row["label"] for row in steps] + ["Total return"]
    values = [row["amount"] for row in steps] + [0.0]
    measures = ["relative"] * len(steps) + ["total"]

    fig = go.Figure(go.Waterfall(
        orientation="v", measure=measures, x=labels, y=values,
        text=[_compact(v) if v else "" for v in values[:-1]] + [""],
        textposition="outside", textfont=dict(color=theme["sub_text"], size=11),
        connector=dict(line=dict(color=theme["grid"], width=1)),
        increasing=dict(marker=dict(color=theme_mod.GOOD)),
        decreasing=dict(marker=dict(color=theme_mod.BAD)),
        totals=dict(marker=dict(color=theme["seq"])),
        hovertemplate="<b>%{x}</b><br>%{y:,.0f} " + CURRENCY + "<extra></extra>",
    ))
    title = (f"How the return was earned · {metrics.get('total_return_pct', 0):+.2f}% total "
             f"vs {metrics.get('unrealized_pct', 0):+.2f}% from price alone")
    apply_layout(fig, theme, title=title, ytitle=f"Contribution to return ({CURRENCY})",
                 margin=dict(l=70, r=30, t=70, b=64), showlegend=False, **_HOVER)
    fig.add_annotation(
        text="Capital appreciation is all-time on today's positions; income and fees "
             "cover the imported journal only, so the two can span different periods.",
        xref="paper", yref="paper", x=0, y=-0.20, showarrow=False, xanchor="left",
        font=dict(size=10, color=theme["sub_text"]))
    return fig


# --- Income ----------------------------------------------------------------
def _monthly(journal: pd.DataFrame, kinds: list[str]) -> pd.DataFrame:
    frame = journal[journal["kind"].isin(kinds)]
    if frame.empty:
        return pd.DataFrame({"month": [], "value_ils": []})
    grouped = frame.copy()
    grouped["month"] = grouped["date"].dt.to_period("M").dt.to_timestamp()
    return grouped.groupby("month")["value_ils"].sum().reset_index()


def dividends_monthly(journal: pd.DataFrame, theme: dict) -> go.Figure:
    """Dividends actually banked each month, after foreign withholding tax."""
    if journal.empty:
        return empty_figure(theme, "Upload a movements export to see dividends")

    monthly = _monthly(journal, ["dividend", "dividend_tax", "dividend_fee"])
    if monthly.empty:
        return empty_figure(theme, "No dividends in the imported history")

    rolling = monthly["value_ils"].rolling(12, min_periods=3).mean()
    fig = go.Figure(go.Bar(
        x=monthly["month"], y=monthly["value_ils"], name="Net dividend",
        marker=dict(color=theme["seq"], line=dict(width=0)),
        hovertemplate="<b>%{x|%b %Y}</b><br>%{y:,.0f} " + CURRENCY + " net<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=monthly["month"], y=rolling, name="12-month average", mode="lines",
        line=dict(color=theme_mod.WARNING, width=2),
        hovertemplate="<b>%{x|%b %Y}</b><br>%{y:,.0f} " + CURRENCY + " avg<extra></extra>",
    ))
    apply_layout(fig, theme, title="Dividends received per month (net of tax)",
                 ytitle=f"Net dividend ({CURRENCY})", bargap=0.3,
                 margin=dict(l=56, r=20, t=70, b=44),
                 legend=_legend_above(theme), **_HOVER)
    fig.update_yaxes(rangemode="tozero")
    return fig


def expected_dividends(forecast: dict, theme: dict) -> go.Figure:
    """Forward dividend income per calendar month from the positions held today.

    Deliberately lumpy: each security pays on its own schedule, so the bars use
    real payment months rather than smearing the annual figure across twelve.
    """
    if not forecast.get("has_forecast"):
        return empty_figure(
            theme, "Refresh live prices to project your dividend income")

    monthly = forecast["monthly"]
    labels = [m["label"] for m in monthly]
    net = [m["net"] for m in monthly]
    average = forecast["monthly_avg_net"]

    fig = go.Figure(go.Bar(
        x=labels, y=net, name="Expected (net of tax)",
        marker=dict(color=theme["seq"], line=dict(width=0)),
        text=[_compact(v) if v > average * 0.15 else "" for v in net],
        textposition="outside", textfont=dict(color=theme["sub_text"], size=11),
        customdata=[[m["gross"]] for m in monthly],
        hovertemplate="<b>%{x}</b><br>%{y:,.0f} " + CURRENCY + " net"
                      + "<br>%{customdata[0]:,.0f} " + CURRENCY + " gross<extra></extra>",
    ))
    fig.add_hline(y=average, line=dict(color=theme_mod.WARNING, width=2, dash="dash"),
                  annotation_text=f"monthly average {CURRENCY}{average:,.0f}",
                  annotation_position="top left",
                  annotation_font=dict(color=theme_mod.WARNING, size=11))

    withheld = ""
    if forecast.get("net_ratio"):
        withheld = f" · after {(1 - forecast['net_ratio']) * 100:.0f}% withholding"
    title = (f"Expected dividend income · {_compact(forecast['annual_net'])}/year"
             f" from {forecast['payers']} holdings{withheld}")
    apply_layout(fig, theme, title=title, ytitle=f"Expected net dividend ({CURRENCY})",
                 bargap=0.32, margin=dict(l=64, r=24, t=70, b=64), **_HOVER)
    # Headroom so the outside label on the tallest month is not clipped.
    fig.update_yaxes(range=[0, max(net) * 1.18] if max(net) else None)
    fig.add_annotation(
        text="Projected from each holding's last 12 months of dividends per share at "
             "today's quantities — an estimate, not a promise: payouts change.",
        xref="paper", yref="paper", x=0, y=-0.22, showarrow=False, xanchor="left",
        font=dict(size=10, color=theme["sub_text"]))
    return fig


def dividends_by_ticker(journal: pd.DataFrame, theme: dict, top: int = 12) -> go.Figure:
    """Which holdings actually pay you — gross, tax withheld, and the net kept."""
    if journal.empty:
        return empty_figure(theme, "Upload a movements export to see dividends")

    paying = journal[journal["kind"].isin(["dividend", "dividend_tax", "dividend_fee"])]
    paying = paying[paying["ticker"].astype(str).str.len() > 0]
    if paying.empty:
        return empty_figure(theme, "No dividends in the imported history")

    gross = paying[paying["kind"].eq("dividend")].groupby("ticker")["value_ils"].sum()
    deducted = (paying[paying["kind"].ne("dividend")]
                .groupby("ticker")["value_ils"].sum().reindex(gross.index).fillna(0))
    frame = pd.DataFrame({"gross": gross, "deducted": deducted.abs()})
    frame["net"] = frame["gross"] - frame["deducted"]
    frame = frame.nlargest(top, "gross").sort_values("gross")

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=frame["net"], y=frame.index, orientation="h", name="Kept (net)",
        marker=dict(color=theme["seq"], line=dict(color=theme["bg"], width=2)),
        hovertemplate="<b>%{y}</b><br>%{x:,.0f} " + CURRENCY + " kept<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=frame["deducted"], y=frame.index, orientation="h", name="Tax & fees withheld",
        marker=dict(color=theme_mod.NEUTRAL, line=dict(color=theme["bg"], width=2)),
        text=[_compact(v) for v in frame["gross"]],
        textposition="outside", textfont=dict(color=theme["sub_text"], size=11),
        hovertemplate="<b>%{y}</b><br>%{x:,.0f} " + CURRENCY + " withheld<extra></extra>",
    ))
    apply_layout(fig, theme, title="Dividends by holding (all-time, gross split)",
                 xtitle=f"Dividend ({CURRENCY})", barmode="stack", bargap=0.35,
                 margin=dict(l=90, r=80, t=48, b=74),
                 legend=_legend_below(theme), **_HOVER)
    # Headroom for the outside total label on the widest bar.
    fig.update_xaxes(range=[0, frame["gross"].max() * 1.32])
    return fig


# --- Cash flow & growth ----------------------------------------------------
def cash_flows(journal: pd.DataFrame, theme: dict) -> go.Figure:
    """Money moved into and out of the account, and the running total."""
    if journal.empty:
        return empty_figure(theme, "Upload a movements export to see cash flows")

    monthly = _monthly(journal, ["external"])
    if monthly.empty:
        return empty_figure(theme, "No deposits or withdrawals in the imported history")

    deposits = monthly["value_ils"].clip(lower=0)
    withdrawals = monthly["value_ils"].clip(upper=0)
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=monthly["month"], y=deposits, name="Deposited in",
        marker=dict(color=theme_mod.GOOD, line=dict(width=0)),
        hovertemplate="<b>%{x|%b %Y}</b><br>+%{y:,.0f} " + CURRENCY + "<extra></extra>"))
    fig.add_trace(go.Bar(
        x=monthly["month"], y=withdrawals, name="Withdrawn out",
        marker=dict(color=theme_mod.BAD, line=dict(width=0)),
        hovertemplate="<b>%{x|%b %Y}</b><br>%{y:,.0f} " + CURRENCY + "<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=monthly["month"], y=monthly["value_ils"].cumsum(), name="Cumulative net deposits",
        mode="lines", line=dict(color=theme["seq"], width=2),
        hovertemplate="<b>%{x|%b %Y}</b><br>%{y:,.0f} " + CURRENCY + " in total<extra></extra>"))
    fig.add_hline(y=0, line=dict(color=theme["baseline"], width=1))
    apply_layout(fig, theme, title="Deposits and withdrawals",
                 ytitle=f"Amount ({CURRENCY})", barmode="relative", bargap=0.3,
                 margin=dict(l=56, r=20, t=70, b=44),
                 legend=_legend_above(theme), **_HOVER)
    return fig


def value_over_time(snapshots: pd.DataFrame, theme: dict) -> go.Figure:
    """Market value against cost basis, one point per uploaded snapshot."""
    if snapshots.empty or len(snapshots) < 2:
        return empty_figure(
            theme,
            "Drop in another holdings export later to chart your portfolio over time"
            if not snapshots.empty else "No holdings snapshots yet")

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=snapshots["date"], y=snapshots["cost"], name="Cost basis", mode="lines+markers",
        line=dict(color=theme_mod.NEUTRAL, width=2, dash="dot"), marker=dict(size=8),
        hovertemplate="<b>%{x|%d %b %Y}</b><br>%{y:,.0f} " + CURRENCY + " cost<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=snapshots["date"], y=snapshots["value"], name="Market value", mode="lines+markers",
        line=dict(color=theme["seq"], width=2), marker=dict(size=8),
        fill="tonexty", fillcolor="rgba(57,135,229,0.12)",
        hovertemplate="<b>%{x|%d %b %Y}</b><br>%{y:,.0f} " + CURRENCY + " value<extra></extra>"))
    apply_layout(fig, theme, title="Portfolio value vs cost basis",
                 ytitle=f"Value ({CURRENCY})", hovermode="x unified",
                 margin=dict(l=56, r=20, t=70, b=44),
                 legend=_legend_above(theme), **_HOVER)
    return fig
