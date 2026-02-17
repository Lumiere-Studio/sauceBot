# 🤖 sauceBot v0.1 — Price Scanner

Scans Kalshi weather markets, pulls NOAA forecasts, and alerts you when the market is mispriced.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Copy env template and add your keys (optional for v0.1 scanning)
cp .env.example .env

# 3. Run the scanner
python main.py

# 4. Run once to just see current opportunities
python main.py --once
```

## What It Does (v0.1)

1. Pulls live weather market prices from Kalshi (no auth needed for market data)
2. Pulls official NOAA weather forecasts for the same cities
3. Compares Kalshi implied probability vs NOAA forecast probability
4. Prints opportunities where the gap > your threshold (default 10%)
5. Logs everything to `data/scan_log.json`

## Project Structure

```
sauceBot/
├── main.py              # Entry point — run this
├── config.py            # All settings in one place
├── kalshi_client.py     # Kalshi API connection
├── noaa_client.py       # NOAA weather data
├── scanner.py           # Comparison engine + alerting
├── requirements.txt     # Python dependencies
├── .env.example         # API key template
└── data/                # Logs and scan history (auto-created)
```

## Versions Roadmap

- **v0.1** ← YOU ARE HERE (Price Scanner)
- v0.2 — Auto-Trader (places bets automatically)
- v0.3 — LLM Brain (Claude estimates probabilities)
- v0.4 — Multi-Market (politics, crypto, economics)
- v0.5 — LLM Ensemble (multi-model consensus)
