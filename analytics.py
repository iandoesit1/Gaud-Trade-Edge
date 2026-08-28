"""
Pure analytics layer. Every function takes/returns pandas objects and has no
knowledge of SQLite, Streamlit, or the CSV format — this is deliberate so the
same engine can later serve a backtester or a signal engine.

Statistical honesty rules followed throughout:
  - "confidence" is always a monotonic function of sample size, never fabricated.
  - a pattern's edge_score is expectancy scaled by that confidence, so a huge
    single winner cannot outrank a large, moderately-profitable sample.
  - nothing here invents MAE/MFE or R-multiples; those stay null until the
    trade has the underlying data (stop distance, tick-level path) to support them.
"""
import numpy as np
import pandas as pd

HOLDING_BUCKET_EDGES = [0, 1, 2, 5, 10, 20, 30, 60, np.inf]
HOLDING_BUCKET_LABELS = ["<1m", "1-2m", "2-5m", "5-10m", "10-20m", "20-30m", "30-60m", "60m+"]


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    x["pnl"] = pd.to_numeric(x["pnl"], errors="coerce").fillna(0)
    x["trade_time"] = pd.to_datetime(x["trade_time"])
    x["weekday"] = x["trade_time"].dt.day_name()
    x["hour"] = x["trade_time"].dt.hour
    x["minute"] = x["trade_time"].dt.minute
    x["minute_of_day"] = x["hour"] * 60 + x["minute"]
    x["direction"] = x["direction"].astype(str).str.title()
    x["trade_date"] = x["trade_time"].dt.date
    if "holding_minutes" in x.columns:
        x["holding_bucket"] = pd.cut(
            pd.to_numeric(x["holding_minutes"], errors="coerce"),
            bins=HOLDING_BUCKET_EDGES, labels=HOLDING_BUCKET_LABELS, right=False
        )
    return x


def max_drawdown(pnl) -> float:
    eq = pd.Series(pnl).cumsum()
    dd = eq - eq.cummax()
    return float(dd.min()) if len(dd) else 0.0


def _streaks(pnl_series: pd.Series):
    win_streak = loss_streak = cur_win = cur_loss = 0
    for v in pnl_series:
        if v > 0:
            cur_win += 1
            cur_loss = 0
        elif v < 0:
            cur_loss += 1
            cur_win = 0
        else:
            cur_win = cur_loss = 0
        win_streak = max(win_streak, cur_win)
        loss_streak = max(loss_streak, cur_loss)
    return win_streak, loss_streak


def summary_stats(df: pd.DataFrame) -> dict:
    x = _clean(df).sort_values("trade_time")
    wins, losses = x.loc[x.pnl > 0, "pnl"], x.loc[x.pnl < 0, "pnl"]
    gross_profit, gross_loss = float(wins.sum()), float(abs(losses.sum()))
    daily = x.groupby("trade_date").pnl.sum()
    n_days = max(daily.index.nunique(), 1)
    span_days = max((x.trade_time.max() - x.trade_time.min()).days, 1) if len(x) else 1
    long_x, short_x = x[x.direction == "Long"], x[x.direction == "Short"]
    win_streak, loss_streak = _streaks(x.pnl.tolist())
    hold = pd.to_numeric(x.get("holding_minutes"), errors="coerce").dropna()

    return {
        "net_pnl": float(x.pnl.sum()),
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "trades": len(x),
        "winning_trades": int((x.pnl > 0).sum()),
        "losing_trades": int((x.pnl < 0).sum()),
        "win_rate": float((x.pnl > 0).mean()) if len(x) else 0.0,
        "loss_rate": float((x.pnl < 0).mean()) if len(x) else 0.0,
        "profit_factor": (gross_profit / gross_loss) if gross_loss else float("inf"),
        "expectancy": float(x.pnl.mean()) if len(x) else 0.0,
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "largest_win": float(wins.max()) if len(wins) else 0.0,
        "largest_loss": float(losses.min()) if len(losses) else 0.0,
        "max_drawdown": max_drawdown(x.pnl),
        "avg_holding_minutes": float(hold.mean()) if len(hold) else None,
        "median_holding_minutes": float(hold.median()) if len(hold) else None,
        "winning_streak": win_streak,
        "losing_streak": loss_streak,
        "avg_trades_per_day": len(x) / span_days,
        "avg_pnl_per_day": float(daily.mean()) if len(daily) else 0.0,
        "best_day": (str(daily.idxmax()), float(daily.max())) if len(daily) else (None, 0.0),
        "worst_day": (str(daily.idxmin()), float(daily.min())) if len(daily) else (None, 0.0),
        "best_trade": float(x.pnl.max()) if len(x) else 0.0,
        "worst_trade": float(x.pnl.min()) if len(x) else 0.0,
        "long_pnl": float(long_x.pnl.sum()),
        "short_pnl": float(short_x.pnl.sum()),
        "long_win_rate": float((long_x.pnl > 0).mean()) if len(long_x) else 0.0,
        "short_win_rate": float((short_x.pnl > 0).mean()) if len(short_x) else 0.0,
        "long_trades": len(long_x),
        "short_trades": len(short_x),
    }


def equity_curve(df: pd.DataFrame) -> pd.DataFrame:
    x = _clean(df).sort_values("trade_time").copy()
    x["equity"] = x.pnl.cumsum()
    x["drawdown"] = x["equity"] - x["equity"].cummax()
    return x[["trade_time", "equity", "drawdown", "pnl"]]


def daily_pnl(df: pd.DataFrame) -> pd.DataFrame:
    x = _clean(df)
    g = x.groupby("trade_date").agg(pnl=("pnl", "sum"), trades=("pnl", "size")).reset_index()
    g["trade_date"] = pd.to_datetime(g["trade_date"])
    return g.sort_values("trade_date")


def grouped_stats(df: pd.DataFrame, col: str) -> pd.DataFrame:
    x = _clean(df)
    g = x.groupby(col, dropna=False).agg(
        trades=("pnl", "size"),
        pnl=("pnl", "sum"),
        win_rate=("pnl", lambda s: (s > 0).mean()),
        expectancy=("pnl", "mean"),
    ).reset_index()

    def _pf(r):
        sub = x[x[col].eq(r[col])]
        gp = sub.loc[sub.pnl > 0, "pnl"].sum()
        gl = abs(sub.loc[sub.pnl < 0, "pnl"].sum())
        return np.inf if gl == 0 else gp / gl

    g["profit_factor"] = g.apply(_pf, axis=1)
    return g.sort_values("pnl", ascending=False)


def holding_time_stats(df: pd.DataFrame) -> pd.DataFrame:
    x = _clean(df)
    x = x.dropna(subset=["holding_bucket"])
    if x.empty:
        return pd.DataFrame(columns=["bucket", "trades", "pnl", "win_rate", "expectancy", "profit_factor"])
    return grouped_stats(x.assign(bucket=x["holding_bucket"]), "bucket")


def time_buckets(df: pd.DataFrame) -> pd.DataFrame:
    x = _clean(df)
    x["bucket_start"] = (x["minute_of_day"] // 30) * 30
    x["bucket"] = x["bucket_start"].apply(lambda m: f"{m//60:02d}:{m%60:02d}")
    g = x.groupby(["bucket_start", "bucket"]).agg(
        trades=("pnl", "size"), pnl=("pnl", "sum"),
        win_rate=("pnl", lambda s: (s > 0).mean()),
        expectancy=("pnl", "mean"),
        avg_win=("pnl", lambda s: s[s > 0].mean() if (s > 0).any() else 0.0),
        avg_loss=("pnl", lambda s: s[s < 0].mean() if (s < 0).any() else 0.0),
        max_loss=("pnl", "min"),
    ).reset_index().sort_values("bucket_start")
    return g


def risk_metrics(df: pd.DataFrame) -> dict:
    x = _clean(df)
    s = summary_stats(x)
    obs = []
    if s["avg_win"] and abs(s["avg_loss"]) > s["avg_win"] * 2:
        ratio = abs(s["avg_loss"]) / s["avg_win"]
        obs.append(f"Your average loser is {ratio:.1f}x your average winner. A high win rate can still lose money against this ratio — risk/reward deserves priority over win rate.")
    if s["largest_loss"] and s["avg_win"] and abs(s["largest_loss"]) > s["avg_win"] * 3:
        obs.append(f"Your largest loss (${s['largest_loss']:,.2f}) is {abs(s['largest_loss'])/s['avg_win']:.1f}x your average winner. One outlier loss can erase many winning trades — check stop discipline on that trade.")
    if s["losing_streak"] >= 4:
        obs.append(f"Your worst historical losing streak reached {s['losing_streak']} trades in a row. Plan a daily loss ceiling that survives a streak at least this long.")
    if s["worst_day"][0]:
        obs.append(f"Your worst historical day was {s['worst_day'][0]}: ${s['worst_day'][1]:,.2f}. Use this as a real input when setting a daily loss limit, not a hypothetical.")
    if s["win_rate"] > 0.65 and s["net_pnl"] < 0:
        obs.append("Your win rate is high but total P&L is negative — the classic sign that losers are sized far larger than winners.")
    if s["trades"] < 30:
        obs.append("Sample size is still small. Treat every pattern below as a hypothesis, not a confirmed edge, until it survives more trades.")
    daily = daily_pnl(x)
    if len(daily) >= 5:
        vol = float(daily.pnl.std())
        obs.append(f"Daily P&L volatility (std dev) is ${vol:,.2f}. Size positions with this swing in mind, not just the average day.")
    return {
        "avg_win": s["avg_win"], "avg_loss": s["avg_loss"],
        "largest_win": s["largest_win"], "largest_loss": s["largest_loss"],
        "max_drawdown": s["max_drawdown"], "losing_streak": s["losing_streak"],
        "winning_streak": s["winning_streak"], "worst_day": s["worst_day"],
        "profit_factor": s["profit_factor"], "win_rate": s["win_rate"],
        "observations": obs,
    }


def edge_scorecard(df: pd.DataFrame, min_trades: int = 1) -> pd.DataFrame:
    """
    Single-dimension scorecard. confidence = min(1, trades/30) so a 3-trade
    hot streak cannot outrank an 80-trade, modestly-positive edge.
    """
    x = _clean(df)
    dims = [("Instrument", "symbol"), ("Direction", "direction"), ("Day", "weekday"), ("Hour", "hour")]
    if "holding_bucket" in x.columns and x["holding_bucket"].notna().any():
        dims.append(("Holding time", "holding_bucket"))
    outputs = []
    for label, col in dims:
        sub = x.dropna(subset=[col])
        if sub.empty:
            continue
        g = sub.groupby(col).agg(
            trades=("pnl", "size"), pnl=("pnl", "sum"),
            win_rate=("pnl", lambda s: (s > 0).mean()),
            expectancy=("pnl", "mean"),
        ).reset_index()
        g["dimension"] = label
        g["value"] = g[col].astype(str)
        g["confidence"] = np.minimum(1, g["trades"] / 30)
        g["edge_score"] = g["expectancy"] * g["confidence"]
        outputs.append(g[["dimension", "value", "trades", "pnl", "win_rate", "expectancy", "confidence", "edge_score"]])
    if not outputs:
        return pd.DataFrame()
    out = pd.concat(outputs, ignore_index=True)
    out = out[out.trades >= min_trades]
    return out.sort_values(["edge_score", "trades"], ascending=[False, False]).round(
        {"pnl": 2, "win_rate": 3, "expectancy": 2, "confidence": 2, "edge_score": 2}
    )


def interaction_analysis(df: pd.DataFrame, min_trades: int = 3) -> pd.DataFrame:
    """
    Two- and three-way combinations (Instrument x Direction, Direction x Hour,
    Instrument x Direction x Day, ...). Only combinations meeting min_trades
    are returned, and confidence penalizes small samples the same way the
    single-dimension scorecard does.
    """
    x = _clean(df)
    combos = [
        ("Instrument x Direction", ["symbol", "direction"]),
        ("Instrument x Day", ["symbol", "weekday"]),
        ("Direction x Day", ["direction", "weekday"]),
        ("Direction x Hour", ["direction", "hour"]),
        ("Instrument x Hour", ["symbol", "hour"]),
        ("Instrument x Direction x Day", ["symbol", "direction", "weekday"]),
    ]
    rows = []
    for label, cols in combos:
        if not all(c in x.columns for c in cols):
            continue
        g = x.groupby(cols).agg(
            trades=("pnl", "size"), pnl=("pnl", "sum"),
            win_rate=("pnl", lambda s: (s > 0).mean()),
            expectancy=("pnl", "mean"),
        ).reset_index()
        g = g[g.trades >= min_trades]
        if g.empty:
            continue
        g["combination"] = label
        g["value"] = g[cols].astype(str).agg(" | ".join, axis=1)
        g["confidence"] = np.minimum(1, g["trades"] / 30)
        g["edge_score"] = g["expectancy"] * g["confidence"]
        rows.append(g[["combination", "value", "trades", "pnl", "win_rate", "expectancy", "confidence", "edge_score"]])
    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True)
    return out.sort_values("edge_score", ascending=False).round(
        {"pnl": 2, "win_rate": 3, "expectancy": 2, "confidence": 2, "edge_score": 2}
    )


def what_to_trade(df: pd.DataFrame, min_trades: int = 5):
    """Best/avoid conditions, built only from combinations with enough sample size."""
    inter = interaction_analysis(df, min_trades=min_trades)
    if inter.empty:
        return None, None
    best = inter.sort_values("edge_score", ascending=False).iloc[0]
    avoid = inter.sort_values("edge_score", ascending=True).iloc[0]
    return best, avoid


def recommendations(df: pd.DataFrame) -> list:
    x = _clean(df)
    if len(x) < 10:
        return ["Import more closed trades before making strategy changes — the app gets more reliable as the sample grows."]
    rec = []
    s = summary_stats(x)
    gs = grouped_stats(x, "symbol")
    best_symbol, worst_symbol = gs.iloc[0], gs.iloc[-1]
    rec.append(f"Best instrument by total P&L: {best_symbol['symbol']} (${best_symbol['pnl']:,.2f} across {int(best_symbol['trades'])} trades).")
    if worst_symbol['symbol'] != best_symbol['symbol']:
        rec.append(f"Worst instrument by total P&L: {worst_symbol['symbol']} (${worst_symbol['pnl']:,.2f} across {int(worst_symbol['trades'])} trades).")
    tb = time_buckets(x)
    viable = tb[tb.trades >= 3].sort_values("expectancy", ascending=False)
    if not viable.empty:
        b = viable.iloc[0]
        rec.append(f"Strongest 30-minute window so far: {b['bucket']} — {int(b['trades'])} trades, {b['win_rate']:.0%} win rate, ${b['expectancy']:,.2f} expectancy.")
    weakest = tb[tb.trades >= 3].sort_values("expectancy").iloc[0] if (tb.trades >= 3).any() else None
    if weakest is not None and weakest['bucket'] != (viable.iloc[0]['bucket'] if not viable.empty else None):
        rec.append(f"Weakest 30-minute window so far: {weakest['bucket']} — {int(weakest['trades'])} trades, {weakest['win_rate']:.0%} win rate, ${weakest['expectancy']:,.2f} expectancy.")
    if s["long_trades"] >= 5 and s["short_trades"] >= 5:
        if s["long_pnl"] != s["short_pnl"]:
            better = "long" if s["long_pnl"] > s["short_pnl"] else "short"
            rec.append(f"You have historically done better on the {better} side: long P&L ${s['long_pnl']:,.2f} ({s['long_win_rate']:.0%} win rate) vs short P&L ${s['short_pnl']:,.2f} ({s['short_win_rate']:.0%} win rate).")
    if s["win_rate"] > 0.65 and s["net_pnl"] < 0:
        rec.append("Important risk signal: your win rate is high but total P&L is negative. That points to losses being too large relative to winners — prioritize risk management over trade frequency.")
    if s["avg_loss"] and s["avg_win"] and abs(s["avg_loss"]) > s["avg_win"]:
        rec.append(f"Your average loser (${s['avg_loss']:,.2f}) is larger than your average winner (${s['avg_win']:,.2f}), ratio {abs(s['avg_loss'])/s['avg_win']:.1f}x.")
    return rec


def data_quality_report(file_reports: list, trades_added: int, trades_dup: int,
                          execs_added: int, execs_dup: int, unknown_files: list) -> dict:
    return {
        "files_processed": len(file_reports),
        "trades_added": trades_added,
        "trades_duplicate": trades_dup,
        "executions_added": execs_added,
        "executions_duplicate": execs_dup,
        "unknown_files": unknown_files,
        "file_reports": file_reports,
    }
