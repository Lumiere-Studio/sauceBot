"""
sauceBot — Base Strategy
Every strategy must inherit from this class and implement these methods.

To create a new strategy:
1. Create a new file in strategies/ (e.g., strategies/sports.py)
2. Inherit from BaseStrategy
3. Implement all required methods
4. Add it to ENABLED_STRATEGIES in config.py

That's it. The mother bot handles everything else (trading, risk, logging).
"""

from abc import ABC, abstractmethod
from typing import Optional


class BaseStrategy(ABC):
    """
    Base class for all sauceBot strategies.
    
    Each strategy answers one question:
    "What is the TRUE probability for this market, and how confident am I?"
    
    The mother bot handles:
    - Pulling Kalshi market prices
    - Comparing your estimate to the market price
    - Deciding bet size (Kelly Criterion)
    - Placing trades
    - Risk management
    - Logging
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable strategy name. E.g., 'Weather (NOAA)'"""
        pass

    @property
    @abstractmethod
    def market_filter(self) -> dict:
        """
        Return filter criteria to find relevant Kalshi markets.
        
        Options:
          {"series_tickers": ["KXHIGHNY", "KXHIGHCHI"]}  — specific series
          {"categories": ["Climate and Weather"]}          — by category  
          {"search": "bitcoin"}                            — keyword search
        
        The mother bot uses this to pull only markets this strategy cares about.
        """
        pass

    @abstractmethod
    def estimate_probability(self, market: dict) -> Optional[dict]:
        """
        Given a Kalshi market, estimate the TRUE probability of YES.
        
        This is the core of your strategy. Pull external data, 
        run your model, and return your estimate.
        
        Args:
            market: dict with keys:
                - ticker: "KXHIGHNY-26FEB16-B42"
                - subtitle: "42° or higher"
                - yes_bid: 40 (cents)
                - yes_ask: 45 (cents)
                - last_price: 42 (cents)
                - implied_prob: 42.0 (%)
                - volume: 150
                - close_time: "2026-02-16T05:00:00Z"
                - series: "KXHIGHNY"
                
        Returns:
            dict with:
                - prob: float (0-100) — your estimated YES probability
                - confidence: str ("high", "medium", "low")
                - reasoning: str — short explanation for logs
                - data_source: str — what data you used
            
            Or None if you can't estimate this market.
        """
        pass

    def setup(self):
        """
        Called once at startup. Use for:
        - Caching API lookups (e.g., NOAA grid points)
        - Loading models or data files
        - Validating API keys
        
        Optional — override if needed.
        """
        pass

    def teardown(self):
        """Called on shutdown. Optional cleanup."""
        pass

    def should_skip_market(self, market: dict) -> Optional[str]:
        """
        Optional pre-filter. Return a reason string to skip, or None to keep.
        Called before estimate_probability().
        
        Default: skip zero-volume markets.
        """
        if market.get("volume", 0) < 1:
            return "zero volume"
        return None
