"""Market data providers for Indian (Upstox) and US (Alpaca) markets with Yahoo Finance fallback."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
import yfinance as yf

from config import (
    ALPACA_API_KEY,
    ALPACA_BASE_URL,
    ALPACA_DATA_FEED,
    ALPACA_SECRET_KEY,
    BAR_LIMIT,
    INTERVAL_SECONDS,
    SYMBOL_SPECS,
    SymbolSpec,
    UPSTOX_ACCESS_TOKEN,
    YFINANCE_ENABLED,
    YFINANCE_PERIODS,
)
from database import get_session, load_candles, log_provider_event, upsert_candles
from features import validate_ohlcv

logger = logging.getLogger("regimex.providers")


class MarketDataUnavailableError(RuntimeError):
    """Raised when all configured providers and cached storage lack valid market data."""


@dataclass
class ProviderResult:
    df: pd.DataFrame
    provider: str
    data_status: str  # "live" | "delayed" | "stale" | "unavailable"
    latency_ms: float
    message: str
    is_market_open: bool
    provider_chain: list[dict[str, Any]]


def is_market_open(spec: SymbolSpec, now_utc: datetime | None = None) -> bool:
    now = now_utc or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(spec.timezone))
    if local.weekday() >= 5:
        return False
    minutes = local.hour * 60 + local.minute
    if spec.market == "IN":
        # NSE regular trading session: 09:15 - 15:30 IST
        return 9 * 60 + 15 <= minutes <= 15 * 60 + 30
    # US equities regular trading session: 09:30 - 16:00 ET
    return 9 * 60 + 30 <= minutes <= 16 * 60


def _classify_freshness(
    df: pd.DataFrame,
    interval: str,
    provider: str,
    market_open: bool,
    from_cache: bool = False,
) -> str:
    if from_cache:
        return "stale"
    if df.empty:
        return "unavailable"
    latest_ts = pd.Timestamp(df.index[-1])
    if latest_ts.tzinfo is None:
        latest_ts = latest_ts.tz_localize("UTC")
    age_seconds = (datetime.now(timezone.utc) - latest_ts.to_pydatetime()).total_seconds()
    interval_sec = INTERVAL_SECONDS.get(interval, 300)

    if provider in {"upstox", "alpaca"}:
        if market_open and age_seconds <= max(interval_sec * 3, 900):
            return "live"
        if not market_open and age_seconds <= 72 * 3600:
            # Market closed; last official session close from primary provider
            return "delayed"
        return "stale" if age_seconds > 72 * 3600 else "delayed"

    # Yahoo Finance is an unofficial / delayed feed
    if age_seconds > max(7 * 86400, interval_sec * 48) and market_open:
        return "stale"
    return "delayed"


def _upstox_v3_interval(interval: str) -> tuple[str, int]:
    mapping = {
        "1m": ("minutes", 1),
        "5m": ("minutes", 5),
        "15m": ("minutes", 15),
        "30m": ("minutes", 30),
        "1h": ("hours", 1),
        "1d": ("days", 1),
    }
    if interval not in mapping:
        raise ValueError(f"Upstox does not support interval {interval}")
    return mapping[interval]


def _alpaca_timeframe(interval: str) -> str:
    mapping = {
        "1m": "1Min",
        "5m": "5Min",
        "15m": "15Min",
        "30m": "30Min",
        "1h": "1Hour",
        "1d": "1Day",
    }
    if interval not in mapping:
        raise ValueError(f"Alpaca does not support interval {interval}")
    return mapping[interval]


class UpstoxProvider:
    """Upstox v3 REST market data provider for Indian NSE indices and equities."""

    name = "upstox"

    def is_configured(self) -> bool:
        return bool(UPSTOX_ACCESS_TOKEN)

    def fetch(self, spec: SymbolSpec, interval: str, limit: int = BAR_LIMIT) -> pd.DataFrame:
        if not self.is_configured():
            raise RuntimeError("UPSTOX_ACCESS_TOKEN is not configured.")
        if not spec.upstox_instrument:
            raise RuntimeError(f"No Upstox instrument key mapped for {spec.key}.")

        unit, count = _upstox_v3_interval(interval)
        instrument_enc = quote(spec.upstox_instrument, safe="")
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {UPSTOX_ACCESS_TOKEN}",
        }
        now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))
        to_date = now_ist.strftime("%Y-%m-%d")
        lookback_days = 10 if interval == "1m" else (45 if interval in {"5m", "15m", "30m"} else 365)
        from_date = (now_ist - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

        candles: list[list[Any]] = []
        with httpx.Client(timeout=12.0) as client:
            hist_url = (
                f"https://api.upstox.com/v3/historical-candle/"
                f"{instrument_enc}/{unit}/{count}/{to_date}/{from_date}"
            )
            resp = client.get(hist_url, headers=headers)
            if resp.status_code == 401:
                raise RuntimeError("Upstox access token is invalid or expired.")
            if resp.status_code == 200:
                payload = resp.json()
                candles.extend(payload.get("data", {}).get("candles", []) or [])

            if interval != "1d":
                intra_url = (
                    f"https://api.upstox.com/v3/historical-candle/intraday/"
                    f"{instrument_enc}/{unit}/{count}"
                )
                intra_resp = client.get(intra_url, headers=headers)
                if intra_resp.status_code == 200:
                    intra_payload = intra_resp.json()
                    candles.extend(intra_payload.get("data", {}).get("candles", []) or [])

        if not candles:
            raise RuntimeError(f"Upstox returned no candles for {spec.key} ({interval}).")

        rows = []
        for item in candles:
            # Upstox candle format: [timestamp, open, high, low, close, volume, oi]
            if len(item) < 5:
                continue
            rows.append({
                "timestamp": item[0],
                "open": item[1],
                "high": item[2],
                "low": item[3],
                "close": item[4],
                "volume": item[5] if len(item) > 5 else 0.0,
            })
        df = pd.DataFrame(rows)
        return validate_ohlcv(df).tail(limit)


class AlpacaProvider:
    """Alpaca Market Data v2 REST provider for US equities and ETFs."""

    name = "alpaca"

    def is_configured(self) -> bool:
        return bool(ALPACA_API_KEY and ALPACA_SECRET_KEY)

    def fetch(self, spec: SymbolSpec, interval: str, limit: int = BAR_LIMIT) -> pd.DataFrame:
        if not self.is_configured():
            raise RuntimeError("ALPACA_API_KEY / ALPACA_SECRET_KEY are not configured.")
        if not spec.alpaca_symbol:
            raise RuntimeError(f"No Alpaca ticker mapped for {spec.key}.")

        timeframe = _alpaca_timeframe(interval)
        now_utc = datetime.now(timezone.utc)
        lookback_days = 7 if interval == "1m" else (45 if interval in {"5m", "15m", "30m"} else 365)
        start_iso = (now_utc - timedelta(days=lookback_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        headers = {
            "APCA-API-KEY-ID": ALPACA_API_KEY,
            "APCA-API-SECRET-KEY": ALPACA_SECRET_KEY,
        }
        url = f"{ALPACA_BASE_URL}/stocks/{quote(spec.alpaca_symbol, safe='')}/bars"
        bars: list[dict[str, Any]] = []
        page_token: str | None = None

        with httpx.Client(timeout=12.0) as client:
            for _ in range(4):
                params: dict[str, Any] = {
                    "timeframe": timeframe,
                    "start": start_iso,
                    "limit": min(1000, max(limit, 360)),
                    "adjustment": "split",
                    "feed": ALPACA_DATA_FEED,
                    "sort": "asc",
                }
                if page_token:
                    params["page_token"] = page_token
                resp = client.get(url, headers=headers, params=params)
                if resp.status_code in {401, 403}:
                    raise RuntimeError("Alpaca API credentials rejected.")
                resp.raise_for_status()
                payload = resp.json()
                bars.extend(payload.get("bars") or [])
                page_token = payload.get("next_page_token")
                if not page_token:
                    break

        if not bars:
            raise RuntimeError(f"Alpaca returned no bars for {spec.alpaca_symbol} ({interval}).")

        df = pd.DataFrame([
            {
                "timestamp": b["t"],
                "open": b["o"],
                "high": b["h"],
                "low": b["l"],
                "close": b["c"],
                "volume": b.get("v", 0.0),
            }
            for b in bars
        ])
        return validate_ohlcv(df).tail(limit)


class YahooFinanceProvider:
    """Optional Yahoo Finance fallback provider."""

    name = "yfinance"

    def is_configured(self) -> bool:
        return YFINANCE_ENABLED

    def fetch(self, spec: SymbolSpec, interval: str, limit: int = BAR_LIMIT) -> pd.DataFrame:
        if not YFINANCE_ENABLED:
            raise RuntimeError("Yahoo Finance fallback is disabled via configuration.")
        period = YFINANCE_PERIODS.get(interval, "60d")
        raw = yf.download(
            spec.yahoo_ticker,
            period=period,
            interval=interval,
            auto_adjust=True,
            progress=False,
            threads=False,
        )
        if raw is None or raw.empty:
            raise RuntimeError(f"Yahoo Finance returned no bars for {spec.yahoo_ticker} ({interval}).")
        return validate_ohlcv(raw).tail(limit)


class MarketDataService:
    """Coordinates market data fetching across Upstox, Alpaca, Yahoo Finance, and SQLite cache."""

    def __init__(
        self,
        upstox: UpstoxProvider | None = None,
        alpaca: AlpacaProvider | None = None,
        yfinance_provider: YahooFinanceProvider | None = None,
    ) -> None:
        self.upstox = upstox or UpstoxProvider()
        self.alpaca = alpaca or AlpacaProvider()
        self.yfinance = yfinance_provider or YahooFinanceProvider()

    def provider_capabilities(self) -> dict[str, Any]:
        return {
            "upstox": {
                "configured": self.upstox.is_configured(),
                "markets": ["IN"],
                "mode": "live" if self.upstox.is_configured() else "unconfigured",
            },
            "alpaca": {
                "configured": self.alpaca.is_configured(),
                "markets": ["US"],
                "feed": ALPACA_DATA_FEED,
                "mode": "live" if self.alpaca.is_configured() else "unconfigured",
            },
            "yfinance": {
                "configured": self.yfinance.is_configured(),
                "markets": ["IN", "US"],
                "mode": "fallback_delayed" if self.yfinance.is_configured() else "disabled",
            },
        }

    def _providers_for_symbol(self, spec: SymbolSpec) -> list[Any]:
        chain: list[Any] = []
        if spec.market == "IN":
            if self.upstox.is_configured() and spec.upstox_instrument:
                chain.append(self.upstox)
        elif spec.market == "US":
            if self.alpaca.is_configured() and spec.alpaca_symbol:
                chain.append(self.alpaca)
        if self.yfinance.is_configured():
            chain.append(self.yfinance)
        return chain

    def fetch_ohlcv(self, symbol: str, interval: str, limit: int = BAR_LIMIT) -> ProviderResult:
        if symbol not in SYMBOL_SPECS:
            raise ValueError(f"Unsupported symbol: {symbol}")
        spec = SYMBOL_SPECS[symbol]
        market_open = is_market_open(spec)
        chain = self._providers_for_symbol(spec)
        attempts: list[dict[str, Any]] = []

        # Record unconfigured primary provider note cleanly
        if spec.market == "IN" and not self.upstox.is_configured():
            attempts.append({
                "provider": "upstox",
                "status": "unconfigured",
                "message": "UPSTOX_ACCESS_TOKEN not set; skipping primary Indian feed.",
            })
        elif spec.market == "US" and not self.alpaca.is_configured():
            attempts.append({
                "provider": "alpaca",
                "status": "unconfigured",
                "message": "ALPACA_API_KEY/ALPACA_SECRET_KEY not set; skipping primary US feed.",
            })

        for provider in chain:
            t0 = time.perf_counter()
            try:
                df = provider.fetch(spec, interval=interval, limit=limit)
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                status = _classify_freshness(df, interval, provider.name, market_open, from_cache=False)
                msg = f"Fetched {len(df)} validated bars from {provider.name} ({status})."
                attempts.append({
                    "provider": provider.name,
                    "status": status,
                    "latency_ms": latency_ms,
                    "bar_count": len(df),
                    "message": msg,
                })
                with get_session() as session:
                    upsert_candles(session, symbol, interval, df, provider=provider.name, data_status=status)
                    log_provider_event(
                        session,
                        provider=provider.name,
                        market=spec.market,
                        symbol=symbol,
                        interval=interval,
                        status=status,
                        message=msg,
                        latency_ms=latency_ms,
                        bar_count=len(df),
                    )
                return ProviderResult(
                    df=df,
                    provider=provider.name,
                    data_status=status,
                    latency_ms=latency_ms,
                    message=msg,
                    is_market_open=market_open,
                    provider_chain=attempts,
                )
            except Exception as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                err_msg = str(exc)
                logger.warning("Provider %s failed for %s (%s): %s", provider.name, symbol, interval, err_msg)
                attempts.append({
                    "provider": provider.name,
                    "status": "error",
                    "latency_ms": latency_ms,
                    "bar_count": 0,
                    "message": err_msg,
                })
                with get_session() as session:
                    log_provider_event(
                        session,
                        provider=provider.name,
                        market=spec.market,
                        symbol=symbol,
                        interval=interval,
                        status="error",
                        message=err_msg,
                        latency_ms=latency_ms,
                        bar_count=0,
                    )

        # Fallback to persisted SQLite candles (explicitly labeled stale)
        with get_session() as session:
            cached_df, cached_provider, _ = load_candles(session, symbol, interval, limit=limit)
            if not cached_df.empty:
                reason = "; ".join(a["message"] for a in attempts if a.get("status") == "error")
                stale_msg = f"Live providers unavailable ({reason}). Serving persisted SQLite candles as stale."
                log_provider_event(
                    session,
                    provider=cached_provider or "sqlite_cache",
                    market=spec.market,
                    symbol=symbol,
                    interval=interval,
                    status="stale",
                    message=stale_msg,
                    latency_ms=0.0,
                    bar_count=len(cached_df),
                )
                return ProviderResult(
                    df=cached_df,
                    provider=cached_provider or "sqlite_cache",
                    data_status="stale",
                    latency_ms=0.0,
                    message=stale_msg,
                    is_market_open=market_open,
                    provider_chain=attempts,
                )

        summary = "; ".join(f"{a['provider']}: {a['message']}" for a in attempts) or "No data providers available."
        raise MarketDataUnavailableError(f"Unable to load {symbol} ({interval}) market data. {summary}")
