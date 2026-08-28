"""
CSV parsing layer for Gaüd Trade Edge.

This platform's "paper trading" export is not one merged CSV — it is up to
five separate files, each with its own clean header:

  1. Balance history   -> Time, Balance before, Balance after,
                           Realized PnL (value), Realized PnL (currency), Action
                           This is the SOURCE OF TRUTH for realized/closed trades.
                           The "Action" column contains a sentence such as:
                           "Close short position for symbol CME_MINI:MNQ1! at
                            price 29203.25 for 25 units. Position AVG Price was
                            29207.250000, currency: USD, rate: 1.000000,
                            point value: 2.000000"
  2. Order history      -> Symbol, Side, Type, Quantity, Limit price, Stop price,
                           Fill price, Status, Commission, Placing time,
                           Closing time, Order ID, Level ID, Leverage, Margin
                           Every order ever placed (Filled/Cancelled/Rejected).
  3. Activity log       -> Time, Text   (free-text event stream, used only for
                           cross-checking / data-quality, not as a primary source)
  4. Positions          -> currently OPEN positions (unrealized, not closed trades)
  5. Orders (working)   -> currently WORKING/pending orders

We never fabricate P&L, entry price, or exit price. Realized P&L and exit
price always come from the balance-history row itself. Entry price is the
"Position AVG Price" TradingView/broker already computed for us, which is
also not fabricated by us. Holding time is inferred by matching the closing
event to the most plausible preceding opening fill in the order-history file,
and is explicitly marked as inferred.
"""
from __future__ import annotations
import io
import re
import hashlib
from dataclasses import dataclass, field
import pandas as pd

CLOSE_RE = re.compile(
    r"Close (long|short) position for symbol ([^\s]+) at price ([\d.]+) "
    r"for ([\d.]+) units\. Position AVG Price was ([\d.]+).*?"
    r"point value:\s*([\d.]+)",
    re.IGNORECASE,
)

# Header signatures used to identify which of the 5 export files we were given.
BALANCE_HISTORY_COLS = {"Time", "Balance before", "Balance after", "Realized PnL (value)", "Action"}
ORDER_HISTORY_COLS = {"Symbol", "Side", "Type", "Quantity", "Fill price", "Status", "Commission", "Placing time", "Closing time"}
WORKING_ORDERS_COLS = {"Symbol", "Side", "Type", "Quantity", "Take profit", "Stop loss", "Instruction", "Status", "Placing time"}
POSITIONS_COLS = {"Symbol", "Side", "Quantity", "Avg fill price", "Unrealized PnL (value)", "Market value"}
ACTIVITY_LOG_COLS = {"Time", "Text"}


def clean_symbol(raw: str) -> str:
    """CME_MINI:MNQ1! -> MNQ (a readable base symbol for grouping/UI)."""
    if not isinstance(raw, str):
        return str(raw)
    part = raw.split(":")[-1]
    m = re.match(r"^([A-Za-z]+)", part)
    return m.group(1).upper() if m else part


def _sniff_file_type(df: pd.DataFrame) -> str:
    cols = set(df.columns)
    if BALANCE_HISTORY_COLS.issubset(cols):
        return "balance_history"
    if ORDER_HISTORY_COLS.issubset(cols) and "Closing time" in cols and "Take profit" not in cols:
        return "order_history"
    if WORKING_ORDERS_COLS.issubset(cols):
        return "working_orders"
    if POSITIONS_COLS.issubset(cols):
        return "positions"
    if ACTIVITY_LOG_COLS.issubset(cols) and len(cols) == 2:
        return "activity_log"
    return "unknown"


def _read_csv_bytes(raw: bytes) -> pd.DataFrame:
    text = raw.decode("utf-8-sig", errors="replace")
    return pd.read_csv(io.StringIO(text))


@dataclass
class ParseResult:
    trades: list = field(default_factory=list)
    executions: list = field(default_factory=list)
    positions: list = field(default_factory=list)
    working_orders: list = field(default_factory=list)
    file_reports: list = field(default_factory=list)   # data-quality info per file
    unknown_files: list = field(default_factory=list)


def _parse_balance_history(df: pd.DataFrame, filename: str, report: dict) -> list:
    trades = []
    ignored = 0
    for row_num, row in df.iterrows():
        action = str(row.get("Action", ""))
        if not action.lower().startswith("close"):
            ignored += 1
            continue
        m = CLOSE_RE.search(action)
        if not m:
            ignored += 1
            continue
        direction, symbol_raw, exit_price, qty, avg_price, point_value = m.groups()
        try:
            pnl = float(row["Realized PnL (value)"])
            trade_time = pd.to_datetime(row["Time"])
        except Exception:
            ignored += 1
            continue
        exit_price, qty, avg_price, point_value = map(float, (exit_price, qty, avg_price, point_value))
        symbol = clean_symbol(symbol_raw)
        key_src = f"{filename}|{row['Time']}|{symbol_raw}|{qty}|{exit_price}|{pnl}"
        source_key = hashlib.sha1(key_src.encode()).hexdigest()
        trades.append({
            "trade_time": trade_time.isoformat(sep=" "),
            "symbol": symbol,
            "symbol_raw": symbol_raw,
            "direction": direction.lower(),
            "qty": qty,
            "entry_price": avg_price,      # from broker's own AVG price, not fabricated
            "exit_price": exit_price,
            "pnl": pnl,                    # realized P&L as reported, not recomputed
            "point_value": point_value,
            "holding_minutes": None,       # filled in later, marked inferred
            "holding_minutes_status": "unavailable",
            "source": filename,
            "source_key": source_key,
        })
    report.update({"file": filename, "type": "balance_history", "rows": len(df),
                    "closed_trades_found": len(trades), "ignored_rows": ignored})
    return trades


def _parse_order_history(df: pd.DataFrame, filename: str, report: dict) -> list:
    execs = []
    errors = 0
    for row_num, row in df.iterrows():
        try:
            symbol_raw = row["Symbol"]
            side = str(row["Side"])
            order_type = str(row["Type"])
            qty = float(row["Quantity"]) if pd.notna(row["Quantity"]) else None
            fill_price = float(row["Fill price"]) if pd.notna(row.get("Fill price")) else None
            status = str(row["Status"])
            closing_time = row.get("Closing time")
            placing_time = row.get("Placing time")
            exec_time = closing_time if pd.notna(closing_time) and str(closing_time).strip() else placing_time
            commission = float(row["Commission"]) if pd.notna(row.get("Commission")) else 0.0
            order_id = str(row.get("Order ID", ""))
        except Exception:
            errors += 1
            continue
        execs.append({
            "execution_time": pd.to_datetime(exec_time).isoformat(sep=" ") if pd.notna(exec_time) else None,
            "placing_time": pd.to_datetime(placing_time).isoformat(sep=" ") if pd.notna(placing_time) else None,
            "symbol": clean_symbol(symbol_raw),
            "symbol_raw": symbol_raw,
            "side": side,
            "order_type": order_type,
            "qty": qty,
            "price": fill_price,
            "status": status,
            "commission": commission,
            "order_id": order_id,
            "source": filename,
        })
    report.update({"file": filename, "type": "order_history", "rows": len(df),
                    "executions_found": len(execs), "parse_errors": errors,
                    "filled": int((df["Status"] == "Filled").sum()) if "Status" in df else None,
                    "cancelled": int((df["Status"] == "Cancelled").sum()) if "Status" in df else None,
                    "rejected": int((df["Status"] == "Rejected").sum()) if "Status" in df else None})
    return execs


def _parse_positions(df: pd.DataFrame, filename: str, report: dict) -> list:
    out = []
    for _, row in df.iterrows():
        out.append({
            "symbol": clean_symbol(row.get("Symbol")),
            "symbol_raw": row.get("Symbol"),
            "side": row.get("Side"),
            "qty": row.get("Quantity"),
            "avg_fill_price": row.get("Avg fill price"),
            "last_price": row.get("Last price"),
            "unrealized_pnl": row.get("Unrealized PnL (value)"),
            "take_profit": row.get("Take profit"),
            "stop_loss": row.get("Stop loss"),
            "source": filename,
        })
    report.update({"file": filename, "type": "positions", "rows": len(df), "open_positions": len(out)})
    return out


def _parse_working_orders(df: pd.DataFrame, filename: str, report: dict) -> list:
    out = []
    for _, row in df.iterrows():
        out.append({
            "symbol": clean_symbol(row.get("Symbol")),
            "symbol_raw": row.get("Symbol"),
            "side": row.get("Side"),
            "order_type": row.get("Type"),
            "qty": row.get("Quantity"),
            "limit_price": row.get("Limit price"),
            "stop_price": row.get("Stop price"),
            "take_profit": row.get("Take profit"),
            "stop_loss": row.get("Stop loss"),
            "status": row.get("Status"),
            "placing_time": row.get("Placing time"),
            "order_id": str(row.get("Order ID", "")),
            "source": filename,
        })
    report.update({"file": filename, "type": "working_orders", "rows": len(df), "working_orders": len(out)})
    return out


def _match_holding_times(trades: list, executions: list) -> None:
    """
    Infer holding time by pairing each realized close with the most plausible
    preceding entry fill on the same symbol: same side-as-entry, same quantity,
    price equal to the broker-reported AVG entry price (within 1 cent), and the
    latest such fill strictly before the close. If no exact qty+price match is
    found, this falls back to the nearest preceding opposite-direction fill and
    is marked as a lower-confidence inference. If nothing plausible exists, the
    field is left as "unavailable" rather than guessed.
    """
    fills = [e for e in executions if str(e["status"]).lower() == "filled" and e["price"] is not None]
    for e in fills:
        e["_t"] = pd.to_datetime(e["execution_time"]) if e["execution_time"] else None

    for t in trades:
        tt = pd.to_datetime(t["trade_time"])
        entry_side = "buy" if t["direction"] == "long" else "sell"
        candidates = [
            e for e in fills
            if e["symbol"] == t["symbol"] and e["_t"] is not None and e["_t"] < tt
            and str(e["side"]).lower() == entry_side
        ]
        if not candidates:
            continue
        exact = [
            e for e in candidates
            if e["qty"] == t["qty"] and abs((e["price"] or 0) - t["entry_price"]) < 0.01
        ]
        pool, status = (exact, "inferred_exact_match") if exact else (candidates, "inferred_nearest")
        best = max(pool, key=lambda e: e["_t"])
        t["holding_minutes"] = round((tt - best["_t"]).total_seconds() / 60, 2)
        t["holding_minutes_status"] = status


def parse_uploaded_files(files: list) -> ParseResult:
    """
    files: list of (filename, raw_bytes) tuples. Any subset/combination of the
    5 export types is accepted; each file is auto-identified by its header.
    """
    result = ParseResult()
    for filename, raw in files:
        try:
            df = _read_csv_bytes(raw)
        except Exception as ex:
            result.unknown_files.append({"file": filename, "error": str(ex)})
            continue
        ftype = _sniff_file_type(df)
        report = {}
        if ftype == "balance_history":
            result.trades.extend(_parse_balance_history(df, filename, report))
        elif ftype == "order_history":
            result.executions.extend(_parse_order_history(df, filename, report))
        elif ftype == "positions":
            result.positions.extend(_parse_positions(df, filename, report))
        elif ftype == "working_orders":
            result.working_orders.extend(_parse_working_orders(df, filename, report))
        elif ftype == "activity_log":
            report = {"file": filename, "type": "activity_log", "rows": len(df),
                      "note": "Used for cross-checking only; not a primary data source."}
        else:
            result.unknown_files.append({"file": filename, "columns": list(df.columns)})
            continue
        result.file_reports.append(report)

    _match_holding_times(result.trades, result.executions)
    return result
