import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import database as db
import parser as csvparser
import analytics as an

st.set_page_config(page_title="Gaüd Trade Edge", page_icon="📈", layout="wide")

st.markdown("""
<style>
[data-testid="stMetricValue"] { font-size: 1.4rem; }
div.block-container { padding-top: 1.5rem; }
</style>
""", unsafe_allow_html=True)

db.init_db()

st.title("📈 Gaüd Trade Edge")
st.caption("Personal trading journal + precision strategy analytics. "
           "Version 1 is analytics only — it never places live trades.")

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("Import")
    st.caption("Upload any/all of the 5 export files (positions, orders, "
               "order history, balance history, activity log). Each file is "
               "identified automatically by its header — order doesn't matter.")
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
    st.header("Filters")
    df_all = db.load_trades()
    df = df_all.copy()
    if not df.empty:
        min_d, max_d = df.trade_time.min().date(), df.trade_time.max().date()
        date_range = st.date_input("Date range", value=(min_d, max_d), min_value=min_d, max_value=max_d)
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
    else:
        st.info("Import your export files to begin.")

if df_all.empty:
    st.info("Upload your paper-trading export CSVs in the sidebar to begin. "
            "The parser recognizes balance history (realized trades), order "
            "history (fills), positions (open), and working orders — upload "
            "whichever of these files you have.")
    st.stop()

if df.empty:
    st.warning("No trades match the current filters.")
    st.stop()

stats = an.summary_stats(df)
tabs = st.tabs(["Dashboard", "Trades", "Find My Edge", "Risk Manager", "Data"])

# ------------------------------------------------------------------ dashboard
with tabs[0]:
    st.subheader("Performance overview")
    row1 = st.columns(6)
    for c, (label, value) in zip(row1, [
        ("Net P&L", f"${stats['net_pnl']:,.2f}"),
        ("Gross profit", f"${stats['gross_profit']:,.2f}"),
        ("Gross loss", f"-${stats['gross_loss']:,.2f}"),
        ("Trades", f"{stats['trades']}"),
        ("Win rate", f"{stats['win_rate']:.1%}"),
        ("Profit factor", f"{stats['profit_factor']:.2f}" if stats['profit_factor'] != float('inf') else "∞"),
    ]):
        c.metric(label, value)
    row2 = st.columns(6)
    for c, (label, value) in zip(row2, [
        ("Expectancy", f"${stats['expectancy']:,.2f}"),
        ("Avg winner", f"${stats['avg_win']:,.2f}"),
        ("Avg loser", f"${stats['avg_loss']:,.2f}"),
        ("Largest winner", f"${stats['largest_win']:,.2f}"),
        ("Largest loser", f"${stats['largest_loss']:,.2f}"),
        ("Max drawdown", f"${stats['max_drawdown']:,.2f}"),
    ]):
        c.metric(label, value)
    row3 = st.columns(6)
    avg_hold = f"{stats['avg_holding_minutes']:.1f} min" if stats['avg_holding_minutes'] is not None else "n/a"
    med_hold = f"{stats['median_holding_minutes']:.1f} min" if stats['median_holding_minutes'] is not None else "n/a"
    for c, (label, value) in zip(row3, [
        ("Avg holding time", avg_hold),
        ("Median holding time", med_hold),
        ("Winning streak", f"{stats['winning_streak']}"),
        ("Losing streak", f"{stats['losing_streak']}"),
        ("Long P&L", f"${stats['long_pnl']:,.2f}"),
        ("Short P&L", f"${stats['short_pnl']:,.2f}"),
    ]):
        c.metric(label, value)

    st.caption(
        f"Best day: {stats['best_day'][0]} (${stats['best_day'][1]:,.2f}) · "
        f"Worst day: {stats['worst_day'][0]} (${stats['worst_day'][1]:,.2f}) · "
        f"Best trade: ${stats['best_trade']:,.2f} · Worst trade: ${stats['worst_trade']:,.2f} · "
        f"Avg trades/day: {stats['avg_trades_per_day']:.1f} · Avg P&L/day: ${stats['avg_pnl_per_day']:,.2f}"
    )

    ec = an.equity_curve(df)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=ec.trade_time, y=ec.equity, mode="lines", name="Equity", line=dict(color="#3ddc97")))
    fig.update_layout(title="Equity curve", template="plotly_dark", height=350)
    st.plotly_chart(fig, use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        dd = go.Figure()
        dd.add_trace(go.Scatter(x=ec.trade_time, y=ec.drawdown, fill="tozeroy", line=dict(color="#e5484d")))
        dd.update_layout(title="Drawdown curve", template="plotly_dark", height=320)
        st.plotly_chart(dd, use_container_width=True)
    with c2:
        dp = an.daily_pnl(df)
        st.plotly_chart(
            px.bar(dp, x="trade_date", y="pnl", title="Daily P&L", template="plotly_dark",
                   color=dp.pnl.gt(0).map({True: "Profit", False: "Loss"}),
                   color_discrete_map={"Profit": "#3ddc97", "Loss": "#e5484d"}).update_layout(height=320),
            use_container_width=True
        )

    c3, c4 = st.columns(2)
    with c3:
        gs = an.grouped_stats(df, "symbol")
        st.plotly_chart(
            px.bar(gs, x="symbol", y="pnl", title="P&L by instrument", template="plotly_dark",
                   color=gs.pnl.gt(0).map({True: "Profit", False: "Loss"}),
                   color_discrete_map={"Profit": "#3ddc97", "Loss": "#e5484d"}).update_layout(height=320),
            use_container_width=True
        )
    with c4:
        gdir = an.grouped_stats(df, "direction")
        st.plotly_chart(
            px.bar(gdir, x="direction", y="pnl", title="P&L by direction (long/short)", template="plotly_dark",
                   color=gdir.pnl.gt(0).map({True: "Profit", False: "Loss"}),
                   color_discrete_map={"Profit": "#3ddc97", "Loss": "#e5484d"}).update_layout(height=320),
            use_container_width=True
        )

    c5, c6 = st.columns(2)
    with c5:
        day = an.grouped_stats(df, "weekday")
        order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        day["sort"] = day["weekday"].map({x: i for i, x in enumerate(order)})
        day = day.sort_values("sort")
        st.plotly_chart(
            px.bar(day, x="weekday", y="pnl", title="P&L by day of week", template="plotly_dark").update_layout(height=320),
            use_container_width=True
        )
    with c6:
        hr = an.grouped_stats(df, "hour")
        st.plotly_chart(
            px.bar(hr, x="hour", y="pnl", title="P&L by hour", template="plotly_dark").update_layout(height=320),
            use_container_width=True
        )

    st.plotly_chart(
        px.histogram(df, x="pnl", nbins=30, title="Win/loss distribution", template="plotly_dark",
                     color=df.pnl.gt(0).map({True: "Profit", False: "Loss"}),
                     color_discrete_map={"Profit": "#3ddc97", "Loss": "#e5484d"}).update_layout(height=320),
        use_container_width=True
    )

# ------------------------------------------------------------------ trades journal
with tabs[1]:
    st.subheader("Trade journal")
    st.caption("Strategy, Setup, Notes, and Initial risk are editable and free-text — "
               "tag trades however makes sense to you. Initial risk lets R-multiple be computed once you enter it.")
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
            "holding_minutes_status": st.column_config.TextColumn(disabled=True, help="unavailable = no plausible matching fill was found; never guessed"),
            "r_multiple": st.column_config.NumberColumn(format="%.2fR", disabled=True),
            "initial_risk": st.column_config.NumberColumn(help="Enter your planned $ risk on this trade to compute R-multiple", format="$%.2f"),
        }
    )
    c1, c2 = st.columns([1, 5])
    with c1:
        if st.button("Save journal tags", type="primary"):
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

# ------------------------------------------------------------------ find my edge
with tabs[2]:
    st.subheader("🔎 Find My Edge")
    st.write("Ranks combinations of instrument, direction, time, day and holding time. "
             "A pattern only scores highly when it has both positive expectancy *and* "
             "enough trades — confidence is scaled by sample size, so a single lucky "
             "trade cannot outrank a real edge.")

    min_trades = st.slider("Minimum trades to show a pattern", 1, 20, 3)

    st.markdown("### Single-factor scorecard")
    score = an.edge_scorecard(df, min_trades=min_trades)
    if score.empty:
        st.warning("Not enough trades for the edge scorecard yet.")
    else:
        st.dataframe(score, use_container_width=True, hide_index=True)

    st.markdown("### Interaction analysis (combinations)")
    st.caption("Instrument × Direction, Direction × Hour, Instrument × Direction × Day, and more — "
               "only combinations with enough observations are shown.")
    inter = an.interaction_analysis(df, min_trades=min_trades)
    if inter.empty:
        st.warning("Not enough trades yet for reliable combination analysis.")
    else:
        st.dataframe(inter, use_container_width=True, hide_index=True)

    st.markdown("### Time-of-day analysis")
    tb = an.time_buckets(df)
    st.plotly_chart(
        px.bar(tb, x="bucket", y="pnl", hover_data=["trades", "win_rate", "expectancy", "avg_win", "avg_loss", "max_loss"],
               title="P&L by 30-minute window", template="plotly_dark",
               color=tb.pnl.gt(0).map({True: "Profit", False: "Loss"}),
               color_discrete_map={"Profit": "#3ddc97", "Loss": "#e5484d"}),
        use_container_width=True
    )

    st.markdown("### Holding-time analysis")
    ht = an.holding_time_stats(df)
    if ht.empty:
        st.info("Not enough trades with a known holding time yet.")
    else:
        st.dataframe(ht, use_container_width=True, hide_index=True)
        st.plotly_chart(
            px.bar(ht, x="bucket", y="pnl", title="P&L by holding-time bucket", template="plotly_dark",
                   color=ht.pnl.gt(0).map({True: "Profit", False: "Loss"}),
                   color_discrete_map={"Profit": "#3ddc97", "Loss": "#e5484d"}),
            use_container_width=True
        )

    st.markdown("### What should I trade?")
    best, avoid = an.what_to_trade(df, min_trades=max(min_trades, 5))
    if best is None:
        st.info("Not enough trades yet for a validated best/avoid recommendation.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            st.success(
                f"**BEST CONDITIONS** — {best['combination']}\n\n"
                f"{best['value']}\n\n"
                f"Win rate: {best['win_rate']:.0%} · Expectancy: ${best['expectancy']:,.2f} · "
                f"Sample size: {int(best['trades'])} · Confidence: {best['confidence']:.2f}"
            )
        with c2:
            st.error(
                f"**AVOID CONDITIONS** — {avoid['combination']}\n\n"
                f"{avoid['value']}\n\n"
                f"Win rate: {avoid['win_rate']:.0%} · Expectancy: ${avoid['expectancy']:,.2f} · "
                f"Sample size: {int(avoid['trades'])} · Confidence: {avoid['confidence']:.2f}"
            )
        st.caption("These are historical analytics, not guaranteed future signals.")

    st.markdown("### What the data is telling you")
    for rec in an.recommendations(df):
        st.info(rec)

# ------------------------------------------------------------------ risk manager
with tabs[3]:
    st.subheader("🛡️ Risk Manager")
    rm = an.risk_metrics(df)
    cols = st.columns(5)
    for c, (k, v) in zip(cols, [
        ("Avg winner", rm["avg_win"]), ("Avg loser", rm["avg_loss"]),
        ("Largest winner", rm["largest_win"]), ("Largest loser", rm["largest_loss"]),
        ("Max drawdown", rm["max_drawdown"]),
    ]):
        c.metric(k, f"${v:,.2f}")
    cols2 = st.columns(4)
    for c, (k, v) in zip(cols2, [
        ("Win rate", f"{rm['win_rate']:.1%}"),
        ("Profit factor", f"{rm['profit_factor']:.2f}" if rm['profit_factor'] != float('inf') else "∞"),
        ("Longest losing streak", f"{rm['losing_streak']}"),
        ("Longest winning streak", f"{rm['winning_streak']}"),
    ]):
        c.metric(k, v)

    st.markdown("### Risk observations")
    if rm["observations"]:
        for x in rm["observations"]:
            st.warning(x)
    else:
        st.info("No notable risk flags detected in the current filtered data.")

    st.markdown("### Suggested risk guardrails")
    daily = an.daily_pnl(df)
    worst_day_loss = abs(min(daily.pnl.min(), 0)) if not daily.empty else 0
    suggested_daily_ceiling = round(worst_day_loss * 0.5, -1) if worst_day_loss else 0
    suggested_per_trade = round(abs(rm["avg_loss"]), 2) if rm["avg_loss"] else 0
    st.write(f"""
    These are analytics guardrails derived from *your* historical data, not broker rules,
    and this app does not enforce or change your position sizing:

    - **Maximum planned loss per trade:** consider anchoring near your historical average
      loser of **${suggested_per_trade:,.2f}**, and treat your largest loser of
      **${rm['largest_loss']:,.2f}** as the tail risk to actively guard against.
    - **Daily loss ceiling:** your worst historical day lost **${worst_day_loss:,.2f}**; a
      ceiling around **${suggested_daily_ceiling:,.2f}** (roughly half of that) would have
      cut that day short.
    - **Losing-streak protection:** your worst historical losing streak was
      **{rm['losing_streak']} trades in a row** — consider a rule to step away or cut size
      after a streak of similar length.
    - Reduce size when volatility or recent drawdown rises; don't increase size purely
      because of a winning streak.
    - Live execution stays disabled in Version 1 — these are read-only recommendations.
    """)

# ------------------------------------------------------------------ data
with tabs[4]:
    st.subheader("Data quality")
    imports = db.load_import_log()
    if not imports.empty:
        st.dataframe(imports, use_container_width=True, hide_index=True)
    else:
        st.info("No import history yet.")

    st.subheader("Open positions (latest snapshot)")
    pos = db.load_positions()
    if pos.empty:
        st.info("No open-position snapshot imported yet.")
    else:
        st.dataframe(pos, use_container_width=True, hide_index=True)

    st.subheader("Working / pending orders (latest snapshot)")
    wo = db.load_working_orders()
    if wo.empty:
        st.info("No working-orders snapshot imported yet.")
    else:
        st.dataframe(wo, use_container_width=True, hide_index=True)

    st.subheader("Raw closed trades")
    st.write(f"{len(df):,} closed trades match the current filters ({len(df_all):,} total stored).")
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.subheader("Raw executions (fills, cancels, rejects)")
    execs = db.load_executions()
    st.dataframe(execs, use_container_width=True, hide_index=True)

st.caption("Roadmap: V1 analytics → V2 edge discovery/backtesting (MAE/MFE, R-multiple, "
           "statistical significance) → V3 broker/webhook signal engine → V4 controlled "
           "automated execution. Live execution is intentionally excluded from this version.")
