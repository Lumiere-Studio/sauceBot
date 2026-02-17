"""
sauceBot v0.1 — Kalshi API Client
Pulls market data from Kalshi. No auth needed for public market data.
Auth will be added in v0.2 for placing trades.
"""

import requests
import time
from typing import Optional
import config


class KalshiClient:
    """Lightweight Kalshi API client for market data."""

    def __init__(self):
        self.base_url = config.get_kalshi_url()
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        # Rate limiting: Kalshi allows 10 requests/second for public endpoints
        self._last_request_time = 0
        self._min_interval = 0.15  # ~6.6 req/sec to stay safe

    def _rate_limit(self):
        """Simple rate limiter to avoid getting blocked."""
        elapsed = time.time() - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request_time = time.time()

    def _get(self, endpoint: str, params: dict = None) -> dict:
        """Make a GET request to Kalshi API."""
        self._rate_limit()
        url = f"{self.base_url}{endpoint}"
        try:
            resp = self.session.get(url, params=params, timeout=10)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            print(f"  ⚠ Kalshi API error: {e.response.status_code} on {endpoint}")
            return {}
        except requests.exceptions.RequestException as e:
            print(f"  ⚠ Kalshi connection error: {e}")
            return {}

    def get_series(self, series_ticker: str) -> dict:
        """Get info about a series (e.g., KXHIGHNY)."""
        data = self._get(f"/series/{series_ticker}")
        return data.get("series", {})

    def get_markets(
        self,
        series_ticker: Optional[str] = None,
        status: str = "open",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict:
        """
        Get markets, optionally filtered by series.
        
        Returns: {"markets": [...], "cursor": "next_page_token"}
        
        Each market dict has:
          - ticker: "KXHIGHNY-25FEB16-B42"
          - yes_bid / yes_ask: current bid/ask in cents (0-99)
          - last_price: last trade price in cents
          - volume: total contracts traded
          - subtitle: "42° or higher" (the threshold)
          - status: "open" / "closed" / "settled"
          - result: "" (unsettled) / "yes" / "no"
        """
        params = {"status": status, "limit": limit}
        if series_ticker:
            params["series_ticker"] = series_ticker
        if cursor:
            params["cursor"] = cursor
        return self._get("/markets", params=params)

    def get_market(self, ticker: str) -> dict:
        """Get a single market by ticker."""
        data = self._get(f"/markets/{ticker}")
        return data.get("market", {})

    def get_orderbook(self, ticker: str) -> dict:
        """Get the orderbook for a market."""
        return self._get(f"/markets/{ticker}/orderbook")

    def get_markets_by_series(self, series_ticker: str) -> dict:
        """Get all open markets for a specific series ticker."""
        return self.get_markets(series_ticker=series_ticker, status="open", limit=100)

    def get_all_weather_markets(self) -> list:
        """
        Pull ALL open weather markets across configured series.
        Returns a flat list of market dicts.
        """
        all_markets = []

        for series_ticker in config.WEATHER_SERIES:
            cursor = None
            page = 0

            while True:
                data = self.get_markets(
                    series_ticker=series_ticker,
                    status="open",
                    limit=config.MAX_MARKETS_PER_SERIES,
                    cursor=cursor,
                )

                markets = data.get("markets", [])
                if not markets:
                    break

                # Tag each market with its series for easier processing later
                for m in markets:
                    m["_series_ticker"] = series_ticker
                    m["_city_code"] = config.SERIES_TO_CITY.get(series_ticker, "")

                all_markets.extend(markets)

                # Pagination
                cursor = data.get("cursor", "")
                page += 1
                if not cursor or page >= 5:  # Safety limit
                    break

        return all_markets

    def extract_market_info(self, market: dict) -> dict:
        """
        Extract the useful fields from a raw market dict.
        Converts cents to probabilities (0-100%).
        """
        # yes_bid/yes_ask are in cents (0-99)
        # The midpoint is a rough implied probability
        yes_bid = market.get("yes_bid", 0) or 0
        yes_ask = market.get("yes_ask", 0) or 0
        last_price = market.get("last_price", 0) or 0

        # Use last_price if available, otherwise midpoint of bid/ask
        if last_price > 0:
            implied_prob = last_price  # Already in cents = % probability
        elif yes_bid > 0 and yes_ask > 0:
            implied_prob = (yes_bid + yes_ask) / 2
        elif yes_ask > 0:
            implied_prob = yes_ask
        else:
            implied_prob = 0

        return {
            "ticker": market.get("ticker", ""),
            "series": market.get("_series_ticker", ""),
            "city_code": market.get("_city_code", ""),
            "subtitle": market.get("subtitle", ""),
            "yes_bid": yes_bid,
            "yes_ask": yes_ask,
            "last_price": last_price,
            "implied_prob": round(implied_prob, 1),
            "volume": market.get("volume", 0),
            "volume_24h": market.get("volume_24h", 0),
            "open_interest": market.get("open_interest", 0),
            "close_time": market.get("close_time", ""),
            "status": market.get("status", ""),
        }


if __name__ == "__main__":
    # Quick test — run this file directly to verify API connection
    from rich.console import Console
    from rich.table import Table

    console = Console()
    client = KalshiClient()

    console.print("\n[bold cyan]🔌 Testing Kalshi API connection...[/bold cyan]\n")

    markets = client.get_all_weather_markets()

    if not markets:
        console.print("[yellow]No open weather markets found. Markets may be closed right now.[/yellow]")
        console.print("[dim]Try changing status to 'all' in get_markets() to see historical data.[/dim]")
    else:
        table = Table(title=f"Found {len(markets)} Open Weather Markets")
        table.add_column("Ticker", style="cyan")
        table.add_column("Subtitle", style="white")
        table.add_column("Yes Bid", justify="right", style="green")
        table.add_column("Yes Ask", justify="right", style="red")
        table.add_column("Last", justify="right", style="yellow")
        table.add_column("Volume", justify="right")

        for m in markets[:15]:  # Show first 15
            info = client.extract_market_info(m)
            table.add_row(
                info["ticker"],
                info["subtitle"],
                f"{info['yes_bid']}¢",
                f"{info['yes_ask']}¢",
                f"{info['last_price']}¢",
                str(info["volume"]),
            )

        console.print(table)
        if len(markets) > 15:
            console.print(f"[dim]  ...and {len(markets) - 15} more[/dim]")

    console.print("\n[green]✅ Kalshi client working![/green]\n")
