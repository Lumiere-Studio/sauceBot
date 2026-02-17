"""
sauceBot Strategy — Crypto Price
Compares real-time crypto prices against Kalshi price prediction markets.
Uses CoinGecko free API + simple volatility model.

Data source: api.coingecko.com (free, no key needed, 30 calls/min)
Markets: KXBTC*, KXETH* (Bitcoin/Ethereum price brackets)
"""

import math
import time
import re
import requests
from typing import Optional
from datetime import datetime, timezone

from strategies.base import BaseStrategy


# Map Kalshi series prefixes to CoinGecko IDs
CRYPTO_MAP = {
    "KXBTC": {"coin": "bitcoin", "symbol": "BTC"},
    "KXBTCD": {"coin": "bitcoin", "symbol": "BTC"},
    "KXETH": {"coin": "ethereum", "symbol": "ETH"},
    "KXETHD": {"coin": "ethereum", "symbol": "ETH"},
}

# Daily volatility (std dev as % of price) — rough historical averages
DAILY_VOL = {
    "bitcoin": 3.5,    # ~3.5% daily moves typical
    "ethereum": 4.5,   # ~4.5% daily moves typical
}


class CryptoStrategy(BaseStrategy):

    name = "Crypto (CoinGecko)"

    market_filter = {
        "series_prefixes": ["KXBTC", "KXETH", "KXBTCD", "KXETHD"],
    }

    def __init__(self):
        self.session = requests.Session()
        self._price_cache = {}
        self._last_request = 0

    def setup(self):
        """Pre-fetch current prices."""
        self._fetch_prices()

    def estimate_probability(self, market: dict) -> Optional[dict]:
        series = market.get("series", "")

        # Match series to crypto
        crypto_info = None
        for prefix, info in CRYPTO_MAP.items():
            if series.startswith(prefix):
                crypto_info = info
                break

        if not crypto_info:
            return None

        # Get current price
        current_price = self._get_price(crypto_info["coin"])
        if not current_price:
            return None

        # Parse threshold from subtitle
        parsed = self._parse_crypto_subtitle(market.get("subtitle", ""))
        if not parsed:
            return None

        threshold = parsed["threshold"]
        direction = parsed["direction"]

        # Estimate hours until close for volatility scaling
        hours_left = self._hours_until_close(market.get("close_time", ""))
        if hours_left <= 0:
            hours_left = 24  # Default assumption

        # Scale volatility by sqrt(time)
        # Daily vol → hourly vol → remaining-time vol
        daily_vol_pct = DAILY_VOL.get(crypto_info["coin"], 4.0)
        hourly_vol_pct = daily_vol_pct / math.sqrt(24)
        remaining_vol_pct = hourly_vol_pct * math.sqrt(hours_left)

        # Convert to absolute dollar terms
        vol_dollars = current_price * (remaining_vol_pct / 100)

        if vol_dollars <= 0:
            return None

        # Calculate probability
        if direction == "above":
            diff = current_price - threshold
            z = diff / vol_dollars
            prob = self._normal_cdf(z) * 100
        elif direction == "below":
            diff = threshold - current_price
            z = diff / vol_dollars
            prob = self._normal_cdf(z) * 100
        elif direction == "between":
            z_low = (current_price - parsed["low"]) / vol_dollars
            z_high = (current_price - parsed["high"]) / vol_dollars
            prob = (self._normal_cdf(z_low) - self._normal_cdf(z_high)) * 100
        else:
            return None

        prob = round(min(max(prob, 1), 99), 1)

        return {
            "prob": prob,
            "confidence": "medium",
            "reasoning": f"{crypto_info['symbol']} at ${current_price:,.0f}, threshold ${threshold:,.0f}, {hours_left:.0f}h left, vol ±{remaining_vol_pct:.1f}%",
            "data_source": "CoinGecko free API",
        }

    def _fetch_prices(self):
        """Fetch all crypto prices in one call."""
        self._rate_limit()
        try:
            coins = ",".join(set(c["coin"] for c in CRYPTO_MAP.values()))
            resp = self.session.get(
                f"https://api.coingecko.com/api/v3/simple/price?ids={coins}&vs_currencies=usd",
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            for coin_id, prices in data.items():
                self._price_cache[coin_id] = {
                    "price": prices.get("usd", 0),
                    "time": time.time(),
                }
        except Exception:
            pass

    def _get_price(self, coin_id: str) -> Optional[float]:
        """Get current price, cached for 60 seconds."""
        cached = self._price_cache.get(coin_id)
        if cached and time.time() - cached["time"] < 60:
            return cached["price"]

        self._fetch_prices()
        cached = self._price_cache.get(coin_id)
        return cached["price"] if cached else None

    def _rate_limit(self):
        elapsed = time.time() - self._last_request
        if elapsed < 2.5:  # CoinGecko free = 30/min
            time.sleep(2.5 - elapsed)
        self._last_request = time.time()

    @staticmethod
    def _parse_crypto_subtitle(subtitle: str) -> Optional[dict]:
        """Parse '$105,000 or above' or '$100,000 to $105,000' style subtitles."""
        subtitle = subtitle.replace(",", "").replace("$", "").strip()

        match = re.match(r"([\d.]+)\s*(or higher|or above|above|\+)", subtitle, re.IGNORECASE)
        if match:
            return {"threshold": float(match.group(1)), "direction": "above"}

        match = re.match(r"([\d.]+)\s*(or lower|or below|below)", subtitle, re.IGNORECASE)
        if match:
            return {"threshold": float(match.group(1)), "direction": "below"}

        match = re.match(r"([\d.]+)\s*to\s*([\d.]+)", subtitle, re.IGNORECASE)
        if match:
            low, high = float(match.group(1)), float(match.group(2))
            return {"threshold": (low + high) / 2, "direction": "between", "low": low, "high": high}

        # Try "≥ 105000" style
        match = re.match(r"[≥>]\s*([\d.]+)", subtitle)
        if match:
            return {"threshold": float(match.group(1)), "direction": "above"}

        return None

    @staticmethod
    def _hours_until_close(close_time_str: str) -> float:
        try:
            close = datetime.fromisoformat(close_time_str.replace("Z", "+00:00"))
            now = datetime.now(timezone.utc)
            return max((close - now).total_seconds() / 3600, 0)
        except (ValueError, TypeError):
            return 24

    @staticmethod
    def _normal_cdf(x: float) -> float:
        return 0.5 * (1 + math.erf(x / math.sqrt(2)))
