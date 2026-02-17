"""
sauceBot Strategy — Weather (NOAA)
Compares NOAA official forecasts against Kalshi weather markets.
Uses ±3°F standard deviation model for probability estimation.

Data source: api.weather.gov (free, no key needed)
Markets: KXHIGHNY, KXHIGHCHI, KXHIGHLA, KXHIGHMIA, KXHIGHHOU, KXHIGHATL
"""

import re
import math
import time
import requests
from typing import Optional
from datetime import datetime, timezone

from strategies.base import BaseStrategy


# City coordinates for NOAA grid lookup
CITIES = {
    "NY":  {"lat": 40.7831, "lon": -73.9712, "name": "New York"},
    "CHI": {"lat": 41.8781, "lon": -87.6298, "name": "Chicago"},
    "LA":  {"lat": 34.0522, "lon": -118.2437, "name": "Los Angeles"},
    "MIA": {"lat": 25.7617, "lon": -80.1918, "name": "Miami"},
    "HOU": {"lat": 29.7604, "lon": -95.3698, "name": "Houston"},
    "ATL": {"lat": 33.7490, "lon": -84.3880, "name": "Atlanta"},
}

# Map Kalshi series tickers to city codes
SERIES_MAP = {
    "KXHIGHNY": "NY", "KXHIGHCHI": "CHI", "KXHIGHLA": "LA",
    "KXHIGHMIA": "MIA", "KXHIGHHOU": "HOU", "KXHIGHATL": "ATL",
    "KXLOWNY": "NY", "KXLOWCHI": "CHI",
}


class WeatherStrategy(BaseStrategy):

    name = "Weather (NOAA)"

    market_filter = {
        "series_tickers": list(SERIES_MAP.keys()),
    }

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/geo+json",
            "User-Agent": "(sauceBot, contact@example.com)",
        })
        self._grid_cache = {}
        self._forecast_cache = {}
        self._last_request = 0

    def setup(self):
        """Pre-cache NOAA grid points for all cities."""
        for code in CITIES:
            self._get_grid_point(code)

    def estimate_probability(self, market: dict) -> Optional[dict]:
        series = market.get("series", "")
        city_code = SERIES_MAP.get(series, "")

        if not city_code:
            return None

        # Get forecast
        forecast = self._get_high_temp(city_code)
        if not forecast or forecast["temp"] is None:
            return None

        # Parse threshold from market subtitle
        parsed = self._parse_subtitle(market.get("subtitle", ""))
        if not parsed:
            return None

        forecast_temp = forecast["temp"]
        direction = parsed["direction"]
        threshold = parsed["threshold"]

        # Estimate probability
        if direction == "above":
            prob = self._prob_above(forecast_temp, threshold)
        elif direction == "below":
            prob = round(100 - self._prob_above(forecast_temp, threshold), 1)
        elif direction == "between":
            prob_low = self._prob_above(forecast_temp, parsed["low"])
            prob_high = self._prob_above(forecast_temp, parsed["high"] + 1)
            prob = round(prob_low - prob_high, 1)
        else:
            return None

        return {
            "prob": prob,
            "confidence": forecast.get("confidence", "medium"),
            "reasoning": f"NOAA forecasts {forecast_temp}°F, threshold {threshold}°F ({direction})",
            "data_source": "NOAA api.weather.gov",
        }

    # ============================================
    # NOAA API helpers
    # ============================================

    def _rate_limit(self):
        elapsed = time.time() - self._last_request
        if elapsed < 0.5:
            time.sleep(0.5 - elapsed)
        self._last_request = time.time()

    def _get(self, url: str) -> dict:
        self._rate_limit()
        for attempt in range(3):
            try:
                resp = self.session.get(url, timeout=15)
                if resp.status_code == 503:
                    time.sleep(2 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return resp.json()
            except requests.exceptions.RequestException:
                if attempt == 2:
                    return {}
                time.sleep(1)
        return {}

    def _get_grid_point(self, city_code: str) -> Optional[str]:
        if city_code in self._grid_cache:
            return self._grid_cache[city_code]

        coords = CITIES.get(city_code)
        if not coords:
            return None

        data = self._get(f"https://api.weather.gov/points/{coords['lat']},{coords['lon']}")
        url = data.get("properties", {}).get("forecast")
        if url:
            self._grid_cache[city_code] = url
        return url

    def _get_high_temp(self, city_code: str) -> Optional[dict]:
        """Get today's high temperature forecast."""
        # Cache forecasts for 30 min
        cache_key = city_code
        if cache_key in self._forecast_cache:
            cached_time, cached_data = self._forecast_cache[cache_key]
            if time.time() - cached_time < 1800:
                return cached_data

        forecast_url = self._get_grid_point(city_code)
        if not forecast_url:
            return None

        data = self._get(forecast_url)
        periods = data.get("properties", {}).get("periods", [])

        today = datetime.now(timezone.utc).date()

        for period in periods:
            start = period.get("startTime", "")
            try:
                period_date = datetime.fromisoformat(start).date()
            except (ValueError, TypeError):
                continue

            if period_date == today and period.get("isDaytime", False):
                result = {
                    "temp": period.get("temperature"),
                    "unit": period.get("temperatureUnit", "F"),
                    "short_forecast": period.get("shortForecast", ""),
                    "confidence": "high",
                }
                self._forecast_cache[cache_key] = (time.time(), result)
                return result

        # Fallback to first daytime period
        for period in periods:
            if period.get("isDaytime", False):
                result = {
                    "temp": period.get("temperature"),
                    "unit": period.get("temperatureUnit", "F"),
                    "short_forecast": period.get("shortForecast", ""),
                    "confidence": "medium",
                }
                self._forecast_cache[cache_key] = (time.time(), result)
                return result

        return None

    @staticmethod
    def _prob_above(forecast_temp: int, threshold: int) -> float:
        """P(actual >= threshold) given forecast, assuming ±3°F std dev."""
        diff = forecast_temp - threshold
        z = diff / 3.0
        prob = 0.5 * (1 + math.erf(z / math.sqrt(2))) * 100
        return round(min(max(prob, 1), 99), 1)

    @staticmethod
    def _parse_subtitle(subtitle: str) -> Optional[dict]:
        subtitle = subtitle.strip()

        match = re.match(r"(\d+)°?\s*(or higher|or above|\+)", subtitle, re.IGNORECASE)
        if match:
            return {"threshold": int(match.group(1)), "direction": "above"}

        match = re.match(r"(\d+)°?\s*(or lower|or below)", subtitle, re.IGNORECASE)
        if match:
            return {"threshold": int(match.group(1)), "direction": "below"}

        match = re.match(r"(\d+)°?\s*to\s*(\d+)°?", subtitle, re.IGNORECASE)
        if match:
            low, high = int(match.group(1)), int(match.group(2))
            return {"threshold": (low + high) // 2, "direction": "between", "low": low, "high": high}

        return None
