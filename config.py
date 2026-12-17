"""Shared configuration for RegimeX – Cross-Market AI Regime Intelligence Platform."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

APP_NAME = "RegimeX"
APP_VERSION = "2.0.0"

# Database configuration
DATABASE_URL = os.getenv("REGIMEX_DB_URL", f"sqlite:///{(BASE_DIR / 'regimex.db').as_posix()}")

# Provider credentials (read strictly from environment variables)
UPSTOX_API_KEY = os.getenv("UPSTOX_API_KEY", "").strip()
UPSTOX_API_SECRET = os.getenv("UPSTOX_API_SECRET", "").strip()
UPSTOX_ACCESS_TOKEN = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()

ALPACA_API_KEY = os.getenv("ALPACA_API_KEY", "").strip()
ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY", "").strip()
ALPACA_DATA_FEED = os.getenv("ALPACA_DATA_FEED", "iex").strip().lower() or "iex"
ALPACA_BASE_URL = os.getenv("ALPACA_DATA_URL", "https://data.alpaca.markets/v2").rstrip("/")

YFINANCE_ENABLED = os.getenv("REGIMEX_ENABLE_YFINANCE", "true").strip().lower() not in {"0", "false", "no"}

DEFAULT_SYMBOL_KEY = "NIFTY 50"
DEFAULT_SYMBOL = "^NSEI"
INTERVAL = "5m"
MODEL_PATH = os.getenv("REGIMEX_MODEL_PATH", "regimex_model.joblib")
SCALER_PATH = "regimex_scaler.joblib"
BAR_LIMIT = 360
CACHE_SECONDS = int(os.getenv("REGIMEX_CACHE_SECONDS", "20"))
LIVE_POLL_SECONDS = int(os.getenv("REGIMEX_LIVE_POLL_SECONDS", "15"))


@dataclass(frozen=True)
class SymbolSpec:
    key: str
    display_name: str
    market: str          # "IN" or "US"
    exchange: str        # "NSE", "NYSE", "NASDAQ"
    asset_type: str      # "index" or "stock" or "etf"
    currency: str        # "INR" or "USD"
    locale: str          # "en-IN" or "en-US"
    timezone: str        # "Asia/Kolkata" or "America/New_York"
    yahoo_ticker: str
    upstox_instrument: str | None = None
    alpaca_symbol: str | None = None


SYMBOL_SPECS: dict[str, SymbolSpec] = {
    # Indian Market
    "NIFTY 50": SymbolSpec(
        key="NIFTY 50",
        display_name="NIFTY 50",
        market="IN",
        exchange="NSE",
        asset_type="index",
        currency="INR",
        locale="en-IN",
        timezone="Asia/Kolkata",
        yahoo_ticker="^NSEI",
        upstox_instrument="NSE_INDEX|Nifty 50",
    ),
    "BANK NIFTY": SymbolSpec(
        key="BANK NIFTY",
        display_name="BANK NIFTY",
        market="IN",
        exchange="NSE",
        asset_type="index",
        currency="INR",
        locale="en-IN",
        timezone="Asia/Kolkata",
        yahoo_ticker="^NSEBANK",
        upstox_instrument="NSE_INDEX|Nifty Bank",
    ),
    "RELIANCE": SymbolSpec(
        key="RELIANCE",
        display_name="Reliance Industries",
        market="IN",
        exchange="NSE",
        asset_type="stock",
        currency="INR",
        locale="en-IN",
        timezone="Asia/Kolkata",
        yahoo_ticker="RELIANCE.NS",
        upstox_instrument="NSE_EQ|INE002A01018",
    ),
    "HDFC BANK": SymbolSpec(
        key="HDFC BANK",
        display_name="HDFC Bank",
        market="IN",
        exchange="NSE",
        asset_type="stock",
        currency="INR",
        locale="en-IN",
        timezone="Asia/Kolkata",
        yahoo_ticker="HDFCBANK.NS",
        upstox_instrument="NSE_EQ|INE040A01034",
    ),
    "TCS": SymbolSpec(
        key="TCS",
        display_name="Tata Consultancy Services",
        market="IN",
        exchange="NSE",
        asset_type="stock",
        currency="INR",
        locale="en-IN",
        timezone="Asia/Kolkata",
        yahoo_ticker="TCS.NS",
        upstox_instrument="NSE_EQ|INE467B01029",
    ),
    "INFY": SymbolSpec(
        key="INFY",
        display_name="Infosys",
        market="IN",
        exchange="NSE",
        asset_type="stock",
        currency="INR",
        locale="en-IN",
        timezone="Asia/Kolkata",
        yahoo_ticker="INFY.NS",
        upstox_instrument="NSE_EQ|INE009A01021",
    ),
    "ICICI BANK": SymbolSpec(
        key="ICICI BANK",
        display_name="ICICI Bank",
        market="IN",
        exchange="NSE",
        asset_type="stock",
        currency="INR",
        locale="en-IN",
        timezone="Asia/Kolkata",
        yahoo_ticker="ICICIBANK.NS",
        upstox_instrument="NSE_EQ|INE090A01021",
    ),
    # US Market
    "S&P 500": SymbolSpec(
        key="S&P 500",
        display_name="S&P 500 Index",
        market="US",
        exchange="NYSE/INDEX",
        asset_type="index",
        currency="USD",
        locale="en-US",
        timezone="America/New_York",
        yahoo_ticker="^GSPC",
        alpaca_symbol=None,  # Yahoo fallback for index; SPY below uses Alpaca directly
    ),
    "NASDAQ 100": SymbolSpec(
        key="NASDAQ 100",
        display_name="NASDAQ 100 Index",
        market="US",
        exchange="NASDAQ/INDEX",
        asset_type="index",
        currency="USD",
        locale="en-US",
        timezone="America/New_York",
        yahoo_ticker="^NDX",
        alpaca_symbol=None,
    ),
    "SPY": SymbolSpec(
        key="SPY",
        display_name="SPDR S&P 500 ETF",
        market="US",
        exchange="NYSE",
        asset_type="etf",
        currency="USD",
        locale="en-US",
        timezone="America/New_York",
        yahoo_ticker="SPY",
        alpaca_symbol="SPY",
    ),
    "QQQ": SymbolSpec(
        key="QQQ",
        display_name="Invesco QQQ Trust",
        market="US",
        exchange="NASDAQ",
        asset_type="etf",
        currency="USD",
        locale="en-US",
        timezone="America/New_York",
        yahoo_ticker="QQQ",
        alpaca_symbol="QQQ",
    ),
    "AAPL": SymbolSpec(
        key="AAPL",
        display_name="Apple Inc.",
        market="US",
        exchange="NASDAQ",
        asset_type="stock",
        currency="USD",
        locale="en-US",
        timezone="America/New_York",
        yahoo_ticker="AAPL",
        alpaca_symbol="AAPL",
    ),
    "MSFT": SymbolSpec(
        key="MSFT",
        display_name="Microsoft Corp.",
        market="US",
        exchange="NASDAQ",
        asset_type="stock",
        currency="USD",
        locale="en-US",
        timezone="America/New_York",
        yahoo_ticker="MSFT",
        alpaca_symbol="MSFT",
    ),
    "NVDA": SymbolSpec(
        key="NVDA",
        display_name="NVIDIA Corp.",
        market="US",
        exchange="NASDAQ",
        asset_type="stock",
        currency="USD",
        locale="en-US",
        timezone="America/New_York",
        yahoo_ticker="NVDA",
        alpaca_symbol="NVDA",
    ),
}

# Backwards-compatible mapping
SYMBOLS: dict[str, str] = {key: spec.yahoo_ticker for key, spec in SYMBOL_SPECS.items()}

SUPPORTED_INTERVALS: dict[str, str] = {
    "1m": "1 minute",
    "5m": "5 minutes",
    "15m": "15 minutes",
    "30m": "30 minutes",
    "1h": "1 hour",
    "1d": "1 day",
}

INTERVAL_SECONDS: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "1d": 86400,
}

YFINANCE_PERIODS: dict[str, str] = {
    "1m": "7d",
    "5m": "60d",
    "15m": "60d",
    "30m": "60d",
    "1h": "730d",
    "1d": "2y",
}
PERIOD = YFINANCE_PERIODS[INTERVAL]

CHART_TYPES: dict[str, str] = {
    "candlestick": "Candlestick",
    "heikin_ashi": "Heikin-Ashi",
    "ohlc": "OHLC Bars",
    "area": "Line / Area",
}

FEATURES = [
    "atr_compression",
    "opening_range_width",
    "vwap_dispersion",
    "variance_ratio",
    "realized_vol_ratio",
    "price_efficiency",
    "rsi_norm",
    "adx_norm",
    "ema_trend_slope",
    "bb_width",
    "momentum_roc",
]

REGIME_NAMES = [
    "Bullish",
    "Bearish",
    "Sideways",
    "High Volatility",
]

REGIME_COLORS = [
    "#4bd4a2",  # Bullish (Emerald)
    "#f06f7c",  # Bearish (Coral Red)
    "#f5b942",  # Sideways (Amber)
    "#fb4ca2",  # High Volatility (Magenta Pink)
]

REGIME_SHORT_NAMES = [
    "Bullish",
    "Bearish",
    "Sideways",
    "High Vol",
]
