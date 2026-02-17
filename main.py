"""
sauceBot v0.2 — Main Entry Point

Usage:
  py main.py                # Run continuously (scan + trade every 5 min)
  py main.py --once         # Run one cycle and exit
  py main.py --scan         # Scan only, no trading (v0.1 mode)
  py main.py --test         # Test API connections + auth
  py main.py --stats        # Show performance stats
  py main.py --all          # Show all markets in output
  py main.py --edge 15      # Override minimum edge %

Trading modes (set in .env):
  TRADING_MODE=scan         # Just show opportunities
  TRADING_MODE=paper        # Log simulated trades (no real money)
  TRADING_MODE=live         # Place real trades (requires funded account)

🤖 sauceBot by the sauce team
"""

import sys
import time
import argparse
from datetime import datetime

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

import config
from scanner import Scanner
from trader import Trader


def print_banner(console: Console):
    mode_colors = {"scan": "blue", "paper": "yellow", "live": "green"}
    mode_color = mode_colors.get(config.TRADING_MODE, "white")

    banner = Text()
    banner.append("🤖 sauceBot", style="bold cyan")
    banner.append(" v0.2 ", style="dim")
    banner.append("— Auto-Trader\n", style="white")
    banner.append(f"Mode: ", style="dim")
    banner.append(f"{config.TRADING_MODE.upper()}", style=f"bold {mode_color}")
    banner.append(f" | Edge: {config.MIN_EDGE_PERCENT}%+ scan, {config.MIN_TRADE_EDGE_PERCENT}%+ trade", style="dim")
    banner.append(f"\nKelly: {config.KELLY_FRACTION:.0%}", style="dim")
    banner.append(f" | Max bet: ${config.MAX_BET_CENTS / 100:.0f}", style="dim")
    banner.append(f" | Max positions: {config.MAX_OPEN_POSITIONS}", style="dim")
    banner.append(f" | Env: {config.KALSHI_ENV}", style="dim yellow")

    console.print(Panel(banner, border_style="cyan"))


def test_connections(console: Console):
    console.print("\n[bold]🔌 Testing connections...[/bold]\n")

    from kalshi_client import KalshiClient
    from noaa_client import NOAAClient
    from auth import KalshiAuth
    from db import Database

    # Kalshi public
    console.print("  Testing Kalshi public API...", style="dim")
    try:
        client = KalshiClient()
        markets = client.get_markets(status="open", limit=1)
        if "markets" in markets:
            console.print("  ✅ Kalshi public API: OK", style="green")
        else:
            console.print("  ⚠️  Kalshi: No data returned", style="yellow")
    except Exception as e:
        console.print(f"  ❌ Kalshi: {e}", style="red")
        return False

    # Kalshi auth
    console.print("  Testing Kalshi authentication...", style="dim")
    auth = KalshiAuth()
    if auth.is_authenticated():
        balance = auth.get_balance()
        if "balance" in balance:
            console.print(f"  ✅ Kalshi auth: OK — Balance: ${balance['balance'] / 100:.2f}", style="green")
        else:
            console.print("  ⚠️  Auth loaded but balance failed", style="yellow")
    else:
        if config.TRADING_MODE == "scan":
            console.print("  ℹ️  Not authenticated (OK for scan mode)", style="dim")
        else:
            console.print("  ⚠️  Not authenticated — see .env.example for setup", style="yellow")

    # NOAA
    console.print("  Testing NOAA API...", style="dim")
    try:
        noaa = NOAAClient()
        forecast = noaa.get_high_temp_forecast("NY")
        if forecast:
            console.print(f"  ✅ NOAA: OK — NYC: {forecast['temp']}°{forecast['unit']}", style="green")
        else:
            console.print("  ⚠️  NOAA: No forecast data", style="yellow")
    except Exception as e:
        console.print(f"  ❌ NOAA: {e}", style="red")
        return False

    # Database
    db = Database()
    stats = db.get_performance_summary()
    console.print(f"  ✅ Database: OK — {stats['total_trades']} trades logged", style="green")

    console.print("\n[green]All systems go![/green]\n")
    return True


def run_cycle(scanner, trader):
    opportunities = scanner.scan()
    if config.TRADING_MODE != "scan":
        return trader.execute_trades(opportunities)
    return []


def run_continuous(scanner, trader, console):
    interval = config.SCAN_INTERVAL_SECONDS
    console.print(f"\n[bold]🔄 Running every {interval // 60} min in {config.TRADING_MODE.upper()} mode.[/bold]")
    console.print("[dim]Press Ctrl+C to stop.[/dim]\n")

    if config.TRADING_MODE != "scan":
        trader.show_balance()

    scan_count = 0
    total_trades = 0

    try:
        while True:
            scan_count += 1
            console.rule(f"[dim]Cycle #{scan_count} — {datetime.now().strftime('%I:%M:%S %p')}[/dim]")
            trades = run_cycle(scanner, trader)
            total_trades += len(trades)
            console.print(f"\n  [dim]Next in {interval // 60} min | Scans: {scan_count} | Trades: {total_trades}[/dim]\n")
            time.sleep(interval)
    except KeyboardInterrupt:
        console.print(f"\n\n[yellow]Stopped. {scan_count} scans, {total_trades} trades.[/yellow]")
        if config.TRADING_MODE != "scan":
            trader.show_performance()


def show_stats(console):
    from db import Database
    from rich.table import Table

    db = Database()
    stats = db.get_performance_summary()

    if stats["total_trades"] == 0:
        console.print("\n[dim]No trades yet. Run the bot first![/dim]\n")
        return

    pnl = stats["total_pnl_cents"] / 100
    pnl_color = "green" if pnl >= 0 else "red"

    console.print(Panel(
        f"Total trades: {stats['total_trades']}\n"
        f"Win rate: {stats['win_rate']}% ({stats['wins']}W / {stats['losses']}L)\n"
        f"Total wagered: ${stats['total_wagered_cents'] / 100:.2f}\n"
        f"P&L: [{pnl_color}]${pnl:+.2f}[/{pnl_color}]",
        title="📊 sauceBot Performance",
        border_style="cyan",
    ))

    recent = db.get_recent_trades(10)
    if recent:
        table = Table(title="Recent Trades", border_style="dim")
        table.add_column("Time", style="dim")
        table.add_column("Market", style="white")
        table.add_column("Side", justify="center")
        table.add_column("Cost", justify="right", style="yellow")
        table.add_column("Edge", justify="right")
        table.add_column("Mode", style="dim")

        for t in recent:
            side_emoji = "🟢" if t["side"] == "yes" else "🔴"
            table.add_row(
                t["timestamp"][:16].replace("T", " "),
                t["subtitle"] or t["ticker"],
                f"{side_emoji} {t['side'].upper()}",
                f"${t['total_cost_cents'] / 100:.2f}",
                f"{t['edge']:+.1f}%",
                t["mode"],
            )
        console.print(table)


def main():
    parser = argparse.ArgumentParser(description="sauceBot v0.2 — Kalshi Auto-Trader")
    parser.add_argument("--once", action="store_true", help="One cycle then exit")
    parser.add_argument("--scan", action="store_true", help="Scan only (no trading)")
    parser.add_argument("--test", action="store_true", help="Test connections")
    parser.add_argument("--stats", action="store_true", help="Performance stats")
    parser.add_argument("--all", action="store_true", help="Show all markets")
    parser.add_argument("--edge", type=float, help="Min edge %%")
    parser.add_argument("--mode", choices=["scan", "paper", "live"], help="Trading mode")

    args = parser.parse_args()
    console = Console()
    print_banner(console)

    if args.all:
        config.SHOW_ALL_MARKETS = True
    if args.edge:
        config.MIN_EDGE_PERCENT = args.edge
    if args.scan:
        config.TRADING_MODE = "scan"
    if args.mode:
        config.TRADING_MODE = args.mode

    if args.stats:
        show_stats(console)
        return

    if args.test:
        test_connections(console)
        return

    scanner = Scanner()
    trader = Trader()

    # Live mode safety warning
    if config.TRADING_MODE == "live":
        console.print(Panel(
            "[bold red]⚠️  LIVE TRADING MODE[/bold red]\n"
            "Real money will be used. Ctrl+C within 5 seconds to cancel...",
            border_style="red",
        ))
        try:
            time.sleep(5)
        except KeyboardInterrupt:
            console.print("\n[yellow]Cancelled.[/yellow]")
            return

    if args.once:
        run_cycle(scanner, trader)
        if config.TRADING_MODE != "scan":
            trader.show_performance()
    else:
        if not test_connections(console):
            console.print("[red]Fix connection issues first.[/red]")
            sys.exit(1)
        run_continuous(scanner, trader, console)


if __name__ == "__main__":
    main()
