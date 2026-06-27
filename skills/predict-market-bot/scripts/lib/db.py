import sqlite3
import json
import os
from datetime import datetime, date
from typing import Optional
from .models import Trade, Prediction, PerformanceSnapshot

DB_PATH = os.path.join(os.path.dirname(__file__), '../../data/trades.db')


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            market_id TEXT NOT NULL,
            market_title TEXT NOT NULL,
            direction TEXT NOT NULL,
            contracts REAL NOT NULL,
            entry_price REAL NOT NULL,
            predicted_prob REAL NOT NULL,
            market_prob REAL NOT NULL,
            edge REAL NOT NULL,
            kelly_fraction REAL NOT NULL,
            position_size_usd REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            outcome TEXT,
            exit_price REAL,
            pnl REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            closed_at TIMESTAMP,
            notes TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id TEXT NOT NULL,
            platform TEXT NOT NULL,
            market_title TEXT NOT NULL,
            predicted_prob REAL NOT NULL,
            market_prob REAL NOT NULL,
            edge REAL NOT NULL,
            confidence TEXT NOT NULL,
            reasoning TEXT,
            key_factors TEXT,
            risks TEXT,
            brier_score REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS failure_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_id INTEGER,
            failure_type TEXT NOT NULL,
            lesson TEXT NOT NULL,
            market_title TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (trade_id) REFERENCES trades(id)
        );

        CREATE TABLE IF NOT EXISTS performance_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bankroll REAL NOT NULL,
            total_trades INTEGER NOT NULL,
            open_trades INTEGER NOT NULL,
            win_rate REAL NOT NULL,
            sharpe_ratio REAL NOT NULL,
            max_drawdown REAL NOT NULL,
            profit_factor REAL NOT NULL,
            brier_score REAL NOT NULL,
            total_pnl REAL NOT NULL,
            daily_pnl REAL NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS scanned_markets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id TEXT NOT NULL,
            platform TEXT NOT NULL,
            title TEXT NOT NULL,
            yes_price REAL,
            volume REAL,
            days_to_expiry REAL,
            flagged INTEGER DEFAULT 0,
            flag_reason TEXT,
            scanned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS ai_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            stage TEXT NOT NULL,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cost_usd REAL,
            date TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()
    conn.close()


def save_trade(trade: Trade) -> int:
    conn = get_conn()
    cur = conn.execute("""
        INSERT INTO trades (platform, market_id, market_title, direction,
            contracts, entry_price, predicted_prob, market_prob, edge,
            kelly_fraction, position_size_usd, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (trade.platform, trade.market_id, trade.market_title, trade.direction,
          trade.contracts, trade.entry_price, trade.predicted_prob,
          trade.market_prob, trade.edge, trade.kelly_fraction,
          trade.position_size_usd, trade.status, trade.notes))
    trade_id = cur.lastrowid
    conn.commit()
    conn.close()
    return trade_id


def close_trade(trade_id: int, exit_price: float, outcome: str):
    pnl = None
    conn = get_conn()
    row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    if row:
        if outcome == 'won':
            pnl = (1.0 - row['entry_price']) * row['contracts']
        else:
            pnl = -row['entry_price'] * row['contracts']
        conn.execute("""
            UPDATE trades SET status='closed', outcome=?, exit_price=?,
                pnl=?, closed_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, (outcome, exit_price, pnl, trade_id))
        conn.commit()
    conn.close()
    return pnl


def get_open_trades():
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM trades WHERE status='open' ORDER BY created_at DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_recent_trades(limit=50):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM trades ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_prediction(pred: Prediction):
    conn = get_conn()
    conn.execute("""
        INSERT INTO predictions (market_id, platform, market_title, predicted_prob,
            market_prob, edge, confidence, reasoning, key_factors, risks)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (pred.market_id, pred.platform, pred.market_title, pred.predicted_prob,
          pred.market_prob, pred.edge, pred.confidence, pred.reasoning,
          json.dumps(pred.key_factors), json.dumps(pred.risks)))
    conn.commit()
    conn.close()


def log_failure(trade_id: int, failure_type: str, lesson: str, market_title: str = ""):
    conn = get_conn()
    conn.execute("""
        INSERT INTO failure_log (trade_id, failure_type, lesson, market_title)
        VALUES (?, ?, ?, ?)
    """, (trade_id, failure_type, lesson, market_title))
    conn.commit()
    conn.close()


def get_failures(limit=20):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM failure_log ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_performance(snap: PerformanceSnapshot):
    conn = get_conn()
    conn.execute("""
        INSERT INTO performance_snapshots (bankroll, total_trades, open_trades,
            win_rate, sharpe_ratio, max_drawdown, profit_factor, brier_score,
            total_pnl, daily_pnl)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (snap.bankroll, snap.total_trades, snap.open_trades, snap.win_rate,
          snap.sharpe_ratio, snap.max_drawdown, snap.profit_factor,
          snap.brier_score, snap.total_pnl, snap.daily_pnl))
    conn.commit()
    conn.close()


def get_performance_history(limit=100):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM performance_snapshots ORDER BY timestamp DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_bankroll(initial: float) -> float:
    conn = get_conn()
    row = conn.execute(
        "SELECT SUM(pnl) as total_pnl FROM trades WHERE status='closed'"
    ).fetchone()
    conn.close()
    total_pnl = row['total_pnl'] or 0.0
    return initial + total_pnl


def get_daily_pnl() -> float:
    conn = get_conn()
    row = conn.execute("""
        SELECT SUM(pnl) as daily_pnl FROM trades
        WHERE status='closed' AND date(closed_at) = date('now')
    """).fetchone()
    conn.close()
    return row['daily_pnl'] or 0.0


def log_ai_usage(stage: str, input_tokens: int, output_tokens: int):
    cost = (input_tokens * 3.0 + output_tokens * 15.0) / 1_000_000
    conn = get_conn()
    conn.execute("""
        INSERT INTO ai_usage (stage, input_tokens, output_tokens, cost_usd, date)
        VALUES (?, ?, ?, ?, ?)
    """, (stage, input_tokens, output_tokens, cost, date.today().isoformat()))
    conn.commit()
    conn.close()
    return cost


def get_daily_ai_cost() -> float:
    conn = get_conn()
    row = conn.execute(
        "SELECT SUM(cost_usd) as total FROM ai_usage WHERE date = ?",
        (date.today().isoformat(),)
    ).fetchone()
    conn.close()
    return row['total'] or 0.0


def save_scanned_market(market_id, platform, title, yes_price, volume,
                        days_to_expiry, flagged=False, flag_reason=""):
    conn = get_conn()
    conn.execute("""
        INSERT INTO scanned_markets (market_id, platform, title, yes_price,
            volume, days_to_expiry, flagged, flag_reason)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (market_id, platform, title, yes_price, volume, days_to_expiry,
          1 if flagged else 0, flag_reason))
    conn.commit()
    conn.close()


def get_stats():
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM trades WHERE status='closed'").fetchone()[0]
    wins = conn.execute(
        "SELECT COUNT(*) FROM trades WHERE status='closed' AND outcome='won'"
    ).fetchone()[0]
    total_pnl = conn.execute(
        "SELECT SUM(pnl) FROM trades WHERE status='closed'"
    ).fetchone()[0] or 0.0
    gross_profit = conn.execute(
        "SELECT SUM(pnl) FROM trades WHERE status='closed' AND pnl > 0"
    ).fetchone()[0] or 0.0
    gross_loss = abs(conn.execute(
        "SELECT SUM(pnl) FROM trades WHERE status='closed' AND pnl < 0"
    ).fetchone()[0] or 0.0)
    open_count = conn.execute(
        "SELECT COUNT(*) FROM trades WHERE status='open'"
    ).fetchone()[0]
    conn.close()

    win_rate = wins / total if total > 0 else 0.0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0.0

    return {
        'total_trades': total,
        'wins': wins,
        'losses': total - wins,
        'open_trades': open_count,
        'win_rate': win_rate,
        'total_pnl': total_pnl,
        'gross_profit': gross_profit,
        'gross_loss': gross_loss,
        'profit_factor': profit_factor,
    }
