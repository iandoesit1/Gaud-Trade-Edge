import datetime as dt

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import database as db
import parser as csvparser
import analytics as an

# ============================================================================
# PAGE CONFIG + DESIGN TOKENS
# ============================================================================
st.set_page_config(page_title="Gaüd Trade Edge", page_icon="📈", layout="wide")

# Color tokens — P&L color (profit/loss) is reserved ONLY for performance
# meaning; the interactive accent (buttons, active nav, links) is a separate
# cool blue so the interface isn't wall-to-wall green/red.
PROFIT = "#22C58B"
LOSS = "#F0555F"
ACCENT = "#4C8DFF"
TEXT_MUTED = "#8A93A6"

st.markdown(f"""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500;600&display=swap" rel="stylesheet">
<style>
html, body, [class*="css"] {{ font-family: 'Inter', sans-serif; }}
div.block-container {{ padding-top: 1.75rem; padding-bottom: 3rem; max-width: 1200px; }}

/* Numbers get a monospace, terminal-like treatment */
[data-testid="stMetricValue"] {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 1.55rem;
    font-weight: 600;
}}
[data-testid="stMetricLabel"] {{ color: {TEXT_MUTED}; font-size: 0.82rem; }}

/* Card containers (st.container(border=True)) */
div[data-testid="stVerticalBlockBorderWrapper"] {{
    border-radius: 10px;
}}

/* Buttons */
.stButton > button {{
    border-radius: 8px;
    font-weight: 500;
}}
.stButton > button[kind="primary"] {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}

/* Segmented control (main nav + period picker) */
div[data-testid="stSegmentedControl"] button {{
    font-weight: 500;
}}

.gaud-eyebrow {{
    color: {TEXT_MUTED};
    font-size: 0.85rem;
    letter-spacing: 0.02em;
    margin-bottom: -0.4rem;
}}
.gaud-hero-value {{
    font-family: 'IBM Plex Mono', monospace;
    font-size: 2.6rem;
    font-weight: 700;
    line-height: 1.1;
}}
.gaud-filter-chip {{
    color: {TEXT_MUTED};
    font-size: 0.9rem;
    padding-bottom: 0.5rem;
}}
@media (max-width: 640px) {{
    .gaud-hero-value {{ font-size: 2rem; }}
}}
</style>
""", unsafe_allow_html=True)

db.init_db()

# ============================================================================
# SMALL HELPERS (formatting + chart styling — kept here to avoid duplicating
# the same Plotly boilerplate across every chart call below)
# ============================================================================

def money(v) -> str:
    if v is None or pd.isna(v):
        return "n/a"
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.2f}"


def pct(v) -> str:
    if v is None or pd.isna(v):
        return "n/a"
    return f"{v:.1%}"


def pf_str(v) -> str:
    return "∞" if v == float("inf") else f"{v:.2f}"


def pnl_color(v) -> str:
    return PROFIT if v >= 0 else LOSS


def style_chart(fig, title=None, height=340):
    fig.update_layout(
        template="plotly_dark",
        height=height,
        margin=dict(l=10, r=10, t=45 if title else 10, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", size=12),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    if title:
        fig.update_layout(title=dict(text=title, font=dict(size=15)))
    return fig


def pnl_bar(data, x, title, hover_data=None):
    fig = px.bar(
        data, x=x, y="pnl", hover_data=hover_data,
        color=data.pnl.gt(0).map({True: "Profit", False: "Loss"}),
        color_discrete_map={"Profit": PROFIT, "Loss": LOSS},
    )
    fig.update_layout(showlegend=False)
    return style_chart(fig, title)


def metric_row(items, cols_per_row=3):
    """items: list of (label, value_str, color_or_None). Renders bordered card columns."""
    cols = st.columns(cols_per_row)
    for i, (label, value, color) in enumerate(items):
        with cols[i % cols_per_row]:
            with st.container(border=True):
                st.markdown(f'<div class="gaud-eyebrow">{label}</div>', unsafe_allow_html=True)
                color_style = f"color:{color};" if color else ""
                st.markdown(f'<div style="font-family:\'IBM Plex Mono\',monospace;font-size:1.4rem;'
                            f'font-weight:600;{color_style}">{value}</div>', unsafe_allow_html=True)


def goto(page: str):
    st.session_state["page"] = page
    st.rerun()


# ============================================================================
# HEADER
# ============================================================================
st.markdown("# 📈 Gaüd Trade Edge")
st.markdown(f'<div style="color:{TEXT_MUTED};margin-top:-0.6rem;margin-bottom:1rem;">'
            f'Personal Trading Intelligence</div>', unsafe_allow_html=True)

# ============================================================================
# SIDEBAR — Import + Filters
# ============================================================================
with st.sidebar:
    st.subheader("Import Data")
    st.caption("Upload any/all of the 5 export files (positions, orders, order "
               "history, balance history, activity log). Each is identified "
               "automatically by its header — order doesn't matter.")
    uploaded = st.file_uploader("Upload export CSV file(s)", type=["csv"], accept_multiple_files=True)
    if uploaded:
        if st.button("Import file(s)", type="primary"):
            files = [(f.name, f.getvalue()) for f in uploaded]
            parsed = csvparser.parse_uploaded_files(files)
            result = db.save_import(parsed)
            st.success(
                f"Added {result['added_trades']} new closed trades "
                f"({result['duplicate_trades']} already imported), "
                f"{result['added_executions']} new executions "
                f"({result['duplicate_executions']} already imported)."
            )
            if result["unknown_files"]:
                st.warning(f"{len(result['unknown_files'])} file(s) had an unrecognized format and were skipped.")
            st.rerun()

    st.divider()
    st.subheader("Filters")

    df_all = db.load_trades()
    df = df_all.copy()
    symbol = direction = strategy = setup = "All"
    date_range = None

    if not df.empty:
        min_d, max_d = df.trade_time.min().date(), df.trade_time.max().date()

        with st.expander("Adjust filters", expanded=False):
            preset = st.segmented_control(
                "Period", ["Today", "This Week", "This Month", "All Time", "Custom"],
                default="All Time", key="period_preset"
            )
            today = dt.date.today()
            if preset == "Today":
                date_range = (today, today)
            elif preset == "This Week":
                date_range = (today - dt.timedelta(days=today.weekday()), today)
            elif preset == "This Month":
                date_range = (today.replace(day=1), today)
            elif preset == "Custom":
                date_range = st.date_input("Date range", value=(min_d, max_d),
                                            min_value=min_d, max_value=max_d)
            else:  # All Time
                date_range = (min_d, max_d)

            symbols = ["All"] + sorted(df["symbol"].dropna().unique().tolist())
            symbol = st.selectbox("Instrument", symbols)
            directions = ["All"] + sorted(df["direction"].dropna().str.title().unique().tolist())
            direction = st.selectbox("Direction", directions)
            strategies = ["All"] + sorted([x for x in df["strategy"].dropna().unique() if x])
            strategy = st.selectbox("Strategy", strategies)
            setups = ["All"] + sorted([x for x in df["setup"].dropna().unique() if x])
            setup = st.selectbox("Setup", setups)

        if isinstance(date_range, tuple) and len(date_range) == 2:
            df = df[(df.trade_time.dt.date >= date_range[0]) & (df.trade_time.dt.date <= date_range[1])]
        if symbol != "All":
            df = df[df.symbol == symbol]
        if direction != "All":
            df = df[df.direction.str.title() == direction]
        if strategy != "All":
            df = df[df.strategy == strategy]
        if setup != "All":
            df = df[df.setup == setup]

        st.caption(f"**{len(df):,} trades selected**")
    else:
        st.info("Import your export files to begin.")

if df_all.empty:
    st.info("Upload your paper-trading export CSVs in the sidebar to begin. "
            "The parser recognizes balance history (realized trades), order "
            "history (fills), positions (open), and working orders — upload "
            "whichever of these files you have.")
    st.stop()

if df.empty:
    st.warning("No trades match the current filters. Adjust the filters in the sidebar.")
    st.stop()

stats = an.summary_stats(df)

# Filter summary chip, e.g. "All Time · 47 Trades · MNQ · Long"
chip_parts = [st.session_state.get("period_preset") or "All Time", f"{stats['trades']} Trades"]
if symbol != "All":
    chip_parts.append(symbol)
if direction != "All":
    chip_parts.append(direction)
if strategy != "All":
    chip_parts.append(strategy)
if setup != "All":
    chip_parts.append(setup)
st.markdown(f'<div class="gaud-filter-chip">{" · ".join(chip_parts)}</div>', unsafe_allow_html=True)

# ============================================================================
# TOP NAVIGATION (session_state-driven so CTA buttons can jump pages)
# ============================================================================
PAGES = ["Overview", "Journal", "Analytics", "Risk", "Data"]
if "page" not in st.session_state:
    st.session_state["page"] = "Overview"
st.segmented_control("Navigate", PAGES, key="page", label_visibility="collapsed")
page = st.session_state["page"]

st.write("")

# ============================================================================
# OVERVIEW
# ============================================================================
if page == "Overview":
    # ---- primary performance cards (6 only) ----
    metric_row([
        ("Net P&L", money(stats["net_pnl"]), pnl_color(stats["net_pnl"])),
        ("Win Rate", pct(stats["win_rate"]), None),
        ("Profit Factor", pf_str(stats["profit_factor"]), None),
    ], cols_per_row=3)
    metric_row([
        ("Total Trades", f"{stats['trades']}", None),
        ("Expectancy", money(stats["expectancy"]), pnl_color(stats["expectancy"])),
        ("Max Drawdown", money(stats["max_drawdown"]), LOSS),
    ], cols_per_row=3)

    # ---- compact performance summary ----
    st.markdown("##### Performance Summary")
    s1, s2, s3 = st.columns(3)
    s1.markdown(f"**Best day**  \n<span style='color:{PROFIT}'>{stats['best_day'][0]} · {money(stats['best_day'][1])}</span>", unsafe_allow_html=True)
    s1.markdown(f"**Worst day**  \n<span style='color:{LOSS}'>{stats['worst_day'][0]} · {money(stats['worst_day'][1])}</span>", unsafe_allow_html=True)
    s2.markdown(f"**Avg P&L / day**  \n{money(stats['avg_pnl_per_day'])}", unsafe_allow_html=True)
    s2.markdown(f"**Avg trades / day**  \n{stats['avg_trades_per_day']:.1f}", unsafe_allow_html=True)
    s3.markdown(f"**Avg winner**  \n<span style='color:{PROFIT}'>{money(stats['avg_win'])}</span>", unsafe_allow_html=True)
    s3.markdown(f"**Avg loser**  \n<span style='color:{LOSS}'>{money(stats['avg_loss'])}</span>", unsafe_allow_html=True)

    st.divider()

    # ---- equity curve, the centerpiece ----
    ec = an.equity_curve(df)
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=ec.trade_time, y=ec.equity, mode="lines", name="Equity",
        line=dict(color=ACCENT, width=2.5),
        fill="tozeroy", fillcolor="rgba(76,141,255,0.08)",
        hovertemplate="%{x|%b %d, %Y %H:%M}<br>Equity: $%{y:,.2f}<extra></extra>",
    ))
    fig.update_layout(xaxis_title=None, yaxis_title="Cumulative P&L ($)")
    st.plotly_chart(style_chart(fig, "Equity Curve", height=420), use_container_width=True)

    st.divider()

    # ---- what your data is telling you ----
    st.markdown("### 🧠 What Your Data Is Telling You")
    recs = an.recommendations(df)
    if len(recs) <= 1:
        st.info(recs[0] if recs else "Import more closed trades to unlock insights.")
    else:
        leak_kw = ("risk signal", "larger", "leak", "average loser")
        leak = next((r for r in recs if any(k in r.lower() for k in leak_kw)), recs[-1])
        edge = next((r for r in recs if r != leak), recs[0])
        c1, c2 = st.columns(2)
        with c1:
            with st.container(border=True):
                st.markdown("🟢 **Your Edge**")
                st.write(edge)
        with c2:
            with st.container(border=True):
                st.markdown("⚠️ **Your Biggest Leak**")
                st.write(leak)

    st.write("")
    b1, b2 = st.columns(2)
    with b1:
        if st.button("🔍 View Detailed Analytics", use_container_width=True):
            goto("Analytics")
    with b2:
        if st.button("📋 Open Trade Journal", use_container_width=True):
            goto("Journal")

# ============================================================================
# JOURNAL
# ============================================================================
elif page == "Journal":
    st.markdown("### Trade Journal")

    with st.expander("Journal instructions"):
        st.write("Strategy, Setup, Notes, and Initial risk are editable and free-text — "
                 "tag trades however makes sense to you. Initial risk lets R-multiple be "
                 "computed once you enter it. Edit cells directly in the table, then click "
                 "**Save journal tags**.")

    editable = df[[
        "id", "trade_time", "symbol", "direction", "qty", "entry_price", "exit_price",
        "pnl", "holding_minutes", "holding_minutes_status", "r_multiple",
        "strategy", "setup", "notes", "initial_risk"
    ]].copy()
    edited = st.data_editor(
        editable,
        use_container_width=True,
        hide_index=True,
        column_config={
            "id": st.column_config.NumberColumn(disabled=True),
            "trade_time": st.column_config.DatetimeColumn(disabled=True),
            "symbol": st.column_config.TextColumn(disabled=True),
            "direction": st.column_config.TextColumn(disabled=True),
            "qty": st.column_config.NumberColumn(disabled=True),
            "entry_price": st.column_config.NumberColumn(disabled=True, format="%.2f"),
            "exit_price": st.column_config.NumberColumn(disabled=True, format="%.2f"),
            "pnl": st.column_config.NumberColumn(format="$%.2f", disabled=True),
            "holding_minutes": st.column_config.NumberColumn(format="%.1f min", disabled=True),
            "holding_minutes_status": st.column_config.TextColumn(
                disabled=True, help="unavailable = no plausible matching fill was found; never guessed"),
            "r_multiple": st.column_config.NumberColumn(format="%.2fR", disabled=True),
            "initial_risk": st.column_config.NumberColumn(
                help="Enter your planned $ risk on this trade to compute R-multiple", format="$%.2f"),
        }
    )
    c1, c2 = st.columns([1, 3])
    with c1:
        if st.button("Save journal tags", type="primary", use_container_width=True):
            db.update_tags(edited)
            st.success("Saved.")
            st.rerun()
    with c2:
        st.download_button(
            "Export filtered trades as CSV",
            data=edited.to_csv(index=False).encode(),
            file_name="gaud_trade_journal.csv",
            mime="text/csv"
        )

# ============================================================================
# ANALYTICS  (Performance / Time / Instrument / Direction / Edge Discovery)
# ============================================================================
elif page == "Analytics":
    st.markdown("### Analytics")
    perf_tab, time_tab, instr_tab, dir_tab, edge_tab = st.tabs(
        ["Performance", "Time Analysis", "Instrument Analysis", "Direction Analysis", "Edge Discovery"]
    )

    # ---- Performance ----
    with perf_tab:
        metric_row([
            ("Gross Profit", money(stats["gross_profit"]), PROFIT),
            ("Gross Loss", money(-abs(stats["gross_loss"])), LOSS),
            ("Winning Trades", f"{stats['winning_trades']}", None),
            ("Losing Trades", f"{stats['losing_trades']}", None),
            ("Winning Streak", f"{stats['winning_streak']}", None),
            ("Losing Streak", f"{stats['losing_streak']}", None),
        ], cols_per_row=3)

        ec = an.equity_curve(df)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=ec.trade_time, y=ec.equity, mode="lines",
                                  line=dict(color=ACCENT, width=2), name="Equity"))
        st.plotly_chart(style_chart(fig, "Equity Curve", height=320), use_container_width=True)

        c1, c2 = st.columns(2)
        with c1:
            dd = go.Figure()
            dd.add_trace(go.Scatter(x=ec.trade_time, y=ec.drawdown, fill="tozeroy",
                                     line=dict(color=LOSS)))
            st.plotly_chart(style_chart(dd, "Drawdown Curve", height=300), use_container_width=True)
        with c2:
            dp = an.daily_pnl(df)
            st.plotly_chart(pnl_bar(dp, "trade_date", "Daily P&L"), use_container_width=True)

        st.plotly_chart(
            style_chart(
                px.histogram(df, x="pnl", nbins=30,
                             color=df.pnl.gt(0).map({True: "Profit", False: "Loss"}),
                             color_discrete_map={"Profit": PROFIT, "Loss": LOSS}),
                "Win/Loss Distribution", height=300
            ), use_container_width=True
        )

    # ---- Time Analysis ----
    with time_tab:
        c1, c2 = st.columns(2)
        with c1:
            hr = an.grouped_stats(df, "hour")
            st.plotly_chart(pnl_bar(hr, "hour", "P&L by Hour"), use_container_width=True)
        with c2:
            day = an.grouped_stats(df, "weekday")
            order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
            day["sort"] = day["weekday"].map({x: i for i, x in enumerate(order)})
            day = day.sort_values("sort")
            st.plotly_chart(pnl_bar(day, "weekday", "P&L by Day of Week"), use_container_width=True)

        tb = an.time_buckets(df)
        st.plotly_chart(
            pnl_bar(tb, "bucket", "P&L by 30-Minute Window",
                    hover_data=["trades", "win_rate", "expectancy", "avg_win", "avg_loss", "max_loss"]),
            use_container_width=True
        )

        st.markdown("##### Holding-Time Analysis")
        ht = an.holding_time_stats(df)
        if ht.empty:
            st.info("Not enough trades with a known holding time yet.")
        else:
            st.plotly_chart(pnl_bar(ht, "bucket", "P&L by Holding-Time Bucket"), use_container_width=True)
            st.dataframe(ht, use_container_width=True, hide_index=True)

    # ---- Instrument Analysis ----
    with instr_tab:
        gs = an.grouped_stats(df, "symbol")
        st.plotly_chart(pnl_bar(gs, "symbol", "P&L by Instrument"), use_container_width=True)
        st.markdown("##### Statistics by instrument")
        st.dataframe(gs, use_container_width=True, hide_index=True)

    # ---- Direction Analysis ----
    with dir_tab:
        gdir = an.grouped_stats(df, "direction")
        c1, c2 = st.columns(2)
        with c1:
            st.plotly_chart(pnl_bar(gdir, "direction", "P&L: Long vs Short"), use_container_width=True)
        with c2:
            metric_row([
                ("Long P&L", money(stats["long_pnl"]), pnl_color(stats["long_pnl"])),
                ("Long Win Rate", pct(stats["long_win_rate"]), None),
                ("Long Trades", f"{stats['long_trades']}", None),
                ("Short P&L", money(stats["short_pnl"]), pnl_color(stats["short_pnl"])),
                ("Short Win Rate", pct(stats["short_win_rate"]), None),
                ("Short Trades", f"{stats['short_trades']}", None),
            ], cols_per_row=3)
        st.dataframe(gdir, use_container_width=True, hide_index=True)

    # ---- Edge Discovery ----
    with edge_tab:
        st.markdown("#### 🔎 Find My Edge")
        st.caption("Discover the conditions where your trading performs best.")
        st.write("Gaüd Trade Edge analyzes your historical trades to identify patterns "
                 "across instrument, direction, time, day, and holding period.")

        min_trades = st.slider("Minimum sample size", 1, 20, 3)
        st.caption("Higher values require more trades before a pattern is considered.")

        best, avoid = an.what_to_trade(df, min_trades=max(min_trades, 5))
        st.markdown("##### 🟢 Best Conditions")
        if best is None:
            st.info("Not enough trades yet for a validated recommendation.")
        else:
            st.success(
                f"**{best['combination']}** — {best['value']}\n\n"
                f"Win rate: {best['win_rate']:.0%} · Expectancy: {money(best['expectancy'])} · "
                f"Sample size: {int(best['trades'])} · Confidence: {best['confidence']:.2f}"
            )

        st.markdown("##### 🔴 Conditions to Avoid")
        if avoid is None:
            st.info("Not enough trades yet for a validated recommendation.")
        else:
            st.error(
                f"**{avoid['combination']}** — {avoid['value']}\n\n"
                f"Win rate: {avoid['win_rate']:.0%} · Expectancy: {money(avoid['expectancy'])} · "
                f"Sample size: {int(avoid['trades'])} · Confidence: {avoid['confidence']:.2f}"
            )
        if best is not None or avoid is not None:
            st.caption("These are historical analytics, not guaranteed future signals.")

        st.markdown("##### 📊 Pattern Analysis")
        score = an.edge_scorecard(df, min_trades=min_trades)
        if score.empty:
            st.warning("Not enough trades for the single-factor scorecard yet.")
        else:
            st.dataframe(score, use_container_width=True, hide_index=True)

        inter = an.interaction_analysis(df, min_trades=min_trades)
        if not inter.empty:
            with st.expander("Combination analysis (instrument × direction × day, etc.)"):
                st.dataframe(inter, use_container_width=True, hide_index=True)

        st.markdown("##### ⏰ Time Analysis")
        tb = an.time_buckets(df)
        st.plotly_chart(pnl_bar(tb, "bucket", "P&L by 30-Minute Window",
                                 hover_data=["trades", "win_rate", "expectancy"]), use_container_width=True)

        st.markdown("##### ⏱ Holding Time")
        ht = an.holding_time_stats(df)
        if ht.empty:
            st.info("Not enough trades with a known holding time yet.")
        else:
            st.dataframe(ht, use_container_width=True, hide_index=True)

        st.markdown("##### All recommendations")
        for rec in an.recommendations(df):
            st.info(rec)

# ============================================================================
# RISK
# ============================================================================
elif page == "Risk":
    st.markdown("### 🛡 Risk")
    rm = an.risk_metrics(df)

    st.markdown("##### Risk Snapshot")
    metric_row([
        ("Avg Loss", money(rm["avg_loss"]), LOSS),
        ("Largest Loss", money(rm["largest_loss"]), LOSS),
        ("Max Drawdown", money(rm["max_drawdown"]), LOSS),
        ("Losing Streak", f"{rm['losing_streak']}", None),
        ("Profit Factor", pf_str(rm["profit_factor"]), None),
    ], cols_per_row=3)

    with st.expander("Additional risk statistics"):
        metric_row([
            ("Avg Winner", money(rm["avg_win"]), PROFIT),
            ("Largest Winner", money(rm["largest_win"]), PROFIT),
            ("Winning Streak", f"{rm['winning_streak']}", None),
            ("Win Rate", pct(rm["win_rate"]), None),
        ], cols_per_row=4)

    st.markdown("##### ⚠️ Risk Warnings")
    if rm["observations"]:
        for x in rm["observations"]:
            st.warning(x)
    else:
        st.info("No notable risk flags detected in the current filtered data.")

    st.markdown("##### 🛡 Suggested Guardrails")
    daily = an.daily_pnl(df)
    worst_day_loss = abs(min(daily.pnl.min(), 0)) if not daily.empty else 0
    suggested_daily_ceiling = round(worst_day_loss * 0.5, -1) if worst_day_loss else 0
    suggested_per_trade = round(abs(rm["avg_loss"]), 2) if rm["avg_loss"] else 0
    st.write(f"""
    These are analytics guardrails derived from *your* historical data, not broker rules,
    and this app does not enforce or change your position sizing:

    - **Maximum planned loss per trade:** consider anchoring near your historical average
      loser of **{money(suggested_per_trade)}**, and treat your largest loser of
      **{money(rm['largest_loss'])}** as the tail risk to actively guard against.
    - **Daily loss ceiling:** your worst historical day lost **{money(worst_day_loss)}**; a
      ceiling around **{money(suggested_daily_ceiling)}** (roughly half of that) would have
      cut that day short.
    - **Losing-streak protection:** your worst historical losing streak was
      **{rm['losing_streak']} trades in a row** — consider a rule to step away or cut size
      after a streak of similar length.
    - Reduce size when volatility or recent drawdown rises; don't increase size purely
      because of a winning streak.
    - Live execution stays disabled in Version 1 — these are read-only recommendations.
    """)

# ============================================================================
# DATA
# ============================================================================
elif page == "Data":
    st.markdown("### Data")

    with st.expander("Import History"):
        imports = db.load_import_log()
        if imports.empty:
            st.info("No import history yet.")
        else:
            st.dataframe(imports, use_container_width=True, hide_index=True)

    with st.expander("Open Positions"):
        pos = db.load_positions()
        if pos.empty:
            st.info("No open-position snapshot imported yet.")
        else:
            st.dataframe(pos, use_container_width=True, hide_index=True)

    with st.expander("Working Orders"):
        wo = db.load_working_orders()
        if wo.empty:
            st.info("No working-orders snapshot imported yet.")
        else:
            st.dataframe(wo, use_container_width=True, hide_index=True)

    with st.expander("Raw Closed Trades"):
        st.write(f"{len(df):,} closed trades match the current filters ({len(df_all):,} total stored).")
        st.dataframe(df, use_container_width=True, hide_index=True)

    with st.expander("Raw Executions"):
        execs = db.load_executions()
        st.dataframe(execs, use_container_width=True, hide_index=True)

st.write("")
st.caption("Roadmap: V1 analytics → V2 edge discovery/backtesting (MAE/MFE, R-multiple, "
           "statistical significance) → V3 broker/webhook signal engine → V4 controlled "
           "automated execution. Live execution is intentionally excluded from this version.")
