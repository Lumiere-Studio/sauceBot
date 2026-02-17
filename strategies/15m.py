"""
sauceBot Strategy — KX*15M Cross-Reference (BTC spot + vol proxy)

Targets:
- Kalshi crypto 15-minute "Up or Down" markets like KXBTC15M-* (and can generalize to KXETH15M, etc.)

How these contracts settle (important):
- Kalshi crypto contracts use CF Benchmarks Real-Time Indices (RTIs) and settle using a
  60-second window of per-second observations at expiry (per Kalshi/CF Benchmarks docs).
  (We use Coinbase as a proxy feed -> basis risk.)

Strategy:
1) Parse the "price to beat" K from subtitle/title (e.g., "Price to beat: $91,049.95")
2) Pull current BTC spot (Coinbase mid)
3) Estimate short-horizon vol from 1-minute candles
4) Model final settlement price as lognormal around spot with sigma*sqrt(T)
5) Compute P(settle >= K) = P(YES for UP contract)
6) If this market is DOWN, return 100 - P(UP)
7) "Best odds" behavior: only return an estimate for the side with better edge in that expiry window
   (In practice your mother bot sees individual markets; we choose per-market by side.)

NOTE:
- Replace Coinbase endpoints if you prefer another exchange.
- If you have access to CF Benchmarks RTI feed, swap in the true feed for much less basis risk.
"""

from typing import Optional, List, Tuple
from datetime import datetime, timezone
import math
import re
import requests

from strategies.base import BaseStrategy


class KXBTC15MCrossRefStrategy(BaseStrategy):

    name = "KXBTC15M Cross-Ref (Spot+Vol Mispricing)"

    market_filter = {
        # Pull crypto markets, then hard-gate to KXBTC15M in should_skip_market
        "categories": ["Crypto"],
    }

    # ---- GATES / TUNABLES ----
    MIN_VOLUME = 5
    WIDE_SPREAD_CENTS = 12

    # only trade when we think there's meaningful mispricing
    MIN_EDGE_PCT = 2.5  # require |our_prob - market_mid| >= this

    # realized vol estimation
    VOL_WINDOW_MIN = 180   # use last 3h of 1-minute candles
    MIN_RETURNS = 60

    # Coinbase Exchange public API
    CB_BASE = "https://api.exchange.coinbase.com"
    COINBASE_PRODUCT = "BTC-USD"

    def should_skip_market(self, market: dict) -> Optional[str]:
        series = str(market.get("series", "")).upper()
        if series != "KXBTC15M":
            return "not KXBTC15M"

        # Require we can parse side + strike
        if self._infer_side(market) is None:
            return "cannot infer up/down side"
        if self._parse_price_to_beat(market) is None:
            return "cannot parse price to beat"

        # Liquidity / spread
        if market.get("volume", 0) < self.MIN_VOLUME:
            return "low volume"
        bid, ask = market.get("yes_bid"), market.get("yes_ask")
        if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and ask and bid and (ask - bid) > self.WIDE_SPREAD_CENTS:
            return "wide spread"

        return None

    def estimate_probability(self, market: dict) -> Optional[dict]:
        side = self._infer_side(market)  # "up" or "down"
        if side is None:
            return None

        K = self._parse_price_to_beat(market)
        if K is None or K <= 0:
            return None

        close_time = market.get("close_time")
        if not close_time:
            return None

        now = datetime.now(timezone.utc)
        close_dt = self._iso_to_dt(close_time)
        minutes_to_close = (close_dt - now).total_seconds() / 60.0
        if minutes_to_close <= 0:
            return None

        # Spot proxy
        S = self._fetch_spot_mid(self.COINBASE_PRODUCT)
        if S is None or S <= 0:
            return None

        # Vol proxy from 1m candles
        closes = self._fetch_1m_closes(self.COINBASE_PRODUCT, window_min=self.VOL_WINDOW_MIN)
        sigma_1m, nrets = self._sigma_1m_from_closes(closes)
        if sigma_1m is None or nrets < self.MIN_RETURNS:
            mp = self._mid_prob(market)
            if mp is None:
                return None
            return {
                "prob": float(mp),
                "confidence": "low",
                "reasoning": f"insufficient 1m history for vol (returns={nrets}); fallback to implied",
                "data_source": "Kalshi implied (fallback)",
            }

        # Lognormal short-horizon model for settlement price
        T = max(1.0, minutes_to_close)  # minutes
        sigma_T = sigma_1m * math.sqrt(T)

        # P(settle >= K)
        z = (math.log(K) - math.log(S)) / max(1e-12, sigma_T)
        p_up = (1.0 - self._norm_cdf(z)) * 100.0
        p_up = max(0.0, min(100.0, p_up))

        # This contract's YES probability
        prob = (100.0 - p_up) if side == "down" else p_up

        market_mid = self._mid_prob(market)
        if market_mid is None:
            return None

        edge = prob - market_mid

        # "Best odds" behavior: only act when there's edge
        if abs(edge) < self.MIN_EDGE_PCT:
            return None

        # Confidence heuristic
        conf = "medium"
        if nrets >= 120 and minutes_to_close <= 10 and abs(edge) >= 6:
            conf = "high"
        elif nrets < 90 or abs(edge) < 3:
            conf = "low"

        reasoning = (
            f"spot≈{S:.2f}, K≈{K:.2f}, t≈{minutes_to_close:.1f}m, "
            f"sigma_1m≈{sigma_1m:.5f}, z≈{z:.2f}, "
            f"P(up)≈{p_up:.1f}% => this={side} => prob≈{prob:.1f}%, "
            f"market_mid≈{market_mid:.1f}%, edge≈{edge:+.1f}%"
        )

        return {
            "prob": float(prob),
            "confidence": conf,
            "reasoning": reasoning,
            "data_source": "Coinbase (proxy) + realized vol + lognormal vs Kalshi price-to-beat",
        }

    # ---------------- Helpers ----------------

    def _infer_side(self, market: dict) -> Optional[str]:
        """
        Needs to detect whether THIS market is the UP-contract or DOWN-contract.
        We look for standalone words in title/subtitle/ticker.
        """
        hay = " ".join(str(market.get(k, "")) for k in ["title", "subtitle", "ticker"]).lower()
        has_up = re.search(r"\bup\b", hay) is not None
        has_down = re.search(r"\bdown\b", hay) is not None
        if has_up and not has_down:
            return "up"
        if has_down and not has_up:
            return "down"
        return None

    def _parse_price_to_beat(self, market: dict) -> Optional[float]:
        """
        Kalshi pages often show "Price to beat: $91,049.95"
        Some subtitles also contain the threshold wording ("at least XXXXX").
        We'll parse from subtitle/title first, else fall back to extracting
        an "at least" number.
        """
        text = " ".join(str(market.get(k, "")) for k in ["subtitle", "title"])
        # Price to beat:
        m = re.search(r"Price to beat:\s*\$?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?)", text, flags=re.I)
        if m:
            return float(m.group(1).replace(",", ""))
        # "at least 95261.69"
        m2 = re.search(r"at least\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?)", text, flags=re.I)
        if m2:
            return float(m2.group(1).replace(",", ""))
        # last resort: first big number
        m3 = re.search(r"([0-9]{1,3}(?:,[0-9]{3})+)", text)
        if m3:
            return float(m3.group(1).replace(",", ""))
        return None

    def _fetch_spot_mid(self, product_id: str) -> Optional[float]:
        url = f"{self.CB_BASE}/products/{product_id}/ticker"
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        t = r.json()
        bid = self._to_float(t.get("bid"))
        ask = self._to_float(t.get("ask"))
        if bid and ask and bid > 0 and ask > 0:
            return (bid + ask) / 2.0
        return self._to_float(t.get("price"))

    def _fetch_1m_closes(self, product_id: str, window_min: int) -> List[float]:
        url = f"{self.CB_BASE}/products/{product_id}/candles"
        params = {"granularity": 60}
        r = requests.get(url, params=params, timeout=10)
        r.raise_for_status()
        rows = r.json()
        if not isinstance(rows, list):
            return []
        rows_sorted = sorted(rows, key=lambda x: x[0])  # oldest -> newest
        closes: List[float] = []
        for row in rows_sorted[-window_min:]:
            if isinstance(row, list) and len(row) >= 5:
                c = self._to_float(row[4])
                if c and c > 0:
                    closes.append(c)
        return closes

    def _sigma_1m_from_closes(self, closes: List[float]) -> Tuple[Optional[float], int]:
        if len(closes) < 3:
            return (None, 0)
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
        n = len(rets)
        if n < 2:
            return (None, n)
        mean = sum(rets) / n
        var = sum((x - mean) ** 2 for x in rets) / (n - 1)
        return (math.sqrt(max(0.0, var)), n)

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

    def _norm_cdf(self, z: float) -> float:
        return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))

    def _to_float(self, v) -> Optional[float]:
        try:
            return float(v)
        except Exception:
            return None
