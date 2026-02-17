"""
sauceBot Strategy — TEMPLATE
Copy this file and fill in the blanks to create a new strategy.

Steps:
1. Copy this file: cp template.py my_strategy.py
2. Rename the class
3. Fill in name, market_filter, and estimate_probability
4. Add to ENABLED_STRATEGIES in config.py
5. Run: py main.py --once

The mother bot handles everything else.
"""

from typing import Optional
from strategies.base import BaseStrategy


class TemplateStrategy(BaseStrategy):

    # ---- CHANGE THESE ----

    name = "My Strategy Name"

    market_filter = {
        # Pick ONE of these:
        # "series_tickers": ["SERIES1", "SERIES2"],   # exact series
        # "series_prefixes": ["KXBTC", "KXETH"],      # starts with
        # "categories": ["Climate and Weather"],        # Kalshi category
        # "search": "bitcoin",                          # keyword search
    }

    def estimate_probability(self, market: dict) -> Optional[dict]:
        """
        Your edge lives here. Given a market, what's the TRUE probability?

        market dict contains:
            ticker:       "KXHIGHNY-26FEB16-B42"
            subtitle:     "42° or higher"
            yes_bid:      40  (cents)
            yes_ask:      45  (cents)
            implied_prob: 42.0  (%)
            volume:       150
            close_time:   "2026-02-16T05:00:00Z"
            series:       "KXHIGHNY"

        Return:
            {"prob": 65.0, "confidence": "high", "reasoning": "...", "data_source": "..."}
            or None to skip this market
        """

        # Example: pull external data
        # real_data = requests.get("https://some-api.com/data").json()

        # Example: calculate probability
        # prob = your_model(real_data, market["subtitle"])

        # Return your estimate
        return None  # Replace with real logic

    # ---- OPTIONAL OVERRIDES ----

    def setup(self):
        """Called once at startup. Cache API lookups, load models, etc."""
        pass

    def should_skip_market(self, market: dict) -> Optional[str]:
        """Return reason string to skip, or None to keep."""
        if market.get("volume", 0) < 1:
            return "zero volume"
        return None
