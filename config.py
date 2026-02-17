"""
sauceBot v0.1 — Configuration
All settings in one place. Edit these to tune the scanner.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ============================================
# KALSHI API
# ============================================
KALSHI_BASE_URL = "https://trading-api.kalshi.com/trade-api/v2"
KALSHI_DEMO_URL = "https://demo-api.kalshi.co/trade-api/v2"

KALSHI_ENV = os.getenv("KALSHI_ENV", "demo")  # "demo" or "prod"
KALSHI_API_KEY_ID = os.getenv("KALSHI_API_KEY_ID", "")
KALSHI_PRIVATE_KEY_PATH = os.getenv("KALSHI_PRIVATE_KEY_PATH", "")

def get_kalshi_url():
    """Return the correct API URL based on environment."""
    if KALSHI_ENV == "prod":
        return KALSHI_BASE_URL
    return KALSHI_DEMO_URL

# ============================================
# WEATHER MARKET SERIES TO SCAN
# ============================================
# These are Kalshi series tickers for weather markets
# Format: KXHIGH{CITY} = highest temp, KXLOW{CITY} = lowest temp
# Full list: https://kalshi.com/markets?category=climate-and-weather

WEATHER_SERIES = [
    # --- High Temperature Markets ---
    "KXHIGHNY",    # NYC highest temp
    "KXHIGHCHI",   # Chicago highest temp
    "KXHIGHLA",    # Los Angeles highest temp
    "KXHIGHMIA",   # Miami highest temp
    "KXHIGHHOU",   # Houston highest temp
    "KXHIGHATL",   # Atlanta highest temp

    # --- Low Temperature Markets ---
    # "KXLOWNY",   # NYC lowest temp (uncomment to scan these too)
    # "KXLOWCHI",  # Chicago lowest temp
]

# ============================================
# NOAA FORECAST POINTS
# ============================================
# NOAA needs lat/lon → converts to grid office/point
# These map to the same cities as the Kalshi markets above

CITY_COORDS = {
    "NY":  {"lat": 40.7831, "lon": -73.9712, "name": "New York (Central Park)"},
    "CHI": {"lat": 41.8781, "lon": -87.6298, "name": "Chicago"},
    "LA":  {"lat": 34.0522, "lon": -118.2437, "name": "Los Angeles"},
    "MIA": {"lat": 25.7617, "lon": -80.1918, "name": "Miami"},
    "HOU": {"lat": 29.7604, "lon": -95.3698, "name": "Houston"},
    "ATL": {"lat": 33.7490, "lon": -84.3880, "name": "Atlanta"},
}

# Map series tickers to city codes
SERIES_TO_CITY = {
    "KXHIGHNY": "NY",
    "KXHIGHCHI": "CHI",
    "KXHIGHLA": "LA",
    "KXHIGHMIA": "MIA",
    "KXHIGHHOU": "HOU",
    "KXHIGHATL": "ATL",
    "KXLOWNY": "NY",
    "KXLOWCHI": "CHI",
}

# ============================================
# SCANNER SETTINGS
# ============================================

# Minimum probability gap (%) to flag as opportunity
# If NOAA says 75% and Kalshi implies 60%, gap = 15% → FLAGGED
MIN_EDGE_PERCENT = 10

# Minimum volume to consider a market real (filters ghost markets)
MIN_VOLUME = 20

# How often to scan (seconds) — only used in continuous mode
SCAN_INTERVAL_SECONDS = 300  # 5 minutes

# Maximum number of markets to scan per series
MAX_MARKETS_PER_SERIES = 20

# ============================================
# TRADING MODE (v0.2+)
# ============================================

TRADING_MODE = os.getenv("TRADING_MODE", "paper")  # "scan", "paper", or "live"

# ============================================
# TIME FILTERS
# ============================================

# Skip markets that close within this many hours (outcome already decided)
MIN_HOURS_BEFORE_CLOSE = 3

# Skip markets that close more than this many hours out (too far, forecast less reliable)
MAX_HOURS_BEFORE_CLOSE = 36

# ============================================
# URLS
# ============================================

KALSHI_WEB_BASE = "https://kalshi.com/markets"

def get_market_url(series_ticker: str) -> str:
    """Build a clickable Kalshi market URL from a series ticker."""
    return f"{KALSHI_WEB_BASE}/{series_ticker.lower()}"

# ============================================
# DATA / LOGGING
# ============================================

DATA_DIR = "data"
SCAN_LOG_FILE = f"{DATA_DIR}/scan_log.json"

# ============================================
# ENABLED STRATEGIES
# ============================================
# Add strategy class paths here to activate them.
# Each one is a file in strategies/ that inherits BaseStrategy.

ENABLED_STRATEGIES = [
    # "strategies.weather.WeatherStrategy",
    #"strategies.crypto.CryptoStrategy",    # Uncomment to enable
    #"strategies.curveSmoother.CurveSmootherStrategy",
    #"strategies.time.TimeDecayStrategy",
    "strategies.15m.KXBTC15MCrossRefStrategy", # Add your own here
]

# ============================================
# DISPLAY
# ============================================

# Show all markets or only those with opportunities?
SHOW_ALL_MARKETS = False  # True = show everything, False = only opportunities

# ============================================
# RISK MANAGEMENT (v0.2+)
# ============================================

# Starting bankroll — how much you deposited in Kalshi (cents)
# Used for Kelly Criterion calculations
BANKROLL_CENTS = 20000  # $200.00

# Kelly Criterion fraction (1.0 = full Kelly, 0.25 = quarter Kelly)
# Quarter Kelly is recommended — less volatile, nearly same long-term growth
KELLY_FRACTION = 0.25

# Maximum bet size (cents) — never risk more than this on one trade
MAX_BET_CENTS = 2000  # $20.00

# Minimum bet size (cents) — don't bother with tiny bets
MIN_BET_CENTS = 100  # $1.00

# Maximum number of open positions at once
MAX_OPEN_POSITIONS = 5

# Maximum daily loss before bot stops trading (cents)
MAX_DAILY_LOSS_CENTS = 5000  # $50.00

# Minimum edge required to actually trade (higher than scan threshold)
MIN_TRADE_EDGE_PERCENT = 12
