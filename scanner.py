"""
sauceBot — Mother Bot (Scanner)
Loads strategies dynamically and scans Kalshi markets using each one.
Strategies provide probability estimates, this engine handles the rest.
"""

import json
import os
import importlib
from datetime import datetime, timezone
from typing import Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel

import config
from kalshi_client import KalshiClient


class Scanner:
    """
    Mother bot: loads strategies, pulls markets, runs estimates, finds edges.
    """

    def __init__(self):
        self.console = Console()
        self.kalshi = KalshiClient()
        self.strategies = []
        self._load_strategies()

    # ============================================
    # STRATEGY LOADING
    # ============================================

    def _load_strategies(self):
        """Dynamically load all enabled strategies from config."""
        for path in config.ENABLED_STRATEGIES:
            try:
                # "strategies.weather.WeatherStrategy" → module="strategies.weather", cls="WeatherStrategy"
                module_path, class_name = path.rsplit(".", 1)
                module = importlib.import_module(module_path)
                strategy_class = getattr(module, class_name)
                instance = strategy_class()
                instance.setup()
                self.strategies.append(instance)
                self.console.print(f"  [green]✓[/green] Loaded strategy: {instance.name}")
            except Exception as e:
                self.console.print(f"  [red]✗[/red] Failed to load {path}: {e}")

        if not self.strategies:
            self.console.print("[red]No strategies loaded! Check ENABLED_STRATEGIES in config.py[/red]")

    # ============================================
    # MARKET FETCHING
    # ============================================

    def _get_markets_for_strategy(self, strategy) -> list:
        """Pull Kalshi markets relevant to a strategy's filter."""
        mf = strategy.market_filter
        markets = []

        # Method 1: Exact series tickers
        if "series_tickers" in mf:
            for series in mf["series_tickers"]:
                result = self.kalshi.get_markets_by_series(series)
                raw_markets = result.get("markets", [])
                for m in raw_markets:
                    parsed = self._parse_market(m, series)
                    if parsed:
                        markets.append(parsed)

        # Method 2: Series prefixes (for crypto etc)
        if "series_prefixes" in mf:
            # Fetch open markets and filter by prefix
            result = self.kalshi.get_markets(status="open", limit=200)
            raw_markets = result.get("markets", [])
            for m in raw_markets:
                ticker = m.get("ticker", "")
                for prefix in mf["series_prefixes"]:
                    if ticker.startswith(prefix):
                        series = m.get("event_ticker", "").split("-")[0] if "-" in m.get("event_ticker", "") else prefix
                        parsed = self._parse_market(m, series)
                        if parsed:
                            markets.append(parsed)
                        break

        return markets

    def _parse_market(self, raw: dict, series: str) -> Optional[dict]:
        """Normalize a raw Kalshi market response into a clean dict."""
        ticker = raw.get("ticker", "")
        yes_bid = raw.get("yes_bid", 0) or 0
        yes_ask = raw.get("yes_ask", 0) or 0
        volume = raw.get("volume", 0) or 0

        if yes_bid == 0 and yes_ask == 0:
            return None

        implied_prob = (yes_bid + yes_ask) / 2 if (yes_bid and yes_ask) else (yes_bid or yes_ask)

        return {
            "ticker": ticker,
            "series": series,
            "title": raw.get("title", ""),
            "subtitle": raw.get("subtitle", raw.get("title", "")),
            "yes_bid": yes_bid,
            "yes_ask": yes_ask,
            "last_price": raw.get("last_price", 0) or 0,
            "implied_prob": round(implied_prob, 1),
            "volume": volume,
            "close_time": raw.get("close_time", ""),
            "status": raw.get("status", ""),
        }

    # ============================================
    # SCANNING
    # ============================================

    def scan(self) -> list:
        """
        Run all strategies against their markets.
        Returns list of opportunity dicts.
        """
        all_opportunities = []

        for strategy in self.strategies:
            self.console.print(f"\n[bold cyan]📡 {strategy.name}[/bold cyan]")
            opps = self._scan_strategy(strategy)
            all_opportunities.extend(opps)

        # Summary
        if all_opportunities:
            self._display_top_plays(all_opportunities)
        else:
            self.console.print("\n[dim]No opportunities found across all strategies.[/dim]")

        return all_opportunities

    def _scan_strategy(self, strategy) -> list:
        """Run one strategy against its markets."""
        markets = self._get_markets_for_strategy(strategy)

        if not markets:
            self.console.print(f"  [dim]No markets found for {strategy.name}[/dim]")
            return []

        opportunities = []
        skipped = 0
        scanned = 0

        for market in markets:
            # Volume filter
            if market["volume"] < config.MIN_VOLUME:
                skipped += 1
                continue

            # Time filter
            if not self._passes_time_filter(market):
                skipped += 1
                continue

            # Strategy-specific skip
            skip_reason = strategy.should_skip_market(market)
            if skip_reason:
                skipped += 1
                continue

            scanned += 1

            # Get probability estimate
            try:
                estimate = strategy.estimate_probability(market)
            except Exception as e:
                self.console.print(f"  [red]Error estimating {market['ticker']}: {e}[/red]")
                continue

            if estimate is None:
                continue

            # Calculate edge
            noaa_prob = estimate["prob"]
            kalshi_prob = market["implied_prob"]
            edge = round(noaa_prob - kalshi_prob, 1)
            abs_edge = abs(edge)

            # Build opportunity dict
            opp = {
                **market,
                "strategy": strategy.name,
                "noaa_prob": noaa_prob,
                "kalshi_prob": kalshi_prob,
                "edge": edge,
                "abs_edge": abs_edge,
                "signal": "BUY YES" if edge > 0 else "BUY NO",
                "confidence": estimate.get("confidence", "medium"),
                "reasoning": estimate.get("reasoning", ""),
                "data_source": estimate.get("data_source", ""),
                "url": config.get_market_url(market["series"]),
            }

            if abs_edge >= config.MIN_EDGE_PERCENT:
                opportunities.append(opp)

        # Display results table
        self._display_strategy_results(strategy.name, opportunities, scanned, skipped)

        return opportunities

    def _passes_time_filter(self, market: dict) -> bool:
        """Check if market is within valid time window."""
        close_time_str = market.get("close_time", "")
        if not close_time_str:
            return True  # Can't filter without close time

        try:
            close_time = datetime.fromisoformat(close_time_str.replace("Z", "+00:00"))
            now = datetime.now(timezone.utc)
            hours_left = (close_time - now).total_seconds() / 3600

            if hours_left < config.MIN_HOURS_BEFORE_CLOSE:
                return False  # Too close — outcome likely decided
            if hours_left > config.MAX_HOURS_BEFORE_CLOSE:
                return False  # Too far — forecast unreliable

            return True
        except (ValueError, TypeError):
            return True

    # ============================================
    # DISPLAY
    # ============================================

    def _display_strategy_results(self, name: str, opps: list, scanned: int, skipped: int):
        """Show results table for one strategy."""
        self.console.print(
            f"  Scanned {scanned} markets, skipped {skipped}, "
            f"found [bold green]{len(opps)}[/bold green] opportunities"
        )

        if not opps and not config.SHOW_ALL_MARKETS:
            return

        table = Table(
            title=f"{name} — Opportunities",
            border_style="cyan",
            show_lines=False,
        )
        table.add_column("Market", style="white", max_width=30)
        table.add_column("Kalshi", justify="right", style="yellow")
        table.add_column("Model", justify="right", style="cyan")
        table.add_column("Edge", justify="right")
        table.add_column("Signal", justify="center")
        table.add_column("Vol", justify="right", style="dim")
        table.add_column("Conf", justify="center", style="dim")

        for opp in sorted(opps, key=lambda x: x["abs_edge"], reverse=True):
            edge_color = "green" if opp["abs_edge"] >= config.MIN_TRADE_EDGE_PERCENT else "yellow"
            conf_emoji = {"high": "🟢", "medium": "🟡", "low": "🔴"}.get(opp["confidence"], "⚪")

            table.add_row(
                opp["subtitle"],
                f"{opp['kalshi_prob']:.0f}%",
                f"{opp['noaa_prob']:.1f}%",
                f"[{edge_color}]{opp['edge']:+.1f}%[/{edge_color}]",
                f"[green]{opp['signal']}[/green]" if "YES" in opp["signal"] else f"[red]{opp['signal']}[/red]",
                str(opp["volume"]),
                conf_emoji,
            )

        self.console.print(table)

    def _display_top_plays(self, opps: list):
        """Show the single best opportunity across all strategies."""
        best = max(opps, key=lambda x: x["abs_edge"])

        signal_color = "green" if "YES" in best["signal"] else "red"
        self.console.print(Panel(
            f"[bold]{best['subtitle']}[/bold]\n"
            f"Strategy: {best['strategy']}\n"
            f"Signal: [{signal_color}]{best['signal']}[/{signal_color}] | "
            f"Edge: [bold]{best['edge']:+.1f}%[/bold] | "
            f"Kalshi: {best['kalshi_prob']:.0f}% → Model: {best['noaa_prob']:.1f}%\n"
            f"Volume: {best['volume']} | Confidence: {best['confidence']}\n"
            f"Reasoning: {best['reasoning']}\n"
            f"URL: {best.get('url', '')}",
            title="🎯 TOP PLAY",
            border_style="green",
        ))

    # ============================================
    # LOGGING
    # ============================================

    def _log_scan(self, opps: list):
        """Append scan results to JSON log."""
        os.makedirs(config.DATA_DIR, exist_ok=True)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "opportunities": len(opps),
            "top_edge": max((o["abs_edge"] for o in opps), default=0),
            "markets": [
                {
                    "ticker": o["ticker"],
                    "strategy": o["strategy"],
                    "edge": o["edge"],
                    "signal": o["signal"],
                    "kalshi_prob": o["kalshi_prob"],
                    "model_prob": o["noaa_prob"],
                    "volume": o["volume"],
                }
                for o in opps
            ],
        }

        log_path = config.SCAN_LOG_FILE
        existing = []
        if os.path.exists(log_path):
            try:
                with open(log_path, "r") as f:
                    existing = json.load(f)
            except (json.JSONDecodeError, IOError):
                existing = []

        existing.append(entry)

        with open(log_path, "w") as f:
            json.dump(existing, f, indent=2)
