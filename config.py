"""Shared configuration for RegimeX."""
from __future__ import annotations

APP_NAME = "RegimeX"
DEFAULT_SYMBOL = "^NSEI"
SYMBOLS = {
    "NIFTY 50": "^NSEI",
    "BANK NIFTY": "^NSEBANK",
    "RELIANCE": "RELIANCE.NS",
    "HDFC BANK": "HDFCBANK.NS",
    "TCS": "TCS.NS",
    "S&P 500": "^GSPC",
    "NASDAQ 100": "^NDX",
}
INTERVAL = "5m"
SUPPORTED_INTERVALS = {
    "5m": "5 minutes",
    "15m": "15 minutes",
    "30m": "30 minutes",
}
PERIOD = "60d"  # yfinance's practical intraday history limit
BAR_LIMIT = 360
MODEL_PATH = "regimex_model.joblib"
SCALER_PATH = "regimex_scaler.joblib"
FEATURES = [
    "atr_compression", "opening_range_width", "vwap_dispersion",
    "variance_ratio", "realized_vol_ratio", "price_efficiency",
]
REGIME_NAMES = ["Trending", "Mean-Reverting / Chop", "High-Volatility Breakout"]
REGIME_COLORS = ["#22d3ee", "#f5b942", "#fb4ca2"]
