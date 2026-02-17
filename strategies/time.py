"""
sauceBot Strategy — Time Decay Reversion

Idea:
As expiration approaches, true probabilities tend to move toward 0 or 100.
Markets often underreact late in the cycle, especially in thin markets.

This strategy applies a time-based compression model to implied probability.

Best for:
- Daily event markets
- Expiring binaries
- Any series where uncertainty collapses near close

No external APIs required.
"""

from typing import Optional
from datetime import datetime, timezone
import math

from strategies.base import BaseStrategy


class TimeDecayStrategy(BaseStrategy):

    name = "Time Decay Reversion"

    market_filter = {
        # Use broad filter or narrow to what you trade
        # "categories": ["Crypto"],
        # "series_prefixes": ["KXBTC"],
        "search": "or higher",
    }

    def estimate_probability(self, market: dict) -> Optional[dict]:
        """
        Applies time-compression adjustment to implied probability.
        """

        implied = self._mid_prob(market)
        if implied is None:
            return None

        close_time = market.get("close_time")
        if not close_time:
            return None

        now = datetime.now(timezone.utc)
        close_dt = self._iso_to_dt(close_time)

        seconds_to_close = (close_dt - now).total_seconds()

        # Skip expired or far future markets
        if seconds_to_close <= 0:
            return None
        if seconds_to_close > 7 * 24 * 3600:  # >7 days away
            return None

        # Normalize time remaining (1.0 = far, 0.0 = about to expire)
        max_window = 7 * 24 * 3600
        t = max(0.0, min(1.0, seconds_to_close / max_window))

        # Compression factor increases as time → 0
        compression_strength = 1.5  # tune this
        adjustment_factor = (1 - t) ** compression_strength

        # Convert implied prob to 0-1
        p = implied / 100.0

        # Push probabilities away from 0.5 as time collapses
        if p > 0.5:
            adjusted = p + (1 - p) * adjustment_factor * 0.5
        else:
            adjusted = p - p * adjustment_factor * 0.5

        adjusted = max(0.0, min(1.0, adjusted))
        final_prob = adjusted * 100.0

        edge = final_prob - implied

        # Confidence scaling
        confidence = "medium"
        if abs(edge) > 6:
            confidence = "high"
        elif abs(edge) < 2:
            confidence = "low"

        reasoning = (
            f"time_decay model: implied={implied:.1f}%, "
            f"time_remaining={seconds_to_close/3600:.1f}h, "
            f"adjusted≈{final_prob:.1f}%"
        )

        return {
            "prob": float(final_prob),
            "confidence": confidence,
            "reasoning": reasoning,
            "data_source": "Kalshi implied + time decay model",
        }

    def should_skip_market(self, market: dict) -> Optional[str]:
        if market.get("volume", 0) < 5:
            return "low volume"
        return None

    # ---- Helpers ----

    def _mid_prob(self, m: dict) -> Optional[float]:
        bid = m.get("yes_bid")
        ask = m.get("yes_ask")
        if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and bid > 0 and ask > 0:
            return (bid + ask) / 2.0
        if m.get("implied_prob") is not None:
            return float(m["implied_prob"])
        last = m.get("last_price")
        return float(last) if last is not None else None

    def _iso_to_dt(self, iso_str: str) -> datetime:
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(timezone.utc)
