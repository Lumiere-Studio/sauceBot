"""
sauceBot Strategy — Curve Smoother (Isotonic Ladder Fit)

Idea:
Many Kalshi series are "ladder" markets (same event/date, different numeric thresholds).
Implied probabilities across thresholds should be monotonic and smooth, but often aren't
due to uneven liquidity. This strategy fits a monotone curve across sibling markets and
treats the smoothed value as the "true" probability for the target market.

NOTE:
- Replace _fetch_series_markets() with your bot's Kalshi client if you already have one.
- Tighten market_filter to the series you actually want.
"""

from typing import Optional, List
import math
import re
import requests
from datetime import datetime, timezone

from strategies.base import BaseStrategy

# ---- CONFIG (adjust to your environment) ----
KALSHI_BASE_URL = "https://trading-api.kalshi.com"  # update if different
KALSHI_HEADERS = {}  # add auth headers if needed


class CurveSmootherStrategy(BaseStrategy):

    # ---- CHANGE THESE ----

    name = "Curve Smoother (Isotonic Ladder Fit)"

    market_filter = {
        # Pick ONE of these:
        # "series_tickers": ["KXHIGHNY", "KXHIGHCHI"],
        # "series_prefixes": ["KXHIGH", "KXBTC", "KXETH"],
        # "categories": ["Crypto"],
        # "search": "or higher",
        "series_prefixes": ["KX"],  # broad default; tighten this
    }

    def estimate_probability(self, market: dict) -> Optional[dict]:
        """
        Given a market, fit an isotonic (monotone) curve over sibling thresholds
        and return the smoothed probability for this market.

        Returns:
            {"prob": float(0-100), "confidence": "high|medium|low", "reasoning": "...", "data_source": "..."}
            or None to skip
        """
        series = market.get("series")
        if not series:
            return None

        target_thr = self._parse_threshold(market.get("subtitle", ""), market.get("ticker", ""))
        if target_thr is None:
            return None

        try:
            sibs = self._fetch_series_markets(series)
        except Exception as e:
            # fallback to market implied if we can't fetch siblings
            mp = self._mid_prob(market)
            if mp is None:
                return None
            return {
                "prob": float(mp),
                "confidence": "low",
                "reasoning": f"failed to fetch sibling markets; fallback to market mid ({e})",
                "data_source": "Kalshi (fallback implied)",
            }

        # optionally restrict to same close-date (reduces mixing different expiries)
        target_close = market.get("close_time")
        if target_close:
            tdt = self._iso_to_dt(target_close)
            sibs = [m for m in sibs if self._same_utc_day(m.get("close_time"), tdt)]

        # build ladder points
        xs: List[float] = []
        ys: List[float] = []
        vols: List[float] = []

        for m in sibs:
            thr = self._parse_threshold(m.get("subtitle", ""), m.get("ticker", ""))
            if thr is None:
                continue

            p = self._mid_prob(m)
            if p is None:
                continue

            # skip dead/untradeable
            if m.get("volume", 0) < 1 and (m.get("yes_bid", 0) == 0 and m.get("yes_ask", 0) == 0):
                continue

            xs.append(float(thr))
            ys.append(float(p))
            vols.append(float(m.get("volume", 0)))

        if len(xs) < 6:
            mp = self._mid_prob(market)
            if mp is None:
                return None
            return {
                "prob": float(mp),
                "confidence": "low",
                "reasoning": f"not enough sibling ladder points to fit curve (n={len(xs)})",
                "data_source": "Kalshi ladder (insufficient)",
            }

        yhat = self._pav_isotonic(xs, ys)

        # nearest ladder point to target threshold (upgrade to interpolation later)
        nearest_i = min(range(len(xs)), key=lambda i: abs(xs[i] - target_thr))
        fitted = max(0.0, min(100.0, float(yhat[nearest_i])))

        # metrics for confidence
        dev = sum(abs(ys[i] - yhat[i]) for i in range(len(ys))) / len(ys)
        avg_vol = sum(vols) / len(vols)

        conf = "medium"
        if dev < 2.5 and avg_vol >= 50:
            conf = "high"
        elif dev > 6.0 or avg_vol < 15:
            conf = "low"

        mp = self._mid_prob(market)
        mp_s = f"{mp:.1f}%" if mp is not None else "n/a"
        reasoning = (
            f"smoothed sibling ladder (n={len(xs)}), dev={dev:.1f}, avg_vol={avg_vol:.0f}; "
            f"market_mid={mp_s}, fitted≈{fitted:.1f}% at thr={target_thr:g}"
        )

        return {
            "prob": float(fitted),
            "confidence": conf,
            "reasoning": reasoning,
            "data_source": "Kalshi sibling ladder + isotonic (PAV)",
        }

    # ---- OPTIONAL OVERRIDES ----

    def setup(self):
        """Called once at startup. Cache lookups, validate auth, etc."""
        pass

    def should_skip_market(self, market: dict) -> Optional[str]:
        """Return reason string to skip, or None to keep."""
        if market.get("volume", 0) < 5:
            return "low volume"
        bid, ask = market.get("yes_bid"), market.get("yes_ask")
        if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and ask and bid and (ask - bid) > 12:
            return "wide spread"
        return None

    # ---- INTERNAL HELPERS ----

    def _fetch_series_markets(self, series: str) -> List[dict]:
        """
        Fetch all markets for a series.
        Replace this with your bot's Kalshi client call if you already have one.
        """
        url = f"{KALSHI_BASE_URL}/trade-api/v2/markets"
        params = {"series_ticker": series, "limit": 200}
        r = requests.get(url, params=params, headers=KALSHI_HEADERS, timeout=10)
        r.raise_for_status()
        data = r.json()

        # Kalshi responses vary; try common shapes:
        if isinstance(data, dict):
            if "markets" in data and isinstance(data["markets"], list):
                return data["markets"]
            if "result" in data and isinstance(data["result"], dict) and "markets" in data["result"]:
                return data["result"]["markets"]
        return []

    def _mid_prob(self, m: dict) -> Optional[float]:
        """Return mid implied probability in percent (0-100)."""
        bid = m.get("yes_bid")
        ask = m.get("yes_ask")
        if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and bid > 0 and ask > 0:
            return (bid + ask) / 2.0  # cents ~= %
        if m.get("implied_prob") is not None:
            return float(m["implied_prob"])
        last = m.get("last_price")
        return float(last) if last is not None else None

    def _parse_threshold(self, subtitle: str, ticker: str = "") -> Optional[float]:
        """
        Extract numeric threshold from subtitle or ticker.
        Examples:
          "42° or higher" -> 42
          "1,500 or above" -> 1500
          "...-B42" -> 42
        """
        if subtitle:
            m = re.search(r"(-?\d[\d,]*)", subtitle)
            if m:
                return float(m.group(1).replace(",", ""))
        if ticker:
            m2 = re.search(r"-B(-?\d+)", ticker)
            if m2:
                return float(m2.group(1))
        return None

    def _iso_to_dt(self, iso_str: str) -> datetime:
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(timezone.utc)

    def _same_utc_day(self, close_time: Optional[str], target_dt: datetime) -> bool:
        if not close_time:
            return False
        dt = self._iso_to_dt(close_time)
        return (dt.year, dt.month, dt.day) == (target_dt.year, target_dt.month, target_dt.day)

    def _pav_isotonic(self, x: List[float], y: List[float]) -> List[float]:
        """
        Pool Adjacent Violators (PAV) isotonic regression.
        Chooses increasing vs decreasing monotonic direction based on covariance.
        Returns fitted yhat aligned to original order.
        """
        n = len(x)
        if n == 0:
            return []

        # sort by x
        idx = sorted(range(n), key=lambda i: x[i])
        xs = [x[i] for i in idx]
        ys = [y[i] for i in idx]

        # infer monotonic direction
        mean_x = sum(xs) / n
        mean_y = sum(ys) / n
        cov = sum((xs[i] - mean_x) * (ys[i] - mean_y) for i in range(n))
        decreasing = cov < 0

        # transform decreasing to increasing by negating
        ys_work = [-v for v in ys] if decreasing else ys[:]

        # PAV for non-decreasing
        blocks = []  # [start, end, avg, weight]
        for i, val in enumerate(ys_work):
            blocks.append([i, i, val, 1])
            while len(blocks) >= 2 and blocks[-2][2] > blocks[-1][2]:
                b2 = blocks.pop()
                b1 = blocks.pop()
                w = b1[3] + b2[3]
                avg = (b1[2] * b1[3] + b2[2] * b2[3]) / w
                blocks.append([b1[0], b2[1], avg, w])

        yhat_sorted = [0.0] * n
        for start, end, avg, w in blocks:
            for i in range(start, end + 1):
                yhat_sorted[i] = avg

        # un-transform
        if decreasing:
            yhat_sorted = [-v for v in yhat_sorted]

        # unsort back to original order
        out = [0.0] * n
        for pos, original_i in enumerate(idx):
            out[original_i] = yhat_sorted[pos]
        return out
