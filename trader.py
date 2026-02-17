"""
sauceBot v0.2 — Auto-Trader
Places trades on Kalshi based on scanner opportunities.
Uses Kelly Criterion for position sizing and enforces risk limits.
"""

import uuid
import math
from datetime import datetime, timezone

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

import config
from auth import KalshiAuth
from db import Database


class Trader:
    """Auto-trades on Kalshi based on scanner opportunities."""

    def __init__(self):
        self.auth = KalshiAuth()
        self.db = Database()
        self.console = Console()
        self.mode = config.TRADING_MODE  # "scan", "paper", "live"

    # ============================================
    # KELLY CRITERION
    # ============================================

    def kelly_size(self, edge_pct: float, win_prob: float, price_cents: int) -> dict:
        """
        Calculate optimal bet size using Kelly Criterion.

        Kelly formula: f* = (bp - q) / b
        where:
          b = odds (payout / risk)
          p = probability of winning
          q = 1 - p

        We use fractional Kelly (quarter Kelly by default) for safety.

        Returns: {"contracts": int, "total_cost_cents": int, "kelly_raw": float}
        """
        if price_cents <= 0 or price_cents >= 100:
            return {"contracts": 0, "total_cost_cents": 0, "kelly_raw": 0}

        # Win probability (our estimate, not market's)
        p = win_prob / 100.0
        q = 1 - p

        # Odds: if we buy YES at 30¢, we win 70¢ if correct → b = 70/30
        risk = price_cents  # what we pay
        reward = 100 - price_cents  # what we win if correct

        if risk == 0:
            return {"contracts": 0, "total_cost_cents": 0, "kelly_raw": 0}

        b = reward / risk

        # Kelly fraction
        kelly_raw = (b * p - q) / b
        kelly_raw = max(kelly_raw, 0)  # Never negative

        # Apply fractional Kelly
        kelly_adj = kelly_raw * config.KELLY_FRACTION

        # Calculate bet size in cents
        bet_cents = int(config.BANKROLL_CENTS * kelly_adj)

        # Apply min/max limits
        bet_cents = max(bet_cents, 0)
        bet_cents = min(bet_cents, config.MAX_BET_CENTS)

        if bet_cents < config.MIN_BET_CENTS:
            return {"contracts": 0, "total_cost_cents": 0, "kelly_raw": kelly_raw}

        # How many contracts can we buy?
        contracts = bet_cents // price_cents
        contracts = max(contracts, 1) if bet_cents >= config.MIN_BET_CENTS else 0
        total_cost = contracts * price_cents

        return {
            "contracts": contracts,
            "total_cost_cents": total_cost,
            "kelly_raw": round(kelly_raw, 4),
            "kelly_adj": round(kelly_adj, 4),
            "price_cents": price_cents,
        }

    # ============================================
    # RISK CHECKS
    # ============================================

    def check_risk_limits(self) -> dict:
        """
        Check all risk limits before allowing a trade.
        Returns {"ok": True/False, "reason": "why not"}
        """
        today_stats = self.db.get_today_stats()
        open_positions = self.db.get_open_position_count()

        # Check daily loss limit
        if today_stats["total_loss_cents"] >= config.MAX_DAILY_LOSS_CENTS:
            return {
                "ok": False,
                "reason": f"Daily loss limit hit: ${today_stats['total_loss_cents'] / 100:.2f} "
                          f"(max ${config.MAX_DAILY_LOSS_CENTS / 100:.2f})",
            }

        # Check max open positions
        if open_positions >= config.MAX_OPEN_POSITIONS:
            return {
                "ok": False,
                "reason": f"Max open positions reached: {open_positions}/{config.MAX_OPEN_POSITIONS}",
            }

        return {"ok": True, "reason": ""}

    # ============================================
    # TRADE EXECUTION
    # ============================================

    def execute_trades(self, opportunities: list) -> list:
        """
        Take scanner opportunities and execute trades.
        Respects risk limits and position sizing.

        Returns list of executed trade dicts.
        """
        if not opportunities:
            return []

        if self.mode == "scan":
            return []  # Scan mode doesn't trade

        # Filter to only trade-worthy opportunities
        tradeable = [
            opp for opp in opportunities
            if opp["abs_edge"] >= config.MIN_TRADE_EDGE_PERCENT
        ]

        if not tradeable:
            self.console.print(
                f"  [dim]No opportunities above trade threshold ({config.MIN_TRADE_EDGE_PERCENT}%)[/dim]"
            )
            return []

        # Sort by edge, biggest first
        tradeable.sort(key=lambda x: x["abs_edge"], reverse=True)

        executed = []

        for opp in tradeable:
            # Risk check before each trade
            risk = self.check_risk_limits()
            if not risk["ok"]:
                self.console.print(f"  [yellow]⚠ Risk limit: {risk['reason']}[/yellow]")
                break

            trade = self._execute_one_trade(opp)
            if trade:
                executed.append(trade)

        # Display results
        if executed:
            self._display_executed_trades(executed)

        return executed

    def _execute_one_trade(self, opp: dict) -> dict:
        """Execute a single trade based on an opportunity."""

        # Determine side and price
        if opp["edge"] > 0:
            side = "yes"
            price_cents = int(opp["yes_ask"]) if opp.get("yes_ask", 0) > 0 else int(opp["kalshi_prob"])
            win_prob = opp["noaa_prob"]
        else:
            side = "no"
            # Buying NO at (100 - yes_bid) cents
            yes_bid = opp.get("yes_bid", 0) or int(opp["kalshi_prob"])
            price_cents = 100 - int(yes_bid)
            win_prob = 100 - opp["noaa_prob"]

        # Sanity check price
        if price_cents <= 0 or price_cents >= 99:
            return None

        # Kelly sizing
        sizing = self.kelly_size(opp["abs_edge"], win_prob, price_cents)

        if sizing["contracts"] == 0:
            self.console.print(
                f"  [dim]Skip {opp['ticker']}: Kelly says don't bet (edge too small vs price)[/dim]"
            )
            return None

        # Build trade record
        client_order_id = str(uuid.uuid4())
        trade = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ticker": opp["ticker"],
            "series": opp.get("city_code", ""),
            "city": opp.get("city", ""),
            "subtitle": opp["subtitle"],
            "side": side,
            "action": "buy",
            "price_cents": price_cents,
            "count": sizing["contracts"],
            "total_cost_cents": sizing["total_cost_cents"],
            "client_order_id": client_order_id,
            "kalshi_prob": opp["kalshi_prob"],
            "noaa_prob": opp["noaa_prob"],
            "edge": opp["edge"],
            "kelly_fraction": sizing["kelly_adj"],
            "mode": self.mode,
            "url": opp.get("url", ""),
        }

        # Place the trade (or simulate it)
        if self.mode == "live":
            result = self._place_live_order(trade)
            trade["kalshi_order_id"] = result.get("order_id", "")
            trade["status"] = "placed" if "order_id" in result else "failed"
        elif self.mode == "paper":
            trade["kalshi_order_id"] = f"PAPER-{client_order_id[:8]}"
            trade["status"] = "paper"

        # Log to database
        self.db.log_trade(trade)

        return trade

    def _place_live_order(self, trade: dict) -> dict:
        """Actually place an order on Kalshi via API."""

        if not self.auth.is_authenticated():
            self.console.print("  [red]❌ Cannot trade: not authenticated[/red]")
            return {"error": "not authenticated"}

        order_data = {
            "ticker": trade["ticker"],
            "action": "buy",
            "side": trade["side"],
            "count": trade["count"],
            "type": "limit",
            "client_order_id": trade["client_order_id"],
        }

        # Set price based on side
        if trade["side"] == "yes":
            order_data["yes_price"] = trade["price_cents"]
        else:
            order_data["no_price"] = trade["price_cents"]

        self.console.print(
            f"  🚀 Placing LIVE order: {trade['side'].upper()} {trade['count']}x "
            f"{trade['ticker']} @ {trade['price_cents']}¢"
        )

        result = self.auth.post("/portfolio/orders", order_data)

        if "order" in result:
            order = result["order"]
            self.console.print(
                f"  [green]✅ Order placed! ID: {order.get('order_id', 'unknown')}[/green]"
            )
            return {"order_id": order.get("order_id", "")}
        else:
            self.console.print(f"  [red]❌ Order failed: {result}[/red]")
            return result

    # ============================================
    # DISPLAY
    # ============================================

    def _display_executed_trades(self, trades: list):
        """Show what trades were placed."""
        mode_label = "📝 PAPER" if self.mode == "paper" else "🚀 LIVE"

        table = Table(
            title=f"{mode_label} TRADES EXECUTED",
            title_style="bold green" if self.mode == "live" else "bold yellow",
            border_style="green" if self.mode == "live" else "yellow",
        )
        table.add_column("Market", style="white")
        table.add_column("Side", justify="center")
        table.add_column("Contracts", justify="right", style="cyan")
        table.add_column("Price", justify="right")
        table.add_column("Cost", justify="right", style="yellow")
        table.add_column("Edge", justify="right", style="green")
        table.add_column("Kelly", justify="right", style="dim")

        total_cost = 0
        for t in trades:
            side_emoji = "🟢 YES" if t["side"] == "yes" else "🔴 NO"
            cost_dollars = t["total_cost_cents"] / 100
            total_cost += t["total_cost_cents"]

            table.add_row(
                t["subtitle"],
                side_emoji,
                str(t["count"]),
                f"{t['price_cents']}¢",
                f"${cost_dollars:.2f}",
                f"{t['edge']:+.1f}%",
                f"{t['kelly_fraction']:.1%}",
            )

        self.console.print(table)
        self.console.print(
            f"  💰 Total deployed: ${total_cost / 100:.2f} across {len(trades)} trades\n"
        )

    def show_balance(self):
        """Display current Kalshi balance."""
        if not self.auth.is_authenticated():
            self.console.print("  [dim]Balance: N/A (not authenticated)[/dim]")
            return

        balance = self.auth.get_balance()
        if "balance" in balance:
            self.console.print(f"  💰 Kalshi balance: ${balance['balance'] / 100:.2f}")
        else:
            self.console.print(f"  [dim]Could not fetch balance[/dim]")

    def show_performance(self):
        """Display overall performance stats."""
        stats = self.db.get_performance_summary()

        if stats["total_trades"] == 0:
            self.console.print("  [dim]No trades yet.[/dim]")
            return

        pnl = stats["total_pnl_cents"] / 100
        pnl_color = "green" if pnl >= 0 else "red"

        self.console.print(
            Panel(
                f"Total trades: {stats['total_trades']}\n"
                f"Win rate: {stats['win_rate']}% ({stats['wins']}W / {stats['losses']}L)\n"
                f"Total wagered: ${stats['total_wagered_cents'] / 100:.2f}\n"
                f"P&L: [{pnl_color}]${pnl:+.2f}[/{pnl_color}]",
                title="📊 Performance",
                border_style="cyan",
            )
        )


if __name__ == "__main__":
    trader = Trader()
    trader.show_balance()
    trader.show_performance()
