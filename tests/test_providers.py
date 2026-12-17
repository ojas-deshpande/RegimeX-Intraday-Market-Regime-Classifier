"""Tests for market data providers, fallback chains, and stale cache handling."""
from __future__ import annotations

import pandas as pd
import pytest

from config import SYMBOL_SPECS
from database import get_session, load_candles, upsert_candles
from providers import MarketDataService, MarketDataUnavailableError
from tests.conftest import make_synthetic_ohlcv


class _StubProvider:
    def __init__(self, name: str, configured: bool = True, df: pd.DataFrame | None = None, error: Exception | None = None):
        self.name = name
        self._configured = configured
        self._df = df
        self._error = error
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    def fetch(self, spec, interval: str, limit: int = 360) -> pd.DataFrame:
        self.calls += 1
        if self._error:
            raise self._error
        assert self._df is not None
        return self._df.tail(limit)


def test_indian_symbol_uses_upstox_first_and_falls_back_to_yfinance(isolated_db):
    df = make_synthetic_ohlcv(120)
    df.columns = [c.lower() for c in df.columns]

    upstox = _StubProvider("upstox", configured=True, df=df)
    alpaca = _StubProvider("alpaca", configured=True, df=df)
    yf_prov = _StubProvider("yfinance", configured=True, df=df)

    svc = MarketDataService(upstox=upstox, alpaca=alpaca, yfinance_provider=yf_prov)
    res = svc.fetch_ohlcv("NIFTY 50", interval="5m")
    assert res.provider == "upstox"
    assert upstox.calls == 1
    assert yf_prov.calls == 0

    # Now simulate Upstox outage -> should fall back to Yahoo Finance
    upstox_fail = _StubProvider("upstox", configured=True, error=RuntimeError("Token expired"))
    svc2 = MarketDataService(upstox=upstox_fail, alpaca=alpaca, yfinance_provider=yf_prov)
    res2 = svc2.fetch_ohlcv("NIFTY 50", interval="5m")
    assert res2.provider == "yfinance"
    assert res2.data_status == "delayed"
    assert yf_prov.calls == 1


def test_us_symbol_uses_alpaca_first_and_falls_back_to_yfinance(isolated_db):
    df = make_synthetic_ohlcv(120, start="2026-10-01 09:30:00-04:00")
    df.columns = [c.lower() for c in df.columns]

    upstox = _StubProvider("upstox", configured=False)
    alpaca = _StubProvider("alpaca", configured=True, df=df)
    yf_prov = _StubProvider("yfinance", configured=True, df=df)

    svc = MarketDataService(upstox=upstox, alpaca=alpaca, yfinance_provider=yf_prov)
    res = svc.fetch_ohlcv("AAPL", interval="5m")
    assert res.provider == "alpaca"
    assert alpaca.calls == 1

    # Alpaca unconfigured -> uses Yahoo fallback cleanly
    alpaca_off = _StubProvider("alpaca", configured=False)
    svc2 = MarketDataService(upstox=upstox, alpaca=alpaca_off, yfinance_provider=yf_prov)
    res2 = svc2.fetch_ohlcv("AAPL", interval="5m")
    assert res2.provider == "yfinance"
    assert res2.data_status == "delayed"


def test_stale_cache_fallback_and_unavailable_error(isolated_db):
    df = make_synthetic_ohlcv(80)
    df.columns = [c.lower() for c in df.columns]

    fail_upstox = _StubProvider("upstox", configured=False)
    fail_alpaca = _StubProvider("alpaca", configured=False)
    fail_yf = _StubProvider("yfinance", configured=True, error=RuntimeError("Network offline"))
    svc = MarketDataService(upstox=fail_upstox, alpaca=fail_alpaca, yfinance_provider=fail_yf)

    # Empty DB + failing providers -> MarketDataUnavailableError (no fake data!)
    with pytest.raises(MarketDataUnavailableError):
        svc.fetch_ohlcv("NIFTY 50", interval="5m")

    # Seed DB -> should return persisted bars explicitly labeled 'stale'
    with get_session() as session:
        upsert_candles(session, "NIFTY 50", "5m", df, provider="upstox", data_status="live")

    res = svc.fetch_ohlcv("NIFTY 50", interval="5m")
    assert res.data_status == "stale"
    assert len(res.df) == 80
    assert SYMBOL_SPECS["NIFTY 50"].market == "IN"
