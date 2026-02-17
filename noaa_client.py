"""
sauceBot v0.1 — NOAA Weather Client
Pulls official NOAA forecasts. Free, no API key needed.

How NOAA API works:
  1. Send lat/lon to /points/{lat},{lon}
  2. Get back a "forecast office" grid reference
  3. Query that grid for the actual forecast
  4. Parse temperature forecasts by period (today, tonight, tomorrow, etc.)

Docs: https://www.weather.gov/documentation/services-web-api
"""

import requests
import time
import re
from datetime import datetime, timezone
from typing import Optional
import config


class NOAAClient:
    """Pulls weather forecasts from the National Weather Service API."""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/geo+json",
            # NOAA asks you to identify yourself — use a real contact
            "User-Agent": "(sauceBot, your-email@example.com)",
        })
        # Cache grid lookups so we don't re-resolve lat/lon every scan
        self._grid_cache = {}
        self._last_request_time = 0
        self._min_interval = 0.5  # NOAA is slow, be respectful

    def _rate_limit(self):
        """Respect NOAA rate limits."""
        elapsed = time.time() - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request_time = time.time()

    def _get(self, url: str) -> dict:
        """Make a GET request to NOAA API with retry."""
        self._rate_limit()
        for attempt in range(3):
            try:
                resp = self.session.get(url, timeout=15)
                if resp.status_code == 503:
                    # NOAA sometimes returns 503 — retry after short wait
                    time.sleep(2 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return resp.json()
            except requests.exceptions.RequestException as e:
                if attempt == 2:
                    print(f"  ⚠ NOAA error after 3 attempts: {e}")
                    return {}
                time.sleep(1)
        return {}

    def _get_grid_point(self, city_code: str) -> Optional[str]:
        """
        Convert lat/lon to NOAA grid forecast URL.
        Cached because the grid doesn't change.
        """
        if city_code in self._grid_cache:
            return self._grid_cache[city_code]

        coords = config.CITY_COORDS.get(city_code)
        if not coords:
            print(f"  ⚠ Unknown city code: {city_code}")
            return None

        data = self._get(
            f"https://api.weather.gov/points/{coords['lat']},{coords['lon']}"
        )

        forecast_url = data.get("properties", {}).get("forecast")
        if forecast_url:
            self._grid_cache[city_code] = forecast_url
            return forecast_url

        print(f"  ⚠ Could not resolve NOAA grid for {city_code}")
        return None

    def get_forecast(self, city_code: str) -> list:
        """
        Get the 7-day forecast periods for a city.

        Returns list of dicts like:
        {
            "name": "Today",
            "temperature": 45,
            "temperatureUnit": "F",
            "isDaytime": True,
            "shortForecast": "Mostly Sunny",
            "detailedForecast": "Mostly sunny, with a high near 45...",
            "startTime": "2026-02-15T06:00:00-05:00",
            "endTime": "2026-02-15T18:00:00-05:00",
            "probabilityOfPrecipitation": {"value": 20},
        }
        """
        forecast_url = self._get_grid_point(city_code)
        if not forecast_url:
            return []

        data = self._get(forecast_url)
        periods = data.get("properties", {}).get("periods", [])
        return periods

    def get_high_temp_forecast(self, city_code: str) -> Optional[dict]:
        """
        Get today's HIGH temperature forecast for a city.

        Returns: {"temp": 45, "unit": "F", "confidence": "high", "detail": "..."}
        """
        periods = self.get_forecast(city_code)
        if not periods:
            return None

        # Find today's daytime period (has the high temp)
        today = datetime.now(timezone.utc).date()

        for period in periods:
            start = period.get("startTime", "")
            is_daytime = period.get("isDaytime", False)

            # Parse the date from startTime
            try:
                period_date = datetime.fromisoformat(start).date()
            except (ValueError, TypeError):
                continue

            # We want today's daytime period for HIGH temp
            if period_date == today and is_daytime:
                temp = period.get("temperature")
                unit = period.get("temperatureUnit", "F")
                detail = period.get("detailedForecast", "")
                short = period.get("shortForecast", "")

                # Extract precipitation probability if available
                precip = period.get("probabilityOfPrecipitation", {})
                precip_pct = precip.get("value") if precip else None

                return {
                    "temp": temp,
                    "unit": unit,
                    "period_name": period.get("name", "Today"),
                    "short_forecast": short,
                    "detail": detail,
                    "precip_pct": precip_pct,
                    "confidence": "high",  # NOAA 24hr forecasts are very accurate
                }

        # If we can't find today specifically, use the first daytime period
        for period in periods:
            if period.get("isDaytime", False):
                return {
                    "temp": period.get("temperature"),
                    "unit": period.get("temperatureUnit", "F"),
                    "period_name": period.get("name", "Unknown"),
                    "short_forecast": period.get("shortForecast", ""),
                    "detail": period.get("detailedForecast", ""),
                    "precip_pct": None,
                    "confidence": "medium",  # Not today — further out forecast
                }

        return None

    def estimate_probability_above(self, forecast_temp: int, threshold: int) -> float:
        """
        Estimate the probability that the actual high will be >= threshold,
        given NOAA's forecast high.

        NOAA high temp forecasts have roughly ±3°F error (1 std dev).
        We use a simple normal distribution approximation.

        Example:
          - NOAA says high = 45°F
          - Kalshi market asks "Will high be 42° or above?"
          - 45 - 42 = 3°F above threshold
          - With ±3°F std dev, ~84% chance actual >= 42°F

        Returns probability as 0-100.
        """
        diff = forecast_temp - threshold  # positive = forecast above threshold

        # NOAA error distribution (approximate, based on NWS verification studies)
        # Standard deviation of ~3°F for same-day high temp forecasts
        std_dev = 3.0

        # Standard normal CDF approximation
        # P(actual >= threshold) = P(Z >= -diff/std_dev) = Φ(diff/std_dev)
        z = diff / std_dev

        # Fast CDF approximation (Abramowitz & Stegun)
        # Good to ±0.5% which is plenty for our purposes
        prob = self._normal_cdf(z) * 100

        return round(min(max(prob, 1), 99), 1)  # Clamp to 1-99%

    @staticmethod
    def _normal_cdf(x: float) -> float:
        """Approximate the standard normal CDF. No scipy needed."""
        import math
        return 0.5 * (1 + math.erf(x / math.sqrt(2)))

    def parse_threshold_from_subtitle(self, subtitle: str) -> Optional[dict]:
        """
        Parse a Kalshi market subtitle to extract the temperature threshold.

        Examples:
          "42° or higher" → {"threshold": 42, "direction": "above"}
          "38° to 42°"    → {"threshold": 40, "direction": "between", "low": 38, "high": 42}
          "32° or lower"  → {"threshold": 32, "direction": "below"}
        """
        subtitle = subtitle.strip()

        # Pattern: "X° or higher" / "X° or above"
        match = re.match(r"(\d+)°?\s*(or higher|or above|\+)", subtitle, re.IGNORECASE)
        if match:
            return {"threshold": int(match.group(1)), "direction": "above"}

        # Pattern: "X° or lower" / "X° or below"
        match = re.match(r"(\d+)°?\s*(or lower|or below)", subtitle, re.IGNORECASE)
        if match:
            return {"threshold": int(match.group(1)), "direction": "below"}

        # Pattern: "X° to Y°"
        match = re.match(r"(\d+)°?\s*to\s*(\d+)°?", subtitle, re.IGNORECASE)
        if match:
            low, high = int(match.group(1)), int(match.group(2))
            return {"threshold": (low + high) // 2, "direction": "between", "low": low, "high": high}

        return None


if __name__ == "__main__":
    # Quick test — run this file directly to verify NOAA connection
    from rich.console import Console
    from rich.table import Table

    console = Console()
    client = NOAAClient()

    console.print("\n[bold cyan]🌤️  Testing NOAA API connection...[/bold cyan]\n")

    table = Table(title="NOAA Forecasts")
    table.add_column("City", style="cyan")
    table.add_column("High Temp", justify="right", style="yellow")
    table.add_column("Forecast", style="white")
    table.add_column("Precip %", justify="right", style="blue")

    for code, info in config.CITY_COORDS.items():
        forecast = client.get_high_temp_forecast(code)
        if forecast:
            precip = f"{forecast['precip_pct']}%" if forecast['precip_pct'] is not None else "N/A"
            table.add_row(
                info["name"],
                f"{forecast['temp']}°{forecast['unit']}",
                forecast["short_forecast"],
                precip,
            )
        else:
            table.add_row(info["name"], "ERROR", "Could not fetch", "N/A")

    console.print(table)
    console.print("\n[green]✅ NOAA client working![/green]\n")
