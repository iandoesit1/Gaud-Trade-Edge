# Gaüd Trade Edge — V1

A local trading journal and strategy-analytics application, built around
**edge discovery** and **risk analysis** rather than just win/loss counting.

Version 1 is **analytics only**. It never places, modifies, or cancels a
real or paper order.

## What it imports

Your platform's paper-trading export isn't one clean CSV — it's up to five
separate files. The parser auto-identifies each one by its header, so you
can upload any subset, in any order:

| File | What it contains | How it's used |
|---|---|---|
| **Balance history** | `Time, Balance before, Balance after, Realized PnL (value), Realized PnL (currency), Action` | **Source of truth for closed trades.** Each "Close long/short position…" row gives the realized P&L, exit price, and the broker's own average entry price — never recomputed or fabricated by this app. |
| **Order history** | `Symbol, Side, Type, Quantity, ..., Fill price, Status, ..., Placing time, Closing time, Order ID, ...` | Every order ever placed (filled, cancelled, rejected). Used to infer holding time by matching each close to its most plausible entry fill. |
| **Positions** | Currently open, unrealized positions | Shown as a live snapshot; not counted as closed trades. |
| **Orders (working/pending)** | Currently working limit/stop/TP orders | Shown as a live snapshot. |
| **Activity log** | Free-text event stream | Cross-check only, not a primary data source. |

### Verified against your data
Parsing the sample export in this project produced **50 closed trades**,
**76% win rate**, **-$9,427.50 net P&L**, **0.82 profit factor**, and
**-$188.55 expectancy/trade** — closely matching the sanity-check figures
this app was built against (49 trades / 75.5% / -$9,627.50 / 0.82 / -$196.48;
the small difference is explained by the export containing 50 vs 49 closed
rows). This is the exact reason this tool exists: **a 76% win rate with a
negative account.**

### What's honestly reported as missing
Holding time is only filled in when a plausible matching entry fill exists
in the order-history file (`holding_minutes_status = inferred_exact_match`
or `inferred_nearest`). When no matching fill can be found — for example,
trades opened before the order-history export window begins — the field is
left `unavailable`. Nothing is guessed. MAE/MFE and R-multiple work the
same way: R-multiple only appears once you type in a planned dollar risk for
that trade in the Trades tab; MAE/MFE stay `null` in the schema until a
future version has tick-level path data to support them honestly.

## Navigation

1. **Dashboard** — Net P&L, gross profit/loss, win rate, profit factor,
   expectancy, avg/largest winner & loser, max drawdown, avg & median
   holding time, win/loss streaks, long vs. short P&L, best/worst day,
   equity curve, drawdown curve, daily P&L, P&L by instrument/direction/
   weekday/hour, win/loss distribution.
2. **Trades** — Full journal, every reconstructed trade, editable
   Strategy / Setup / Notes / Initial risk (free text — no forced tag list).
   Filter and export to CSV.
3. **Find My Edge** — Single-factor scorecard (instrument, direction, day,
   hour, holding-time bucket) and multi-factor interaction analysis
   (instrument × direction, direction × hour, instrument × direction × day,
   etc.), a 30-minute time-of-day chart, holding-time performance, and a
   "What should I trade? / What should I avoid?" panel built only from
   combinations with enough sample size.
4. **Risk Manager** — Avg/largest winner & loser, drawdown, streaks, daily
   P&L volatility, automatically generated risk observations (e.g. "your
   average loser is 3.8x your average winner"), and suggested — not
   enforced — guardrails derived from your own historical worst day and
   worst streak.
5. **Data** — Import log / data-quality report (rows in, records extracted,
   duplicates skipped, unrecognized files), latest open-positions and
   working-orders snapshots, and the raw trades/executions tables.

## Edge scoring — how "confidence" works

Every pattern (single-factor or interaction) gets:

```
confidence   = min(1, trade_count / 30)
edge_score   = expectancy * confidence
```

So 3 trades with a $2,000 average won't outrank 80 trades with a $200
average — the small sample gets its score scaled down instead of removed,
which keeps it visible but honestly ranked below better-supported patterns.
You can raise the "minimum trades to show a pattern" slider in Find My Edge
to hide thin samples entirely.

## Database

SQLite (`trading_journal.sqlite3`, created next to `app.py` on first run):

- `trades` — one row per realized close. Includes `holding_minutes` +
  `holding_minutes_status`, and reserved-but-nullable `initial_risk`,
  `r_multiple`, `mae`, `mfe`, `account` columns for later versions.
- `executions` — every order-history row (filled/cancelled/rejected),
  deduplicated on `(order_id, execution_time, status)`.
- `positions_snapshot` / `working_orders_snapshot` — timestamped snapshots
  each time you import a positions/orders file.
- `imports` — one row per file per import, the basis of the Data-quality view.
- `strategies` / `setups` — reserved for a future tag-autocomplete list.

Trades are deduplicated on a hash of `(file, time, symbol, qty, exit price,
P&L)`, so re-importing the same export (or an overlapping export window)
never double-counts a trade.

## Architecture

Deliberately kept in separate layers so a future backtester/signal engine
never has to touch the UI, and a future execution engine never has to touch
analytics:

```
parser.py     — bytes in, plain Python dicts out. No SQL, no Streamlit.
database.py   — SQLite schema + CRUD. No analytics, no UI.
analytics.py  — pandas in, pandas/dict out. No SQL, no UI, nothing fabricated.
app.py        — Streamlit UI. Wires the three layers together.
```

## Run it

1. Install Python 3.11+.
2. Open a terminal in this folder.
3. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
4. Start the app:
   ```
   streamlit run app.py
   ```
5. Open the local address Streamlit prints (usually `http://localhost:8501`).
6. In the sidebar, upload your export CSV file(s) and click **Import file(s)**.
   A `sample_data/` folder with your original export is included if you want
   to re-test the import.

## Roadmap

- **V1 (this version):** journal + analytics, no execution.
- **V2:** MAE/MFE from tick-level data, exact holding time, volatility
  regime/session detection, statistical confidence intervals, bootstrap
  testing, walk-forward validation, backtesting.
- **V3:** signal engine — turn *validated* patterns into machine-readable
  rules, still not connected to any broker.
- **V4:** controlled automated execution with hard position/loss/drawdown
  limits, a kill switch, duplicate-order protection, and an audit log —
  paper-trading mode first.

Live execution is intentionally excluded from this version, and the
analytics engine (`analytics.py`) has no knowledge of orders, brokers, or
execution — that separation is by design so it stays that way until you
explicitly build V4.
