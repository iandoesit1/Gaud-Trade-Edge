"""
SQLite database layer for Gaüd Trade Edge.

Kept deliberately separate from parser.py (data extraction) and analytics.py
(pure computation) so each layer can be tested/extended independently, and so
a future execution engine never has to touch this module directly.
"""
from __future__ import annotations
import sqlite3
from pathlib import Path
import pandas as pd

DB = Path("trading_journal.sqlite3")


def get_conn():
    con = sqlite3.connect(DB)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db():
    with get_conn() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
            filename TEXT,
            file_type TEXT,
            rows_in_file INTEGER,
            records_extracted INTEGER,
            notes TEXT
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_time TEXT,
            symbol TEXT,
            symbol_raw TEXT,
            direction TEXT,             -- 'long' | 'short'
            qty REAL,
            entry_price REAL,
            exit_price REAL,
            pnl REAL NOT NULL,          -- realized P&L exactly as reported by the broker export
            point_value REAL,
            holding_minutes REAL,
            holding_minutes_status TEXT,  -- 'unavailable' | 'inferred_exact_match' | 'inferred_nearest'
            initial_risk REAL,          -- user-entered planned $ risk, for future R-multiple analysis
            r_multiple REAL,            -- computed once initial_risk is provided
            mae REAL,                   -- reserved for V2 (Maximum Adverse Excursion) - never fabricated
            mfe REAL,                   -- reserved for V2 (Maximum Favorable Excursion) - never fabricated
            account TEXT,               -- reserved for multi-account support
            strategy TEXT,
            setup TEXT,
            notes TEXT,
            source TEXT,
            source_key TEXT UNIQUE
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS executions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            execution_time TEXT,
            placing_time TEXT,
            symbol TEXT,
            symbol_raw TEXT,
            side TEXT,
            order_type TEXT,
            qty REAL,
            price REAL,
            status TEXT,
            commission REAL,
            order_id TEXT,
            source TEXT,
            UNIQUE(order_id, execution_time, status)
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS positions_snapshot (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_at TEXT DEFAULT CURRENT_TIMESTAMP,
            symbol TEXT, symbol_raw TEXT, side TEXT, qty REAL,
            avg_fill_price REAL, last_price REAL, unrealized_pnl REAL,
            take_profit REAL, stop_loss REAL, source TEXT
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS working_orders_snapshot (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_at TEXT DEFAULT CURRENT_TIMESTAMP,
            symbol TEXT, symbol_raw TEXT, side TEXT, order_type TEXT, qty REAL,
            limit_price REAL, stop_price REAL, take_profit REAL, stop_loss REAL,
            status TEXT, placing_time TEXT, order_id TEXT, source TEXT
        )""")
        # Reserved for future versions (kept empty in V1, per the roadmap of
        # separating analytics from a future signal/execution engine).
        con.execute("""CREATE TABLE IF NOT EXISTS strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE)""")
        con.execute("""CREATE TABLE IF NOT EXISTS setups (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE)""")


def save_import(parsed) -> dict:
    """parsed: parser.ParseResult"""
    added_trades = dup_trades = added_execs = dup_execs = 0
    with get_conn() as con:
        for t in parsed.trades:
            try:
                con.execute("""
                INSERT INTO trades
                (trade_time,symbol,symbol_raw,direction,qty,entry_price,exit_price,pnl,
                 point_value,holding_minutes,holding_minutes_status,strategy,setup,notes,
                 source,source_key)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    t["trade_time"], t["symbol"], t.get("symbol_raw"), t["direction"], t["qty"],
                    t["entry_price"], t["exit_price"], t["pnl"], t["point_value"],
                    t["holding_minutes"], t.get("holding_minutes_status", "unavailable"),
                    "", "", "", t["source"], t["source_key"]
                ))
                added_trades += 1
            except sqlite3.IntegrityError:
                dup_trades += 1
        for e in parsed.executions:
            try:
                con.execute("""
                INSERT INTO executions
                (execution_time,placing_time,symbol,symbol_raw,side,order_type,qty,price,
                 status,commission,order_id,source)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    e["execution_time"], e.get("placing_time"), e["symbol"], e.get("symbol_raw"),
                    e["side"], e["order_type"], e["qty"], e["price"], e["status"],
                    e.get("commission", 0.0), e["order_id"], e["source"]
                ))
                added_execs += 1
            except sqlite3.IntegrityError:
                dup_execs += 1
        for p in parsed.positions:
            con.execute("""
            INSERT INTO positions_snapshot
            (symbol,symbol_raw,side,qty,avg_fill_price,last_price,unrealized_pnl,
             take_profit,stop_loss,source) VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (p["symbol"], p.get("symbol_raw"), p["side"], p["qty"], p["avg_fill_price"],
                  p["last_price"], p["unrealized_pnl"], p.get("take_profit"), p.get("stop_loss"),
                  p["source"]))
        for w in parsed.working_orders:
            con.execute("""
            INSERT INTO working_orders_snapshot
            (symbol,symbol_raw,side,order_type,qty,limit_price,stop_price,take_profit,
             stop_loss,status,placing_time,order_id,source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (w["symbol"], w.get("symbol_raw"), w["side"], w["order_type"], w["qty"],
                  w.get("limit_price"), w.get("stop_price"), w.get("take_profit"), w.get("stop_loss"),
                  w["status"], w["placing_time"], w["order_id"], w["source"]))
        for rep in parsed.file_reports:
            con.execute("""
            INSERT INTO imports (filename,file_type,rows_in_file,records_extracted,notes)
            VALUES (?,?,?,?,?)
            """, (
                rep.get("file"), rep.get("type"), rep.get("rows"),
                rep.get("closed_trades_found") or rep.get("executions_found") or
                rep.get("open_positions") or rep.get("working_orders") or 0,
                str({k: v for k, v in rep.items() if k not in ("file", "type", "rows")})
            ))
    return {"added_trades": added_trades, "duplicate_trades": dup_trades,
            "added_executions": added_execs, "duplicate_executions": dup_execs,
            "unknown_files": parsed.unknown_files}


def load_trades() -> pd.DataFrame:
    with get_conn() as con:
        df = pd.read_sql_query("SELECT * FROM trades ORDER BY trade_time", con)
    if not df.empty:
        df["trade_time"] = pd.to_datetime(df["trade_time"])
    return df


def load_executions() -> pd.DataFrame:
    with get_conn() as con:
        return pd.read_sql_query("SELECT * FROM executions ORDER BY execution_time", con)


def load_positions() -> pd.DataFrame:
    with get_conn() as con:
        return pd.read_sql_query("""
            SELECT * FROM positions_snapshot
            WHERE snapshot_at = (SELECT MAX(snapshot_at) FROM positions_snapshot)
        """, con)


def load_working_orders() -> pd.DataFrame:
    with get_conn() as con:
        return pd.read_sql_query("""
            SELECT * FROM working_orders_snapshot
            WHERE snapshot_at = (SELECT MAX(snapshot_at) FROM working_orders_snapshot)
        """, con)


def load_import_log() -> pd.DataFrame:
    with get_conn() as con:
        return pd.read_sql_query("SELECT * FROM imports ORDER BY imported_at DESC", con)


def update_tags(df: pd.DataFrame):
    if df.empty:
        return
    with get_conn() as con:
        for _, r in df.iterrows():
            con.execute("""
            UPDATE trades SET strategy=?, setup=?, notes=?, initial_risk=? WHERE id=?
            """, (
                r.get("strategy", "") or "", r.get("setup", "") or "", r.get("notes", "") or "",
                r.get("initial_risk"), int(r["id"])
            ))
            initial_risk = r.get("initial_risk")
            if initial_risk not in (None, "", 0) and pd.notna(initial_risk):
                con.execute("""
                UPDATE trades SET r_multiple = pnl / ABS(?) WHERE id=? AND ? != 0
                """, (initial_risk, int(r["id"]), initial_risk))
