"""
sauceBot v0.2 — Database (SQLite)
Logs all trades, tracks P&L, enforces daily limits.
"""

import sqlite3
import os
from datetime import datetime, timezone, timedelta
import config


class Database:
    """SQLite database for trade logging and risk tracking."""

    def __init__(self, db_path: str = None):
        os.makedirs(config.DATA_DIR, exist_ok=True)
        self.db_path = db_path or f"{config.DATA_DIR}/saucebot.db"
        self._init_db()

    def _init_db(self):
        """Create tables if they don't exist."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    series TEXT,
                    city TEXT,
                    subtitle TEXT,
                    side TEXT NOT NULL,          -- "yes" or "no"
                    action TEXT NOT NULL,        -- "buy" or "sell"
                    price_cents INTEGER NOT NULL,
                    count INTEGER NOT NULL,
                    total_cost_cents INTEGER NOT NULL,
                    kalshi_order_id TEXT,
                    client_order_id TEXT,
                    kalshi_prob REAL,
                    noaa_prob REAL,
                    edge REAL,
                    kelly_fraction REAL,
                    status TEXT DEFAULT 'placed',  -- placed, filled, canceled, settled
                    result TEXT,                    -- "win", "loss", or NULL
                    pnl_cents INTEGER DEFAULT 0,
                    mode TEXT NOT NULL              -- "paper" or "live"
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS daily_stats (
                    date TEXT PRIMARY KEY,
                    trades_placed INTEGER DEFAULT 0,
                    trades_won INTEGER DEFAULT 0,
                    trades_lost INTEGER DEFAULT 0,
                    total_wagered_cents INTEGER DEFAULT 0,
                    total_pnl_cents INTEGER DEFAULT 0
                )
            """)
            conn.commit()

    def log_trade(self, trade: dict) -> int:
        """
        Log a trade to the database.
        Returns the trade ID.
        """
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                INSERT INTO trades (
                    timestamp, ticker, series, city, subtitle,
                    side, action, price_cents, count, total_cost_cents,
                    kalshi_order_id, client_order_id,
                    kalshi_prob, noaa_prob, edge, kelly_fraction,
                    status, mode
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                trade.get("timestamp", datetime.now(timezone.utc).isoformat()),
                trade["ticker"],
                trade.get("series", ""),
                trade.get("city", ""),
                trade.get("subtitle", ""),
                trade["side"],
                trade.get("action", "buy"),
                trade["price_cents"],
                trade["count"],
                trade["total_cost_cents"],
                trade.get("kalshi_order_id", ""),
                trade.get("client_order_id", ""),
                trade.get("kalshi_prob", 0),
                trade.get("noaa_prob", 0),
                trade.get("edge", 0),
                trade.get("kelly_fraction", 0),
                trade.get("status", "placed"),
                trade.get("mode", config.TRADING_MODE),
            ))
            conn.commit()
            return cursor.lastrowid

    def get_today_stats(self) -> dict:
        """Get today's trading stats for risk management."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("""
                SELECT
                    COUNT(*) as trades_placed,
                    COALESCE(SUM(total_cost_cents), 0) as total_wagered,
                    COALESCE(SUM(CASE WHEN pnl_cents < 0 THEN pnl_cents ELSE 0 END), 0) as total_loss
                FROM trades
                WHERE DATE(timestamp) = ?
            """, (today,)).fetchone()

        return {
            "trades_placed": row[0],
            "total_wagered_cents": row[1],
            "total_loss_cents": abs(row[2]),
        }

    def get_open_position_count(self) -> int:
        """Count currently open (unsettled) positions."""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("""
                SELECT COUNT(*) FROM trades
                WHERE status IN ('placed', 'filled')
            """).fetchone()
        return row[0]

    def get_recent_trades(self, limit: int = 20) -> list:
        """Get most recent trades."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT * FROM trades ORDER BY id DESC LIMIT ?
            """, (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get_performance_summary(self) -> dict:
        """Overall performance stats."""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("""
                SELECT
                    COUNT(*) as total_trades,
                    SUM(CASE WHEN result = 'win' THEN 1 ELSE 0 END) as wins,
                    SUM(CASE WHEN result = 'loss' THEN 1 ELSE 0 END) as losses,
                    COALESCE(SUM(total_cost_cents), 0) as total_wagered,
                    COALESCE(SUM(pnl_cents), 0) as total_pnl
                FROM trades
            """).fetchone()

        total = row[0]
        wins = row[1] or 0
        losses = row[2] or 0

        return {
            "total_trades": total,
            "wins": wins,
            "losses": losses,
            "win_rate": round(wins / max(total, 1) * 100, 1),
            "total_wagered_cents": row[3],
            "total_pnl_cents": row[4],
        }


if __name__ == "__main__":
    from rich.console import Console
    console = Console()

    db = Database()
    stats = db.get_performance_summary()
    console.print(f"\n[bold]📊 sauceBot Database Stats[/bold]")
    console.print(f"  Total trades: {stats['total_trades']}")
    console.print(f"  Win rate: {stats['win_rate']}%")
    console.print(f"  Total P&L: ${stats['total_pnl_cents'] / 100:.2f}")
